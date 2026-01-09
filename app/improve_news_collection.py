"""
Enhanced news collection module.

Improves news data collection by:
- Increasing lookback period
- Adding multiple news sources (future)
- Better news aggregation
- News quality scoring
"""

import argparse
from datetime import date, timedelta

import structlog

from app.config import settings
from app.enrich_news import enrich_news
from app.ingest_news import ingest_news
from app.utils import configure_logging, load_tickers_from_file

logger = structlog.get_logger()


def improve_news_collection(
    lookback_days: int = 60,
    tickers: list[str] | None = None,
    enrich: bool = True,
) -> dict:
    """
    Collect extended news data for model robustness.

    Args:
        lookback_days: Days of news to collect (default: 60)
        tickers: Optional list of tickers
        enrich: Whether to enrich news with sentiment

    Returns:
        Dict with collection statistics
    """
    configure_logging()

    logger.info(
        "improved_news_collection_start",
        lookback_days=lookback_days,
        enrich=enrich,
    )

    # Load tickers
    if not tickers:
        tickers = load_tickers_from_file()

    logger.info("tickers_loaded", count=len(tickers))

    # Step 1: Collect news
    logger.info("collecting_news", days=lookback_days)
    news_stats = ingest_news(tickers=tickers, lookback_days=lookback_days)

    logger.info(
        "news_collected",
        articles=news_stats.get("total_inserted", 0),
        tickers=news_stats.get("tickers_processed", 0),
    )

    # Step 2: Enrich news
    if enrich:
        logger.info("enriching_news")
        enrich_stats = enrich_news(lookback_days=lookback_days)
        logger.info(
            "news_enriched",
            enriched=enrich_stats.get("enriched", 0),
            skipped=enrich_stats.get("skipped", 0),
        )
        news_stats["enrichment"] = enrich_stats
    else:
        news_stats["enrichment"] = {"enriched": 0, "skipped": 0}

    logger.info("improved_news_collection_complete")

    return news_stats


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Collect extended news data for model robustness"
    )
    parser.add_argument(
        "--lookback_days",
        type=int,
        default=60,
        help="Days of news to collect (default: 60)",
    )
    parser.add_argument(
        "--tickers",
        type=str,
        nargs="+",
        help="Optional list of tickers (default: all from tickers.txt)",
    )
    parser.add_argument(
        "--no_enrich",
        action="store_true",
        help="Skip news enrichment step",
    )

    args = parser.parse_args()

    try:
        stats = improve_news_collection(
            lookback_days=args.lookback_days,
            tickers=args.tickers,
            enrich=not args.no_enrich,
        )

        print("\n" + "=" * 70)
        print("IMPROVED NEWS COLLECTION COMPLETE")
        print("=" * 70)
        print(f"\nNews Data:")
        print(f"  Articles inserted: {stats.get('total_inserted', 0):,}")
        print(f"  Tickers processed: {stats.get('tickers_processed', 0)}")
        if "enrichment" in stats:
            print(f"\nEnrichment:")
            print(f"  Enriched: {stats['enrichment'].get('enriched', 0):,}")
            print(f"  Skipped: {stats['enrichment'].get('skipped', 0):,}")
        print("=" * 70)

    except Exception as e:
        logger.exception("collection_failed", error=str(e))
        print(f"\n✗ Collection failed: {e}")
        exit(1)


if __name__ == "__main__":
    main()
