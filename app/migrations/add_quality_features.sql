-- Migration: Add quality-weighted sentiment features to feat_ticker_week
-- Adds quality_weighted_sentiment, time_decay_weighted_sentiment, avg_quality_score

ALTER TABLE feat_ticker_week
ADD COLUMN IF NOT EXISTS quality_weighted_sentiment NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS time_decay_weighted_sentiment NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS avg_quality_score NUMERIC(6, 4);

COMMENT ON COLUMN feat_ticker_week.quality_weighted_sentiment IS 'Sentiment weighted by news quality score (higher quality = higher weight)';
COMMENT ON COLUMN feat_ticker_week.time_decay_weighted_sentiment IS 'Sentiment weighted by time decay (more recent = higher weight, exponential decay with 2-day half-life)';
COMMENT ON COLUMN feat_ticker_week.avg_quality_score IS 'Average quality score of news articles for the week';
