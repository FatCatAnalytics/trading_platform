-- ============================================================================
-- Trading Signals Database Schema
-- ============================================================================
-- PostgreSQL DDL for all tables
-- Run with: psql $DATABASE_URL -f app/schema.sql
-- ============================================================================

-- Drop existing tables (in reverse dependency order)
DROP TABLE IF EXISTS feat_ticker_week CASCADE;
DROP TABLE IF EXISTS fact_news_enriched CASCADE;
DROP TABLE IF EXISTS fact_news_raw CASCADE;
DROP TABLE IF EXISTS fact_price_daily CASCADE;
DROP TABLE IF EXISTS dim_model_version CASCADE;
DROP TABLE IF EXISTS dim_ticker CASCADE;

-- ============================================================================
-- DIMENSION TABLES
-- ============================================================================

-- Ticker metadata dimension
CREATE TABLE dim_ticker (
    ticker VARCHAR(20) PRIMARY KEY,
    name VARCHAR(255),
    sector VARCHAR(100),
    industry VARCHAR(100),
    exchange VARCHAR(50),
    country VARCHAR(50),
    market_cap NUMERIC(18, 2),
    is_active BOOLEAN DEFAULT TRUE,
    is_excluded BOOLEAN DEFAULT FALSE,
    exclude_reason VARCHAR(255),
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

COMMENT ON TABLE dim_ticker IS 'Ticker metadata including sector/industry classification';

CREATE INDEX idx_dim_ticker_sector ON dim_ticker(sector);
CREATE INDEX idx_dim_ticker_industry ON dim_ticker(industry);
CREATE INDEX idx_dim_ticker_active ON dim_ticker(is_active) WHERE is_active = TRUE;

-- Model version tracking
CREATE TABLE dim_model_version (
    version_id VARCHAR(50) PRIMARY KEY,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    model_path VARCHAR(500) NOT NULL,
    feature_columns JSONB,
    training_start_date DATE,
    training_end_date DATE,
    training_weeks INTEGER,
    training_samples INTEGER,
    accuracy NUMERIC(6, 4),
    precision_score NUMERIC(6, 4),
    recall_score NUMERIC(6, 4),
    f1_score NUMERIC(6, 4),
    is_active BOOLEAN DEFAULT TRUE,
    notes TEXT
);

COMMENT ON TABLE dim_model_version IS 'Tracking table for ML model versions and performance metrics';

CREATE INDEX idx_dim_model_version_active ON dim_model_version(is_active) WHERE is_active = TRUE;
CREATE INDEX idx_dim_model_version_created ON dim_model_version(created_at DESC);

-- ============================================================================
-- FACT TABLES - PRICES
-- ============================================================================

CREATE TABLE fact_price_daily (
    id BIGSERIAL,
    ticker VARCHAR(20) NOT NULL,
    date DATE NOT NULL,
    open NUMERIC(18, 6) NOT NULL,
    high NUMERIC(18, 6) NOT NULL,
    low NUMERIC(18, 6) NOT NULL,
    close NUMERIC(18, 6) NOT NULL,
    adj_close NUMERIC(18, 6),
    volume BIGINT NOT NULL,
    dollar_volume NUMERIC(22, 2) GENERATED ALWAYS AS (close * volume) STORED,
    ingested_at TIMESTAMPTZ DEFAULT NOW(),
    
    PRIMARY KEY (ticker, date),
    CONSTRAINT fk_price_ticker FOREIGN KEY (ticker) 
        REFERENCES dim_ticker(ticker) ON DELETE CASCADE,
    CONSTRAINT chk_price_positive CHECK (close > 0),
    CONSTRAINT chk_volume_nonneg CHECK (volume >= 0),
    CONSTRAINT chk_ohlc_range CHECK (low <= high AND open >= low AND open <= high AND close >= low AND close <= high)
);

COMMENT ON TABLE fact_price_daily IS 'Daily OHLCV price data from Marketstack';

CREATE INDEX idx_price_date ON fact_price_daily(date DESC);
CREATE INDEX idx_price_ticker_date ON fact_price_daily(ticker, date DESC);
CREATE INDEX idx_price_dollar_volume ON fact_price_daily(dollar_volume DESC);

-- ============================================================================
-- FACT TABLES - NEWS
-- ============================================================================

-- Raw news articles (before enrichment)
CREATE TABLE fact_news_raw (
    news_id VARCHAR(64) PRIMARY KEY,  -- SHA256 hash
    ticker VARCHAR(20) NOT NULL,
    headline TEXT NOT NULL,
    summary TEXT,
    source VARCHAR(100),
    url TEXT,
    image_url TEXT,
    published_at TIMESTAMPTZ NOT NULL,
    finnhub_id BIGINT,
    ingested_at TIMESTAMPTZ DEFAULT NOW(),
    
    CONSTRAINT fk_news_ticker FOREIGN KEY (ticker) 
        REFERENCES dim_ticker(ticker) ON DELETE CASCADE
);

COMMENT ON TABLE fact_news_raw IS 'Raw news articles from Finnhub before sentiment enrichment';

CREATE INDEX idx_news_raw_ticker ON fact_news_raw(ticker);
CREATE INDEX idx_news_raw_published ON fact_news_raw(published_at DESC);
CREATE INDEX idx_news_raw_ticker_published ON fact_news_raw(ticker, published_at DESC);

-- Enriched news with sentiment and classification
CREATE TABLE fact_news_enriched (
    news_id VARCHAR(64) PRIMARY KEY,
    ticker VARCHAR(20) NOT NULL,
    
    -- Sentiment (FinBERT-enhanced)
    sentiment_score NUMERIC(5, 4),  -- -1.0 to +1.0
    sentiment_source VARCHAR(20) NOT NULL,  -- 'finnhub', 'rule', 'groq', 'finbert'
    sentiment_confidence NUMERIC(5, 4),  -- 0.0 to 1.0, model confidence
    relevance NUMERIC(5, 4),  -- 0.0 to 1.0
    
    -- Advanced NLP features
    uncertainty_score NUMERIC(5, 4),  -- 0.0 to 1.0, higher = more uncertain language
    is_forward_looking BOOLEAN DEFAULT FALSE,  -- TRUE if guidance/forecast
    
    -- Event classification
    event_type VARCHAR(20) NOT NULL,  -- earnings, m&a, guidance, fda, financing, contract, litigation, macro, other
    direction VARCHAR(10),  -- pos, neg, neutral
    certainty VARCHAR(20),  -- confirmed, rumor, speculation
    
    -- Metadata
    enriched_at TIMESTAMPTZ DEFAULT NOW(),
    
    CONSTRAINT fk_enriched_news FOREIGN KEY (news_id) 
        REFERENCES fact_news_raw(news_id) ON DELETE CASCADE,
    CONSTRAINT fk_enriched_ticker FOREIGN KEY (ticker) 
        REFERENCES dim_ticker(ticker) ON DELETE CASCADE,
    CONSTRAINT chk_sentiment_range CHECK (sentiment_score IS NULL OR (sentiment_score >= -1 AND sentiment_score <= 1)),
    CONSTRAINT chk_confidence_range CHECK (sentiment_confidence IS NULL OR (sentiment_confidence >= 0 AND sentiment_confidence <= 1)),
    CONSTRAINT chk_uncertainty_range CHECK (uncertainty_score IS NULL OR (uncertainty_score >= 0 AND uncertainty_score <= 1)),
    CONSTRAINT chk_relevance_range CHECK (relevance IS NULL OR (relevance >= 0 AND relevance <= 1)),
    CONSTRAINT chk_sentiment_source CHECK (sentiment_source IN ('finnhub', 'rule', 'groq', 'finbert')),
    CONSTRAINT chk_event_type CHECK (event_type IN ('earnings', 'm&a', 'guidance', 'fda', 'financing', 'contract', 'litigation', 'macro', 'other')),
    CONSTRAINT chk_direction CHECK (direction IS NULL OR direction IN ('pos', 'neg', 'neutral'))
);

COMMENT ON TABLE fact_news_enriched IS 'News articles enriched with sentiment scores and event classification';

CREATE INDEX idx_news_enriched_ticker ON fact_news_enriched(ticker);
CREATE INDEX idx_news_enriched_event ON fact_news_enriched(event_type);
CREATE INDEX idx_news_enriched_sentiment ON fact_news_enriched(sentiment_score);

-- ============================================================================
-- FEATURE TABLES
-- ============================================================================

CREATE TABLE feat_ticker_week (
    id BIGSERIAL,
    ticker VARCHAR(20) NOT NULL,
    week_start_monday DATE NOT NULL,
    
    -- News-derived features (from prior completed week)
    news_count INTEGER DEFAULT 0,
    pos_news_count INTEGER DEFAULT 0,
    neg_news_count INTEGER DEFAULT 0,
    avg_sentiment NUMERIC(6, 4),
    sentiment_volatility NUMERIC(6, 4),
    freshness_weighted_sentiment NUMERIC(6, 4),
    
    -- FinBERT-enhanced features
    confidence_weighted_sentiment NUMERIC(6, 4),  -- Sentiment weighted by model confidence
    avg_confidence NUMERIC(6, 4),  -- Average FinBERT confidence score
    forward_looking_count INTEGER DEFAULT 0,  -- Count of guidance/forecast news
    high_uncertainty_count INTEGER DEFAULT 0,  -- Count of uncertain/hedged news
    
    -- Event type counts
    earnings_count INTEGER DEFAULT 0,
    ma_count INTEGER DEFAULT 0,
    guidance_count INTEGER DEFAULT 0,
    fda_count INTEGER DEFAULT 0,
    financing_count INTEGER DEFAULT 0,
    contract_count INTEGER DEFAULT 0,
    litigation_count INTEGER DEFAULT 0,
    macro_count INTEGER DEFAULT 0,
    other_count INTEGER DEFAULT 0,
    
    -- Price-derived features (strictly point-in-time)
    prior_week_return NUMERIC(8, 6),
    prior_4w_momentum NUMERIC(8, 6),
    realized_vol_1w NUMERIC(8, 6),
    volume_zscore_20d NUMERIC(8, 4),
    avg_dollar_vol_20d NUMERIC(22, 2),
    last_close NUMERIC(18, 6),
    
    -- Label (computed for training, NULL for future weeks)
    next_week_return NUMERIC(8, 6),
    label INTEGER,  -- 1 if next_week_return > 0, else 0
    
    -- Metadata
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    PRIMARY KEY (ticker, week_start_monday),
    CONSTRAINT fk_feat_ticker FOREIGN KEY (ticker) 
        REFERENCES dim_ticker(ticker) ON DELETE CASCADE,
    CONSTRAINT chk_label_binary CHECK (label IS NULL OR label IN (0, 1))
);

COMMENT ON TABLE feat_ticker_week IS 'Weekly aggregated features for ML model training and scoring';

CREATE INDEX idx_feat_week_start ON feat_ticker_week(week_start_monday DESC);
CREATE INDEX idx_feat_ticker_week ON feat_ticker_week(ticker, week_start_monday DESC);
CREATE INDEX idx_feat_label ON feat_ticker_week(label) WHERE label IS NOT NULL;

-- ============================================================================
-- SCORING / RESULTS TABLE
-- ============================================================================

CREATE TABLE fact_weekly_scores (
    id BIGSERIAL PRIMARY KEY,
    ticker VARCHAR(20) NOT NULL,
    week_start_monday DATE NOT NULL,
    model_version VARCHAR(50) NOT NULL,
    
    -- Scores
    score NUMERIC(6, 4) NOT NULL,  -- Probability of positive return
    rank INTEGER NOT NULL,
    
    -- Drivers and flags
    key_drivers JSONB,  -- Top contributing features
    risk_flags JSONB,   -- Array of risk flags
    
    -- Snapshot of key metrics at scoring time
    avg_sentiment NUMERIC(6, 4),
    prior_week_return NUMERIC(8, 6),
    realized_vol_1w NUMERIC(8, 6),
    avg_dollar_vol_20d NUMERIC(22, 2),
    
    -- Metadata
    scored_at TIMESTAMPTZ DEFAULT NOW(),
    
    CONSTRAINT fk_score_ticker FOREIGN KEY (ticker) 
        REFERENCES dim_ticker(ticker) ON DELETE CASCADE,
    CONSTRAINT fk_score_model FOREIGN KEY (model_version) 
        REFERENCES dim_model_version(version_id) ON DELETE CASCADE,
    CONSTRAINT uq_score_ticker_week UNIQUE (ticker, week_start_monday, model_version)
);

COMMENT ON TABLE fact_weekly_scores IS 'Weekly model scores and rankings for each ticker';

CREATE INDEX idx_scores_week ON fact_weekly_scores(week_start_monday DESC);
CREATE INDEX idx_scores_rank ON fact_weekly_scores(week_start_monday, rank);

-- ============================================================================
-- HELPER VIEWS
-- ============================================================================

-- View for active tickers with their classification
CREATE OR REPLACE VIEW v_active_tickers AS
SELECT 
    t.ticker,
    t.name,
    t.sector,
    t.industry,
    t.exchange,
    t.country,
    t.market_cap,
    COUNT(DISTINCT p.date) as price_days,
    MAX(p.date) as last_price_date,
    AVG(p.dollar_volume) as avg_dollar_volume
FROM dim_ticker t
LEFT JOIN fact_price_daily p ON t.ticker = p.ticker
WHERE t.is_active = TRUE 
  AND t.is_excluded = FALSE
GROUP BY t.ticker, t.name, t.sector, t.industry, t.exchange, t.country, t.market_cap;

-- View for latest news with sentiment
CREATE OR REPLACE VIEW v_recent_news AS
SELECT 
    r.ticker,
    r.headline,
    r.source,
    r.published_at,
    r.url,
    e.sentiment_score,
    e.sentiment_source,
    e.event_type,
    e.direction
FROM fact_news_raw r
LEFT JOIN fact_news_enriched e ON r.news_id = e.news_id
WHERE r.published_at > NOW() - INTERVAL '14 days'
ORDER BY r.published_at DESC;

-- ============================================================================
-- FUNCTIONS
-- ============================================================================

-- Function to update updated_at timestamp
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Apply trigger to tables with updated_at
CREATE TRIGGER update_dim_ticker_updated_at
    BEFORE UPDATE ON dim_ticker
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

CREATE TRIGGER update_feat_ticker_week_updated_at
    BEFORE UPDATE ON feat_ticker_week
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- GRANT PERMISSIONS (adjust as needed)
-- ============================================================================

-- Example: GRANT ALL PRIVILEGES ON ALL TABLES IN SCHEMA public TO trading_app;
-- Example: GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO trading_app;

-- ============================================================================
-- VERIFICATION QUERIES (uncomment to test)
-- ============================================================================

-- SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';
-- SELECT * FROM dim_ticker LIMIT 1;
-- SELECT * FROM fact_price_daily LIMIT 1;
