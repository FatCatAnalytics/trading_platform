-- Migration: Add technical indicator columns to feat_ticker_week
-- Run with: psql $DATABASE_URL -f app/migrations/add_technical_indicators.sql

ALTER TABLE feat_ticker_week
ADD COLUMN IF NOT EXISTS rsi_14 NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS macd NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS macd_signal NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS macd_histogram NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS bb_position NUMERIC(6, 4),  -- Position within Bollinger Bands (0-1)
ADD COLUMN IF NOT EXISTS price_vs_sma20 NUMERIC(8, 6),  -- (price - sma20) / sma20
ADD COLUMN IF NOT EXISTS price_vs_sma50 NUMERIC(8, 6),  -- (price - sma50) / sma50
ADD COLUMN IF NOT EXISTS atr_14 NUMERIC(8, 6),  -- Average True Range
ADD COLUMN IF NOT EXISTS stoch_k NUMERIC(6, 4),  -- Stochastic %K
ADD COLUMN IF NOT EXISTS stoch_d NUMERIC(6, 4);  -- Stochastic %D

COMMENT ON COLUMN feat_ticker_week.rsi_14 IS 'Relative Strength Index (14 period)';
COMMENT ON COLUMN feat_ticker_week.macd IS 'MACD line';
COMMENT ON COLUMN feat_ticker_week.macd_signal IS 'MACD signal line';
COMMENT ON COLUMN feat_ticker_week.macd_histogram IS 'MACD histogram';
COMMENT ON COLUMN feat_ticker_week.bb_position IS 'Price position within Bollinger Bands (0=lower, 1=upper)';
COMMENT ON COLUMN feat_ticker_week.price_vs_sma20 IS 'Price deviation from 20-day SMA';
COMMENT ON COLUMN feat_ticker_week.price_vs_sma50 IS 'Price deviation from 50-day SMA';
COMMENT ON COLUMN feat_ticker_week.atr_14 IS 'Average True Range (14 period)';
COMMENT ON COLUMN feat_ticker_week.stoch_k IS 'Stochastic Oscillator %K';
COMMENT ON COLUMN feat_ticker_week.stoch_d IS 'Stochastic Oscillator %D';
