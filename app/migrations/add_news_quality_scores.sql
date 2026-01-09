-- Migration: Add news quality scoring columns to fact_news_enriched
-- Adds quality_score, source_credibility_score, content_quality_score, ticker_relevance_score

ALTER TABLE fact_news_enriched
ADD COLUMN IF NOT EXISTS quality_score NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS source_credibility_score NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS content_quality_score NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS ticker_relevance_score NUMERIC(6, 4);

-- Add constraints
ALTER TABLE fact_news_enriched
ADD CONSTRAINT chk_quality_score_range CHECK (
    quality_score IS NULL OR (quality_score >= 0 AND quality_score <= 1)
);

ALTER TABLE fact_news_enriched
ADD CONSTRAINT chk_source_credibility_range CHECK (
    source_credibility_score IS NULL OR (source_credibility_score >= 0 AND source_credibility_score <= 1)
);

ALTER TABLE fact_news_enriched
ADD CONSTRAINT chk_content_quality_range CHECK (
    content_quality_score IS NULL OR (content_quality_score >= 0 AND content_quality_score <= 1)
);

ALTER TABLE fact_news_enriched
ADD CONSTRAINT chk_ticker_relevance_range CHECK (
    ticker_relevance_score IS NULL OR (ticker_relevance_score >= 0 AND ticker_relevance_score <= 1)
);

-- Add index for quality filtering
CREATE INDEX IF NOT EXISTS idx_news_enriched_quality ON fact_news_enriched(quality_score);

COMMENT ON COLUMN fact_news_enriched.quality_score IS 'Overall quality score (0.0-1.0) combining source credibility, content quality, and ticker relevance';
COMMENT ON COLUMN fact_news_enriched.source_credibility_score IS 'Source credibility score (0.0-1.0) based on known financial news sources';
COMMENT ON COLUMN fact_news_enriched.content_quality_score IS 'Content quality score (0.0-1.0) based on headline/summary completeness';
COMMENT ON COLUMN fact_news_enriched.ticker_relevance_score IS 'Ticker relevance score (0.0-1.0) based on ticker mentions and financial keywords';
