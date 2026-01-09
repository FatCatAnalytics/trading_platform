-- ============================================================================
-- Trade Feedback System
-- ============================================================================
-- Tracks executed trades and their outcomes for learning and improvement
-- ============================================================================

-- Table to track executed trades and their outcomes
CREATE TABLE IF NOT EXISTS fact_trade_executions (
    id BIGSERIAL PRIMARY KEY,
    
    -- Trade identification
    ticker VARCHAR(20) NOT NULL,
    week_start_monday DATE NOT NULL,
    strategy VARCHAR(50) NOT NULL,  -- 'conservative' or 'concentrated'
    model_version VARCHAR(50) NOT NULL,
    
    -- Entry details
    entry_date DATE NOT NULL,
    entry_price NUMERIC(18, 6) NOT NULL,
    entry_order_id VARCHAR(100),  -- Alpaca order ID
    shares INTEGER NOT NULL,
    position_value NUMERIC(18, 2) NOT NULL,
    
    -- Model prediction at entry
    model_score NUMERIC(6, 4) NOT NULL,  -- Score at time of entry
    predicted_positive BOOLEAN,  -- True if score > 0.5
    
    -- Exit details
    exit_date DATE,  -- NULL if still open
    exit_price NUMERIC(18, 6),  -- NULL if still open
    exit_order_id VARCHAR(100),  -- Alpaca order ID (if stop loss triggered)
    exit_reason VARCHAR(50),  -- 'friday_close', 'stop_loss', 'trailing_stop', 'manual'
    
    -- Performance metrics
    pnl NUMERIC(18, 2),  -- Profit/Loss in dollars (NULL if still open)
    pnl_pct NUMERIC(8, 4),  -- Profit/Loss percentage (NULL if still open)
    holding_days INTEGER,  -- Days held (NULL if still open)
    is_winner BOOLEAN,  -- True if pnl > 0 (NULL if still open)
    
    -- Risk management
    stop_loss_pct NUMERIC(6, 4),  -- Stop loss percentage used
    stop_loss_price NUMERIC(18, 6),  -- Stop loss price
    stop_loss_triggered BOOLEAN DEFAULT FALSE,
    trailing_stop_pct NUMERIC(6, 4),  -- Trailing stop percentage (if used)
    trailing_stop_triggered BOOLEAN DEFAULT FALSE,
    
    -- Metadata
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    
    CONSTRAINT fk_trade_ticker FOREIGN KEY (ticker) 
        REFERENCES dim_ticker(ticker) ON DELETE CASCADE,
    CONSTRAINT chk_shares_positive CHECK (shares > 0),
    CONSTRAINT chk_entry_price_positive CHECK (entry_price > 0),
    CONSTRAINT chk_pnl_pct_range CHECK (pnl_pct IS NULL OR pnl_pct >= -1.0)
);

COMMENT ON TABLE fact_trade_executions IS 'Tracks executed trades and their outcomes for performance analysis and strategy improvement';

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_trade_week ON fact_trade_executions(week_start_monday DESC);
CREATE INDEX IF NOT EXISTS idx_trade_ticker ON fact_trade_executions(ticker);
CREATE INDEX IF NOT EXISTS idx_trade_strategy ON fact_trade_executions(strategy);
CREATE INDEX IF NOT EXISTS idx_trade_exit_date ON fact_trade_executions(exit_date) WHERE exit_date IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_trade_is_winner ON fact_trade_executions(is_winner) WHERE is_winner IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_trade_open ON fact_trade_executions(exit_date) WHERE exit_date IS NULL;

-- Table to track weekly portfolio performance
CREATE TABLE IF NOT EXISTS fact_weekly_performance (
    id BIGSERIAL PRIMARY KEY,
    
    -- Week identification
    week_start_monday DATE NOT NULL UNIQUE,
    strategy VARCHAR(50) NOT NULL,
    portfolio_value_start NUMERIC(18, 2) NOT NULL,
    
    -- Performance metrics
    portfolio_value_end NUMERIC(18, 2),
    total_return_pct NUMERIC(8, 4),
    total_pnl NUMERIC(18, 2),
    
    -- Trade statistics
    total_trades INTEGER DEFAULT 0,
    winning_trades INTEGER DEFAULT 0,
    losing_trades INTEGER DEFAULT 0,
    win_rate NUMERIC(6, 4),
    
    -- Performance breakdown
    avg_win NUMERIC(18, 2),
    avg_loss NUMERIC(18, 2),
    win_loss_ratio NUMERIC(8, 4),
    largest_win NUMERIC(18, 2),
    largest_loss NUMERIC(18, 2),
    
    -- Risk metrics
    max_drawdown_pct NUMERIC(8, 4),
    sharpe_ratio NUMERIC(8, 4),
    
    -- Metadata
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

COMMENT ON TABLE fact_weekly_performance IS 'Weekly portfolio performance summary for strategy comparison and analysis';

CREATE INDEX IF NOT EXISTS idx_perf_week ON fact_weekly_performance(week_start_monday DESC);
CREATE INDEX IF NOT EXISTS idx_perf_strategy ON fact_weekly_performance(strategy);

-- Table for strategy improvement suggestions
CREATE TABLE IF NOT EXISTS dim_strategy_suggestions (
    id BIGSERIAL PRIMARY KEY,
    
    -- Suggestion metadata
    suggestion_type VARCHAR(50) NOT NULL,  -- 'score_threshold', 'position_sizing', 'stop_loss', 'strategy', 'sector'
    priority INTEGER DEFAULT 5,  -- 1-10, higher = more important
    confidence NUMERIC(6, 4),  -- 0-1, how confident in suggestion
    
    -- Suggestion details
    title VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    current_value VARCHAR(100),
    suggested_value VARCHAR(100),
    rationale TEXT,
    
    -- Supporting data
    supporting_metrics JSONB,  -- Additional data supporting the suggestion
    
    -- Status
    is_applied BOOLEAN DEFAULT FALSE,
    applied_at TIMESTAMPTZ,
    applied_by VARCHAR(100),  -- 'user' or 'auto'
    
    -- Metadata
    created_at TIMESTAMPTZ DEFAULT NOW(),
    expires_at TIMESTAMPTZ  -- Suggestions expire after some time
);

COMMENT ON TABLE dim_strategy_suggestions IS 'ML-generated suggestions for strategy improvement based on trade performance';

CREATE INDEX IF NOT EXISTS idx_suggestions_type ON dim_strategy_suggestions(suggestion_type);
CREATE INDEX IF NOT EXISTS idx_suggestions_priority ON dim_strategy_suggestions(priority DESC);
CREATE INDEX IF NOT EXISTS idx_suggestions_applied ON dim_strategy_suggestions(is_applied) WHERE is_applied = FALSE;
