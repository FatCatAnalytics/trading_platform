"""
News ingestion module for Trading Signals system.

Fetches company news from Finnhub API and stores in fact_news_raw.
Updates dim_ticker with company profile information if missing.

Usage:
    python -m app.ingest_news --lookback_days 8
    python -m app.ingest_news --tickers AAPL MSFT --lookback_days 7
"""

import argparse
from datetime import date, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import text

from app.clients.finnhub import FinnhubClient
from app.config import LONDON_TZ, settings
from app.db import get_session
from app.utils import (
    configure_logging,
    generate_news_id,
    load_tickers_from_file,
    normalize_ticker,
)

logger = structlog.get_logger()


def ensure_ticker_exists(session: Any, ticker: str) -> bool:
    """
    Ensure ticker exists in dim_ticker, creating a stub record if needed.

    Args:
        session: SQLAlchemy session
        ticker: Ticker symbol

    Returns:
        True if ticker exists or was created
    """
    result = session.execute(
        text("SELECT 1 FROM dim_ticker WHERE ticker = :ticker"),
        {"ticker": ticker},
    )
    if result.fetchone():
        return True

    # Create stub record for the ticker
    session.execute(
        text("""
            INSERT INTO dim_ticker (ticker, is_active)
            VALUES (:ticker, TRUE)
            ON CONFLICT (ticker) DO NOTHING
        """),
        {"ticker": ticker},
    )
    logger.debug("ticker_stub_created", ticker=ticker)
    return True


def update_ticker_profile(
    session: Any,
    ticker: str,
    profile: dict,
) -> bool:
    """
    Update dim_ticker with company profile from Finnhub.

    Args:
        session: SQLAlchemy session
        ticker: Ticker symbol
        profile: Finnhub company profile dict

    Returns:
        True if update was performed
    """
    if not profile:
        return False

    session.execute(
        text("""
            UPDATE dim_ticker
            SET
                name = COALESCE(:name, name),
                sector = COALESCE(:sector, sector),
                industry = COALESCE(:industry, industry),
                exchange = COALESCE(:exchange, exchange),
                country = COALESCE(:country, country),
                market_cap = COALESCE(:market_cap, market_cap),
                updated_at = NOW()
            WHERE ticker = :ticker
              AND (name IS NULL OR sector IS NULL OR industry IS NULL)
        """),
        {
            "ticker": ticker,
            "name": profile.get("name"),
            "sector": profile.get("finnhubIndustry"),  # Finnhub uses industry as sector too
            "industry": profile.get("finnhubIndustry"),
            "exchange": profile.get("exchange"),
            "country": profile.get("country"),
            "market_cap": profile.get("marketCapitalization"),
        },
    )
    return True


def ticker_needs_profile(session: Any, ticker: str) -> bool:
    """
    Check if ticker is missing profile information.

    Args:
        session: SQLAlchemy session
        ticker: Ticker symbol

    Returns:
        True if profile data is missing
    """
    result = session.execute(
        text("""
            SELECT 1 FROM dim_ticker
            WHERE ticker = :ticker
              AND (name IS NULL OR industry IS NULL)
        """),
        {"ticker": ticker},
    )
    return result.fetchone() is not None


def insert_news_articles(
    session: Any,
    ticker: str,
    articles: list[dict],
) -> int:
    """
    Insert news articles into fact_news_raw with deduplication.

    Uses deterministic news_id based on source + headline + published_at + url
    for robust deduplication. The ON CONFLICT clause ensures no duplicates.

    Args:
        session: SQLAlchemy session
        ticker: Ticker symbol
        articles: List of Finnhub news article dicts

    Returns:
        Number of new articles inserted
    """
    if not articles:
        return 0

    inserted_count = 0

    for article in articles:
        # Convert Unix timestamp to timezone-aware datetime
        published_ts = article.get("datetime", 0)
        published_at = datetime.fromtimestamp(published_ts, tz=LONDON_TZ)

        # Generate deterministic news_id for deduplication
        # Combines source + headline + published_at + url for uniqueness
        # This handles most duplicate cases (same article from same source)
        news_id = generate_news_id(
            source=article.get("source", ""),
            headline=article.get("headline", ""),
            published_at=published_at.isoformat(),
            url=article.get("url", ""),
        )

        result = session.execute(
            text("""
                INSERT INTO fact_news_raw (
                    news_id, ticker, headline, summary, source,
                    url, image_url, published_at, finnhub_id
                )
                VALUES (
                    :news_id, :ticker, :headline, :summary, :source,
                    :url, :image_url, :published_at, :finnhub_id
                )
                ON CONFLICT (news_id) DO NOTHING
            """),
            {
                "news_id": news_id,
                "ticker": ticker,
                "headline": article.get("headline", ""),
                "summary": article.get("summary"),
                "source": article.get("source"),
                "url": article.get("url"),
                "image_url": article.get("image"),
                "published_at": published_at,
                "finnhub_id": article.get("id"),
            },
        )
        if result.rowcount > 0:
            inserted_count += 1

    return inserted_count


def ingest_news_for_ticker(
    client: FinnhubClient,
    session: Any,
    ticker: str,
    from_date: date,
    to_date: date,
) -> dict[str, int]:
    """
    Ingest news for a single ticker.

    Args:
        client: FinnhubClient instance
        session: SQLAlchemy session
        ticker: Ticker symbol
        from_date: Start date for news query
        to_date: End date for news query

    Returns:
        Dict with counts: {"articles_fetched": N, "articles_inserted": M}
    """
    # Ensure ticker exists in dim_ticker (FK constraint)
    ensure_ticker_exists(session, ticker)

    # Update profile if missing
    if ticker_needs_profile(session, ticker):
        profile = client.get_company_profile(ticker)
        if profile:
            update_ticker_profile(session, ticker, profile)
            logger.info("ticker_profile_updated", ticker=ticker, name=profile.get("name"))

    # Fetch news from Finnhub
    articles = client.get_company_news(ticker, from_date, to_date)

    # Insert articles with deduplication
    inserted = insert_news_articles(session, ticker, articles)

    return {
        "articles_fetched": len(articles),
        "articles_inserted": inserted,
    }


def ingest_news(
    tickers: list[str] | None = None,
    lookback_days: int = 8,
) -> dict[str, Any]:
    """
    Ingest news for all tickers.

    Args:
        tickers: Optional list of tickers (default: load from tickers.txt)
        lookback_days: Number of days to look back for news

    Returns:
        Summary dict with totals and per-ticker stats
    """
    # Configure logging
    configure_logging()

    # Load tickers
    if tickers:
        tickers = [normalize_ticker(t) for t in tickers]
    else:
        tickers = load_tickers_from_file()

    logger.info(
        "ingest_news_start",
        ticker_count=len(tickers),
        lookback_days=lookback_days,
    )

    # Calculate date range
    to_date = date.today()
    from_date = to_date - timedelta(days=lookback_days)

    logger.info(
        "date_range",
        from_date=str(from_date),
        to_date=str(to_date),
    )

    # Initialize client
    client = FinnhubClient()

    # Track statistics
    total_fetched = 0
    total_inserted = 0
    ticker_stats: dict[str, dict] = {}
    errors: list[dict] = []

    with get_session() as session:
        for idx, ticker in enumerate(tickers, 1):
            try:
                stats = ingest_news_for_ticker(
                    client=client,
                    session=session,
                    ticker=ticker,
                    from_date=from_date,
                    to_date=to_date,
                )
                ticker_stats[ticker] = stats
                total_fetched += stats["articles_fetched"]
                total_inserted += stats["articles_inserted"]

            except Exception as e:
                logger.error(
                    "ingest_news_ticker_error",
                    ticker=ticker,
                    error=str(e),
                )
                errors.append({"ticker": ticker, "error": str(e)})

            # Log progress every 10 tickers
            if idx % 10 == 0:
                logger.info(
                    "ingest_news_progress",
                    processed=idx,
                    total=len(tickers),
                    pct_complete=round(100 * idx / len(tickers), 1),
                    articles_fetched=total_fetched,
                    articles_inserted=total_inserted,
                )

    summary = {
        "tickers_processed": len(tickers),
        "tickers_with_errors": len(errors),
        "total_articles_fetched": total_fetched,
        "total_articles_inserted": total_inserted,
        "date_range": f"{from_date} to {to_date}",
        "errors": errors,
    }

    logger.info(
        "ingest_news_complete",
        **{k: v for k, v in summary.items() if k != "errors"},
    )

    return summary


def main() -> None:
    """CLI entry point for news ingestion."""
    parser = argparse.ArgumentParser(
        description="Ingest company news from Finnhub API",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--lookback_days",
        type=int,
        default=settings.default_news_lookback_days,
        help="Number of days to look back for news",
    )
    parser.add_argument(
        "--tickers",
        type=str,
        nargs="*",
        help="Specific tickers to process (default: all from tickers.txt)",
    )

    args = parser.parse_args()

    summary = ingest_news(
        tickers=args.tickers,
        lookback_days=args.lookback_days,
    )

    # Print summary
    print("\n" + "=" * 60)
    print("NEWS INGESTION SUMMARY")
    print("=" * 60)
    print(f"Date Range:          {summary['date_range']}")
    print(f"Tickers Processed:   {summary['tickers_processed']}")
    print(f"Articles Fetched:    {summary['total_articles_fetched']}")
    print(f"Articles Inserted:   {summary['total_articles_inserted']}")
    print(f"Errors:              {summary['tickers_with_errors']}")
    print("=" * 60)

    if summary["errors"]:
        print("\nErrors:")
        for err in summary["errors"]:
            print(f"  - {err['ticker']}: {err['error']}")


if __name__ == "__main__":
    main()
