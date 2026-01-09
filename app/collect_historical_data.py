"""
Historical data collection script for model robustness.

Collects extended historical data:
- 2+ years of price data
- 60+ days of news data
- Builds features for 52+ weeks

Usage:
    python -m app.collect_historical_data --prices_years 2 --news_days 60 --features_weeks 52
"""

import argparse
from datetime import date, timedelta

import structlog

from app.build_features import build_features
from app.config import settings
from app.ingest_news import ingest_news
from app.ingest_prices import ingest_prices
from app.utils import configure_logging, load_tickers_from_file

logger = structlog.get_logger()


def collect_historical_data(
    prices_years: int = 2,
    news_days: int = 60,
    features_weeks: int = 52,
    tickers: list[str] | None = None,
) -> dict:
    """
    Collect comprehensive historical data for model robustness.

    Args:
        prices_years: Years of price data to collect
        news_days: Days of news data to collect
        features_weeks: Weeks of features to build
        tickers: Optional list of tickers (default: all from tickers.txt)

    Returns:
        Dict with collection statistics
    """
    configure_logging()

    logger.info(
        "historical_data_collection_start",
        prices_years=prices_years,
        news_days=news_days,
        features_weeks=features_weeks,
    )

    # Load tickers
    if not tickers:
        tickers = load_tickers_from_file()

    logger.info("tickers_loaded", count=len(tickers))

    stats = {}

    # Step 1: Collect price data
    logger.info("step_1_collecting_prices", years=prices_years)
    prices_days = prices_years * 365
    price_stats = ingest_prices(tickers, lookback_days=prices_days)
    stats["prices"] = price_stats
    logger.info(
        "prices_collected",
        records=price_stats.get("records", 0),
        tickers=price_stats.get("tickers_with_data", 0),
    )

    # Step 2: Collect news data
    logger.info("step_2_collecting_news", days=news_days)
    news_stats = ingest_news(tickers=tickers, lookback_days=news_days)
    stats["news"] = news_stats
    logger.info(
        "news_collected",
        articles=news_stats.get("total_inserted", 0),
        tickers=news_stats.get("tickers_processed", 0),
    )

    # Step 3: Enrich news (if needed)
    logger.info("step_3_enriching_news")
    from app.enrich_news import enrich_news

    enrich_stats = enrich_news(lookback_days=news_days)
    stats["news_enrichment"] = enrich_stats
    logger.info(
        "news_enriched",
        enriched=enrich_stats.get("enriched", 0),
        skipped=enrich_stats.get("skipped", 0),
    )

    # Step 4: Build features
    logger.info("step_4_building_features", weeks=features_weeks)
    feature_stats = build_features(weeks_back=features_weeks, compute_labels=True)
    stats["features"] = feature_stats
    logger.info(
        "features_built",
        records=feature_stats.get("total_records", 0),
        weeks=feature_stats.get("weeks_processed", 0),
    )

    logger.info("historical_data_collection_complete", **stats)

    return stats


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Collect comprehensive historical data for model robustness"
    )
    parser.add_argument(
        "--prices_years",
        type=int,
        default=2,
        help="Years of price data to collect (default: 2)",
    )
    parser.add_argument(
        "--news_days",
        type=int,
        default=60,
        help="Days of news data to collect (default: 60)",
    )
    parser.add_argument(
        "--features_weeks",
        type=int,
        default=52,
        help="Weeks of features to build (default: 52)",
    )
    parser.add_argument(
        "--tickers",
        type=str,
        nargs="+",
        help="Optional list of tickers (default: all from tickers.txt)",
    )
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Show what would be done without making changes",
    )

    args = parser.parse_args()

    if args.dry_run:
        print("\n[DRY RUN] Historical Data Collection Plan:")
        print(f"  Price Data: {args.prices_years} years ({args.prices_years * 365} days)")
        print(f"  News Data: {args.news_days} days")
        print(f"  Features: {args.features_weeks} weeks")
        print(f"  Tickers: {'Custom list' if args.tickers else 'All from tickers.txt'}")
        return

    try:
        stats = collect_historical_data(
            prices_years=args.prices_years,
            news_days=args.news_days,
            features_weeks=args.features_weeks,
            tickers=args.tickers,
        )

        print("\n" + "=" * 70)
        print("HISTORICAL DATA COLLECTION COMPLETE")
        print("=" * 70)
        print(f"\nPrice Data:")
        print(f"  Records: {stats['prices'].get('records', 0):,}")
        print(f"  Tickers with data: {stats['prices'].get('tickers_with_data', 0)}")
        print(f"\nNews Data:")
        print(f"  Articles inserted: {stats['news'].get('total_inserted', 0):,}")
        print(f"  Tickers processed: {stats['news'].get('tickers_processed', 0)}")
        print(f"\nNews Enrichment:")
        print(f"  Enriched: {stats['news_enrichment'].get('enriched', 0):,}")
        print(f"\nFeatures:")
        print(f"  Records: {stats['features'].get('total_records', 0):,}")
        print(f"  Weeks processed: {stats['features'].get('weeks_processed', 0)}")
        print("=" * 70)

    except Exception as e:
        logger.exception("collection_failed", error=str(e))
        print(f"\n✗ Collection failed: {e}")
        exit(1)


if __name__ == "__main__":
    main()
