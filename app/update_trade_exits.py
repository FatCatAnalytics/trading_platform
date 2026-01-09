"""
Update trade exits by checking Friday close prices for completed weeks.

This script:
1. Finds open trades (exit_date IS NULL)
2. Checks if the week has ended (Friday has passed)
3. Gets Friday close price from fact_price_daily
4. Updates trade with exit information and calculates P&L
"""

import argparse
from datetime import date, datetime, timedelta
from typing import Any, Optional

import structlog
from sqlalchemy import text

from app.config import LONDON_TZ, get_week_start
from app.db import fetch_dataframe, fetch_one, get_session
from app.feedback_system import update_trade_exit
from app.utils import configure_logging

logger = structlog.get_logger()


def get_friday_close_price(ticker: str, week_start: date) -> Optional[float]:
    """
    Get Friday close price for a given week.
    
    Args:
        ticker: Stock ticker
        week_start: Monday of the week
        
    Returns:
        Friday close price, or None if not found
    """
    friday = week_start + timedelta(days=4)  # Friday of that week
    
    query = """
        SELECT close
        FROM fact_price_daily
        WHERE ticker = :ticker
          AND date = :friday
    """
    
    row = fetch_one(query, {"ticker": ticker, "friday": friday})
    
    if row and row["close"]:
        return float(row["close"])
    
    return None


def update_weekly_trade_exits(week_start: Optional[date] = None) -> dict[str, Any]:
    """
    Update trade exits for completed weeks.
    
    Args:
        week_start: Specific week to update (default: last completed week)
        
    Returns:
        Dict with update statistics
    """
    if week_start is None:
        # Default to last completed week (Friday has passed)
        today = date.today()
        # Get Monday of current week
        current_week_start = get_week_start(today)
        # Last completed week is the week before current week
        week_start = current_week_start - timedelta(days=7)
    
    friday = week_start + timedelta(days=4)
    
    # Only update if Friday has passed
    if friday > date.today():
        logger.info("week_not_completed", week_start=str(week_start), friday=str(friday))
        return {"error": f"Week {week_start} not completed yet (Friday: {friday})"}
    
    # Get all open trades for this week
    query = """
        SELECT 
            id,
            ticker,
            week_start_monday,
            entry_price,
            shares,
            stop_loss_triggered,
            trailing_stop_triggered
        FROM fact_trade_executions
        WHERE week_start_monday = :week_start
          AND exit_date IS NULL
    """
    
    open_trades = fetch_dataframe(query, {"week_start": week_start})
    
    if open_trades.empty:
        logger.info("no_open_trades", week_start=str(week_start))
        return {"updated": 0, "week_start": str(week_start), "message": "No open trades found"}
    
    updated = 0
    failed = 0
    
    for _, trade in open_trades.iterrows():
        ticker = trade["ticker"]
        trade_id = int(trade["id"])
        
        # Get Friday close price
        friday_close = get_friday_close_price(ticker, week_start)
        
        if friday_close is None:
            logger.warning("friday_close_not_found", ticker=ticker, week_start=str(week_start))
            failed += 1
            continue
        
        # Check if stop loss was triggered (price dropped below stop loss)
        entry_price = float(trade["entry_price"])
        stop_loss_triggered = False
        trailing_stop_triggered = False
        exit_reason = "friday_close"
        
        # Check if we have stop loss info
        query_stop = """
            SELECT stop_loss_price, stop_loss_triggered, trailing_stop_triggered
            FROM fact_trade_executions
            WHERE id = :trade_id
        """
        stop_info = fetch_one(query_stop, {"trade_id": trade_id})
        
        if stop_info:
            if stop_info["stop_loss_price"] and friday_close <= stop_info["stop_loss_price"]:
                stop_loss_triggered = True
                exit_reason = "stop_loss"
            if stop_info.get("trailing_stop_triggered"):
                trailing_stop_triggered = True
                exit_reason = "trailing_stop"
        
        # Update trade exit
        try:
            update_trade_exit(
                trade_id=trade_id,
                exit_date=friday,
                exit_price=friday_close,
                exit_reason=exit_reason,
                stop_loss_triggered=stop_loss_triggered,
                trailing_stop_triggered=trailing_stop_triggered,
            )
            updated += 1
            logger.info(
                "trade_exit_updated",
                trade_id=trade_id,
                ticker=ticker,
                exit_price=friday_close,
                exit_reason=exit_reason,
            )
        except Exception as e:
            logger.error("trade_exit_update_failed", trade_id=trade_id, ticker=ticker, error=str(e))
            failed += 1
    
    return {
        "week_start": str(week_start),
        "friday": str(friday),
        "updated": updated,
        "failed": failed,
        "total": len(open_trades),
    }


def update_all_completed_weeks() -> dict[str, Any]:
    """
    Update all completed weeks (weeks where Friday has passed).
    
    Returns:
        Dict with overall statistics
    """
    # Get all weeks with open trades
    query = """
        SELECT DISTINCT week_start_monday
        FROM fact_trade_executions
        WHERE exit_date IS NULL
        ORDER BY week_start_monday ASC
    """
    
    weeks_df = fetch_dataframe(query)
    
    if weeks_df.empty:
        return {"message": "No open trades to update"}
    
    total_updated = 0
    total_failed = 0
    weeks_processed = []
    
    for _, row in weeks_df.iterrows():
        week_start = row["week_start_monday"]
        result = update_weekly_trade_exits(week_start)
        
        if "error" not in result:
            total_updated += result.get("updated", 0)
            total_failed += result.get("failed", 0)
            weeks_processed.append(week_start)
    
    return {
        "weeks_processed": len(weeks_processed),
        "total_updated": total_updated,
        "total_failed": total_failed,
    }


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Update trade exits for completed weeks"
    )
    parser.add_argument(
        "--week",
        type=str,
        help="Update specific week (YYYY-MM-DD format, Monday)",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Update all completed weeks",
    )
    
    args = parser.parse_args()
    
    configure_logging()
    
    if args.all:
        print("Updating all completed weeks...")
        result = update_all_completed_weeks()
        print(f"\n✓ Updated {result.get('total_updated', 0)} trades")
        print(f"  Failed: {result.get('total_failed', 0)}")
        print(f"  Weeks processed: {result.get('weeks_processed', 0)}")
    elif args.week:
        week_start = datetime.strptime(args.week, "%Y-%m-%d").date()
        if week_start.weekday() != 0:
            print(f"Error: {args.week} is not a Monday")
            return
        
        print(f"Updating trades for week starting {week_start}...")
        result = update_weekly_trade_exits(week_start)
        
        if "error" in result:
            print(f"✗ {result['error']}")
        else:
            print(f"\n✓ Updated {result.get('updated', 0)} trades")
            print(f"  Failed: {result.get('failed', 0)}")
            print(f"  Week: {result.get('week_start')}")
    else:
        # Default: update last completed week
        print("Updating last completed week...")
        result = update_weekly_trade_exits()
        
        if "error" in result:
            print(f"✗ {result['error']}")
        else:
            print(f"\n✓ Updated {result.get('updated', 0)} trades")
            print(f"  Failed: {result.get('failed', 0)}")
            print(f"  Week: {result.get('week_start')}")


if __name__ == "__main__":
    main()
