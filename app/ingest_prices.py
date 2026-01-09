"""
Price ingestion module for Trading Signals system.

Fetches daily OHLCV data from Yahoo Finance and loads into fact_price_daily.
Ensures dim_ticker records exist before inserting prices.
"""

import argparse
from datetime import date, datetime, timedelta

import pandas as pd
import structlog
from sqlalchemy import text

from app.clients.yahoo import YahooFinanceClient
from app.config import PROJECT_ROOT, settings
from app.db import get_session
from app.utils import configure_logging, load_tickers_from_file

logger = structlog.get_logger()

# Default tickers file path
DEFAULT_TICKERS_FILE = PROJECT_ROOT / "tickers.txt"


def ensure_tickers_exist(tickers: list[str]) -> int:
    """
    Ensure tickers exist in dim_ticker table (insert if not exists).

    Args:
        tickers: List of ticker symbols

    Returns:
        Number of new tickers inserted
    """
    if not tickers:
        return 0

    records = [{"ticker": t, "is_active": True} for t in tickers]

    with get_session() as session:
        # Use ON CONFLICT DO NOTHING to insert only new tickers
        stmt = text("""
            INSERT INTO dim_ticker (ticker, is_active)
            VALUES (:ticker, :is_active)
            ON CONFLICT (ticker) DO NOTHING
        """)
        for record in records:
            session.execute(stmt, record)

    logger.info("dim_ticker_ensured", tickers_count=len(tickers))
    return len(tickers)


def upsert_prices(df: pd.DataFrame) -> int:
    """
    Upsert price records into fact_price_daily.

    Note: dollar_volume is a GENERATED column computed by the database.

    Args:
        df: DataFrame with columns: ticker, date, open, high, low, close, volume, adj_close

    Returns:
        Number of records upserted
    """
    if df.empty:
        return 0

    # Ensure required columns exist
    required_cols = ["ticker", "date", "open", "high", "low", "close", "volume"]
    missing = set(required_cols) - set(df.columns)
    if missing:
        raise ValueError(f"Missing required columns: {missing}")

    # Prepare records - exclude dollar_volume as it's auto-generated
    records = df[["ticker", "date", "open", "high", "low", "close", "volume", "adj_close"]].to_dict(
        orient="records"
    )

    # Convert dates to proper format
    for rec in records:
        if isinstance(rec["date"], datetime):
            rec["date"] = rec["date"].date()

    with get_session() as session:
        stmt = text("""
            INSERT INTO fact_price_daily (ticker, date, open, high, low, close, volume, adj_close)
            VALUES (:ticker, :date, :open, :high, :low, :close, :volume, :adj_close)
            ON CONFLICT (ticker, date) DO UPDATE SET
                open = EXCLUDED.open,
                high = EXCLUDED.high,
                low = EXCLUDED.low,
                close = EXCLUDED.close,
                volume = EXCLUDED.volume,
                adj_close = EXCLUDED.adj_close,
                ingested_at = NOW()
        """)
        for record in records:
            session.execute(stmt, record)

    logger.info("prices_upserted", records=len(records))
    return len(records)


def ingest_prices(
    tickers: list[str],
    lookback_days: int = 90,
    batch_size: int = 50,
) -> dict:
    """
    Ingest EOD prices for given tickers from Yahoo Finance.

    Args:
        tickers: List of ticker symbols
        lookback_days: Number of days to fetch
        batch_size: Number of tickers per batch (yfinance can fetch multiple at once)

    Returns:
        Dict with ingestion statistics
    """
    configure_logging()

    if not tickers:
        logger.warning("ingest_prices_no_tickers")
        return {"tickers": 0, "records": 0, "errors": 0}

    # Calculate date range
    end_date = date.today()
    start_date = end_date - timedelta(days=lookback_days)

    logger.info(
        "ingest_prices_start",
        tickers_count=len(tickers),
        date_from=str(start_date),
        date_to=str(end_date),
        lookback_days=lookback_days,
        source="yahoo_finance",
    )

    # Ensure all tickers exist in dim_ticker
    ensure_tickers_exist(tickers)

    # Initialize Yahoo Finance client
    client = YahooFinanceClient()

    total_records = 0
    total_errors = 0
    processed_tickers: set[str] = set()
    errors_list: list[dict] = []

    # Process in batches (yfinance can download multiple tickers at once)
    total_batches = (len(tickers) + batch_size - 1) // batch_size

    for batch_idx in range(0, len(tickers), batch_size):
        batch = tickers[batch_idx : batch_idx + batch_size]
        batch_num = batch_idx // batch_size + 1

        logger.info(
            "processing_batch",
            batch=batch_num,
            total_batches=total_batches,
            tickers_in_batch=len(batch),
        )

        try:
            # Fetch prices for all tickers in batch
            df = client.get_multiple_prices(batch, start_date, end_date)

            if df.empty:
                logger.warning("batch_no_data", batch=batch_num, sample_tickers=batch[:5])
                continue

            # Upsert to database
            records = upsert_prices(df)
            total_records += records

            # Track which tickers had data
            tickers_with_data = set(df["ticker"].unique())
            processed_tickers.update(tickers_with_data)

            # Track tickers without data as warnings (not errors)
            tickers_without_data = set(batch) - tickers_with_data
            for ticker in tickers_without_data:
                logger.warning("ticker_no_data", ticker=ticker)

            logger.info(
                "batch_completed",
                batch=batch_num,
                records_upserted=records,
                tickers_with_data=len(tickers_with_data),
                tickers_without_data=len(tickers_without_data),
            )

        except Exception as e:
            total_errors += 1
            errors_list.append({"batch": batch_num, "error": str(e)})
            logger.error(
                "batch_failed",
                batch=batch_num,
                error=str(e),
            )

    stats = {
        "tickers_requested": len(tickers),
        "tickers_with_data": len(processed_tickers),
        "records": total_records,
        "errors": total_errors,
        "date_from": str(start_date),
        "date_to": str(end_date),
        "errors_list": errors_list,
    }

    logger.info("ingest_prices_complete", **{k: v for k, v in stats.items() if k != "errors_list"})
    return stats


def main() -> None:
    """CLI entry point for price ingestion."""
    parser = argparse.ArgumentParser(
        description="Ingest EOD prices from Yahoo Finance into fact_price_daily",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--lookback_days",
        type=int,
        default=settings.default_lookback_days,
        help="Number of days to fetch",
    )
    parser.add_argument(
        "--tickers",
        type=str,
        nargs="*",
        help="Specific tickers to ingest (default: load from tickers.txt)",
    )
    parser.add_argument(
        "--tickers_file",
        type=str,
        default=str(DEFAULT_TICKERS_FILE),
        help="Path to tickers file",
    )
    parser.add_argument(
        "--batch_size",
        type=int,
        default=50,
        help="Number of tickers per batch",
    )
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Show what would be done without making changes",
    )

    args = parser.parse_args()

    # Load tickers
    if args.tickers:
        tickers = [t.upper().strip() for t in args.tickers]
        logger.info("using_cli_tickers", count=len(tickers))
    else:
        tickers = load_tickers_from_file(args.tickers_file)
        logger.info("loaded_tickers_from_file", file=args.tickers_file, count=len(tickers))

    if args.dry_run:
        print(f"\n[DRY RUN] Would ingest prices for {len(tickers)} tickers")
        print(f"  Source: Yahoo Finance (yfinance)")
        print(f"  Lookback: {args.lookback_days} days")
        print(f"  Date range: {date.today() - timedelta(days=args.lookback_days)} to {date.today()}")
        print(f"  Batch size: {args.batch_size}")
        print(f"  Sample tickers: {tickers[:10]}")
        return

    # Run ingestion
    stats = ingest_prices(
        tickers=tickers,
        lookback_days=args.lookback_days,
        batch_size=args.batch_size,
    )

    # Print summary
    print("\n" + "=" * 60)
    print("PRICE INGESTION COMPLETE (Yahoo Finance)")
    print("=" * 60)
    print(f"Tickers requested:  {stats['tickers_requested']}")
    print(f"Tickers with data:  {stats['tickers_with_data']}")
    print(f"Records upserted:   {stats['records']}")
    print(f"Errors:             {stats['errors']}")
    print(f"Date range:         {stats['date_from']} to {stats['date_to']}")
    print("=" * 60)

    if stats.get("errors_list"):
        print("\nBatches with errors:")
        for err in stats["errors_list"][:10]:
            print(f"  - Batch {err.get('batch', 'N/A')}: {err['error']}")


if __name__ == "__main__":
    main()
