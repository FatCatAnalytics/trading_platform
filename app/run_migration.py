"""Run database migrations to add new feature columns."""

import sys
from pathlib import Path

from app.db import get_session
from sqlalchemy import text

# Migration 1: Technical indicators
migration_1_sql = """
ALTER TABLE feat_ticker_week
ADD COLUMN IF NOT EXISTS rsi_14 NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS macd NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS macd_signal NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS macd_histogram NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS bb_position NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS price_vs_sma20 NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS price_vs_sma50 NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS atr_14 NUMERIC(8, 6),
ADD COLUMN IF NOT EXISTS stoch_k NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS stoch_d NUMERIC(6, 4);
"""

# Migration 2: Market features
migration_2_sql = """
ALTER TABLE feat_ticker_week
ADD COLUMN IF NOT EXISTS spy_correlation NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS sector_return NUMERIC(8, 6);
"""

# Migration 3: News quality scores (for fact_news_enriched)
migration_3_sql = """
ALTER TABLE fact_news_enriched
ADD COLUMN IF NOT EXISTS quality_score NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS source_credibility_score NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS content_quality_score NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS ticker_relevance_score NUMERIC(6, 4);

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

CREATE INDEX IF NOT EXISTS idx_news_enriched_quality ON fact_news_enriched(quality_score);
"""

# Migration 4: Quality-weighted features (for feat_ticker_week)
migration_4_sql = """
ALTER TABLE feat_ticker_week
ADD COLUMN IF NOT EXISTS quality_weighted_sentiment NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS time_decay_weighted_sentiment NUMERIC(6, 4),
ADD COLUMN IF NOT EXISTS avg_quality_score NUMERIC(6, 4);
"""

# Migration 5: Trade feedback system
migration_5_sql_path = Path(__file__).parent / "migrations" / "add_trade_feedback.sql"
if migration_5_sql_path.exists():
    migration_5_sql_content = migration_5_sql_path.read_text()
else:
    migration_5_sql_content = ""

if __name__ == "__main__":
    migrations = sys.argv[1:] if len(sys.argv) > 1 else ["all"]
    
    if "all" in migrations or "technical" in migrations:
        print("Running migration 1: Add technical indicator columns...")
        with get_session() as session:
            session.execute(text(migration_1_sql))
            session.commit()
        print("✓ Technical indicators migration completed!")
    
    if "all" in migrations or "market" in migrations:
        print("Running migration 2: Add market feature columns...")
        with get_session() as session:
            session.execute(text(migration_2_sql))
            session.commit()
        print("✓ Market features migration completed!")
    
    if "all" in migrations or "news_quality" in migrations:
        print("Running migration 3: Add news quality score columns...")
        with get_session() as session:
            session.execute(text(migration_3_sql))
            session.commit()
        print("✓ News quality scores migration completed!")
    
    if "all" in migrations or "quality_features" in migrations:
        print("Running migration 4: Add quality-weighted feature columns...")
        with get_session() as session:
            session.execute(text(migration_4_sql))
            session.commit()
        print("✓ Quality features migration completed!")
    
    if "all" in migrations or "feedback" in migrations:
        if migration_5_sql_content:
            print("Running migration 5: Add trade feedback system tables...")
            with get_session() as session:
                session.execute(text(migration_5_sql_content))
                session.commit()
            print("✓ Trade feedback system migration completed!")
        else:
            print("⚠ Migration 5 SQL file not found, skipping...")
    
    print("\n✓ All migrations completed successfully!")
