-- Migration: Add market regime and cross-asset feature columns to feat_ticker_week
-- Run with: psql $DATABASE_URL -f app/migrations/add_market_features.sql

ALTER TABLE feat_ticker_week
ADD COLUMN IF NOT EXISTS spy_correlation NUMERIC(6, 4),  -- Correlation with SPY (market beta)
ADD COLUMN IF NOT EXISTS sector_return NUMERIC(8, 6);  -- Sector ETF return

COMMENT ON COLUMN feat_ticker_week.spy_correlation IS 'Correlation with SPY over 60-day lookback (market beta)';
COMMENT ON COLUMN feat_ticker_week.sector_return IS 'Sector ETF return over prior week';
