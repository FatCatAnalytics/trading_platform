"""
Backtesting module for Trading Signals system.

Evaluates actual performance of weekly signals by:
- Loading historical signals from fact_weekly_scores
- Calculating entry (Monday open) and exit (Friday close) prices
- Computing returns, Sharpe ratio, win rate, and other metrics
- Generating performance reports
"""

import argparse
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import text

from app.config import LONDON_TZ, get_current_week_start
from app.db import fetch_dataframe, get_session

logger = structlog.get_logger()


def get_weekly_signals(week_start: date, top_n: int = 25) -> pd.DataFrame:
    """
    Get top N signals for a given week.

    Args:
        week_start: Monday of the week
        top_n: Number of top signals to include

    Returns:
        DataFrame with ticker, score, rank
    """
    query = """
        SELECT 
            ticker,
            score,
            rank,
            key_drivers,
            risk_flags
        FROM fact_weekly_scores
        WHERE week_start_monday = :week_start
          AND rank <= :top_n
        ORDER BY rank ASC
    """
    df = fetch_dataframe(query, {"week_start": week_start, "top_n": top_n})
    return df


def get_entry_exit_prices(ticker: str, week_start: date) -> dict[str, float | None]:
    """
    Get entry (Monday open) and exit (Friday close) prices for a week.

    Args:
        ticker: Ticker symbol
        week_start: Monday of the week

    Returns:
        Dict with 'entry_price' and 'exit_price' (None if missing data)
    """
    week_end = week_start + timedelta(days=4)  # Friday

    query = """
        SELECT date, open, close
        FROM fact_price_daily
        WHERE ticker = :ticker
          AND date >= :start_date
          AND date <= :end_date
        ORDER BY date
    """
    df = fetch_dataframe(
        query,
        {
            "ticker": ticker,
            "start_date": week_start,
            "end_date": week_end,
        },
    )

    if df.empty or len(df) < 2:
        return {"entry_price": None, "exit_price": None}

    # Entry = Monday open, Exit = Friday close
    entry_price = df["open"].iloc[0]
    exit_price = df["close"].iloc[-1]

    return {
        "entry_price": float(entry_price),
        "exit_price": float(exit_price),
    }


def calculate_weekly_returns(
    week_start: date, top_n: int = 25
) -> pd.DataFrame:
    """
    Calculate returns for all signals in a given week.

    Args:
        week_start: Monday of the week
        top_n: Number of top signals to include

    Returns:
        DataFrame with ticker, entry, exit, return columns
    """
    signals = get_weekly_signals(week_start, top_n)

    if signals.empty:
        logger.warning("no_signals_for_week", week_start=str(week_start))
        return pd.DataFrame()

    results = []

    for _, signal in signals.iterrows():
        ticker = signal["ticker"]
        prices = get_entry_exit_prices(ticker, week_start)

        if prices["entry_price"] is None or prices["exit_price"] is None:
            logger.debug(
                "missing_price_data",
                ticker=ticker,
                week_start=str(week_start),
            )
            continue

        entry = prices["entry_price"]
        exit_price = prices["exit_price"]
        return_pct = (exit_price - entry) / entry

        results.append(
            {
                "week_start": week_start,
                "ticker": ticker,
                "rank": signal["rank"],
                "score": signal["score"],
                "entry_price": entry,
                "exit_price": exit_price,
                "return_pct": return_pct,
                "return_dollar": exit_price - entry,  # Per share
            }
        )

    return pd.DataFrame(results)


def backtest_period(
    start_date: date,
    end_date: date,
    top_n: int = 25,
    position_size_pct: float = 0.04,
) -> dict[str, Any]:
    """
    Backtest weekly signals over a date range.

    Args:
        start_date: First Monday to backtest
        end_date: Last Monday to backtest
        top_n: Number of top signals per week
        position_size_pct: Position size as % of portfolio (default 4%)

    Returns:
        Dict with performance metrics
    """
    logger.info(
        "backtest_started",
        start_date=str(start_date),
        end_date=str(end_date),
        top_n=top_n,
        position_size_pct=position_size_pct,
    )

    # Generate list of week starts
    week_starts = []
    current = start_date
    while current <= end_date:
        if current.weekday() == 0:  # Monday
            week_starts.append(current)
        current += timedelta(days=1)

    if not week_starts:
        return {"error": "No valid week starts in date range"}

    # Calculate returns for each week
    all_returns = []
    weekly_stats = []

    for week_start in week_starts:
        week_returns = calculate_weekly_returns(week_start, top_n)

        if week_returns.empty:
            continue

        # Calculate portfolio return for this week (equal-weighted)
        num_positions = len(week_returns)
        if num_positions > 0:
            avg_return = week_returns["return_pct"].mean()
            portfolio_return = avg_return * min(
                num_positions * position_size_pct, 1.0
            )  # Cap at 100%

            weekly_stats.append(
                {
                    "week_start": week_start,
                    "num_signals": num_positions,
                    "avg_return": avg_return,
                    "portfolio_return": portfolio_return,
                    "win_rate": (week_returns["return_pct"] > 0).mean(),
                }
            )

        all_returns.append(week_returns)

    if not all_returns:
        return {"error": "No valid returns calculated"}

    # Combine all returns
    combined_returns = pd.concat(all_returns, ignore_index=True)

    # Calculate portfolio-level returns (weekly)
    portfolio_returns = [w["portfolio_return"] for w in weekly_stats]
    portfolio_df = pd.DataFrame(weekly_stats)

    # Performance metrics
    total_return = (1 + pd.Series(portfolio_returns)).prod() - 1
    num_weeks = len(portfolio_returns)
    annualized_return = (1 + total_return) ** (52 / num_weeks) - 1 if num_weeks > 0 else 0

    # Sharpe ratio (assuming 52 weeks per year, risk-free rate = 0)
    if len(portfolio_returns) > 1:
        returns_series = pd.Series(portfolio_returns)
        sharpe_ratio = (
            returns_series.mean() / returns_series.std() * np.sqrt(52)
            if returns_series.std() > 0
            else 0
        )
    else:
        sharpe_ratio = 0

    # Win rate
    win_rate = (combined_returns["return_pct"] > 0).mean() if not combined_returns.empty else 0

    # Average return per trade
    avg_return_per_trade = combined_returns["return_pct"].mean() if not combined_returns.empty else 0

    # Maximum drawdown
    cumulative = (1 + pd.Series(portfolio_returns)).cumprod()
    running_max = cumulative.cummax()
    drawdown = (cumulative - running_max) / running_max
    max_drawdown = drawdown.min()

    # Per-trade statistics
    positive_trades = combined_returns[combined_returns["return_pct"] > 0]
    negative_trades = combined_returns[combined_returns["return_pct"] <= 0]

    avg_win = positive_trades["return_pct"].mean() if not positive_trades.empty else 0
    avg_loss = negative_trades["return_pct"].mean() if not negative_trades.empty else 0
    win_loss_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0

    metrics = {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "num_weeks": num_weeks,
        "total_trades": len(combined_returns),
        "total_return": float(total_return),
        "annualized_return": float(annualized_return),
        "sharpe_ratio": float(sharpe_ratio),
        "max_drawdown": float(max_drawdown),
        "win_rate": float(win_rate),
        "avg_return_per_trade": float(avg_return_per_trade),
        "avg_win": float(avg_win),
        "avg_loss": float(avg_loss),
        "win_loss_ratio": float(win_loss_ratio),
        "position_size_pct": position_size_pct,
        "top_n": top_n,
    }

    logger.info("backtest_complete", **{k: v for k, v in metrics.items() if isinstance(v, (int, float))})

    return {
        "metrics": metrics,
        "weekly_stats": portfolio_df.to_dict("records"),
        "all_trades": combined_returns.to_dict("records"),
    }


def print_backtest_report(results: dict[str, Any]) -> None:
    """Print formatted backtest results."""
    if "error" in results:
        print(f"\n✗ Backtest Error: {results['error']}")
        return

    metrics = results["metrics"]

    print("\n" + "=" * 70)
    print("BACKTEST RESULTS")
    print("=" * 70)
    print(f"\nPeriod: {metrics['start_date']} to {metrics['end_date']}")
    print(f"Weeks Tested: {metrics['num_weeks']}")
    print(f"Total Trades: {metrics['total_trades']}")
    print(f"\nPerformance Metrics:")
    print(f"  Total Return:        {metrics['total_return']*100:.2f}%")
    print(f"  Annualized Return:   {metrics['annualized_return']*100:.2f}%")
    print(f"  Sharpe Ratio:        {metrics['sharpe_ratio']:.2f}")
    print(f"  Max Drawdown:        {metrics['max_drawdown']*100:.2f}%")
    print(f"\nTrade Statistics:")
    print(f"  Win Rate:            {metrics['win_rate']*100:.1f}%")
    print(f"  Avg Return/Trade:    {metrics['avg_return_per_trade']*100:.2f}%")
    print(f"  Avg Win:             {metrics['avg_win']*100:.2f}%")
    print(f"  Avg Loss:            {metrics['avg_loss']*100:.2f}%")
    print(f"  Win/Loss Ratio:      {metrics['win_loss_ratio']:.2f}")
    print(f"\nStrategy Parameters:")
    print(f"  Top N Signals:       {metrics['top_n']}")
    print(f"  Position Size:       {metrics['position_size_pct']*100:.1f}%")
    print("=" * 70)


def main() -> None:
    """CLI entry point for backtesting."""
    parser = argparse.ArgumentParser(
        description="Backtest weekly trading signals"
    )
    parser.add_argument(
        "--start_date",
        type=str,
        required=True,
        help="Start date (YYYY-MM-DD, must be a Monday)",
    )
    parser.add_argument(
        "--end_date",
        type=str,
        required=True,
        help="End date (YYYY-MM-DD, must be a Monday)",
    )
    parser.add_argument(
        "--top_n",
        type=int,
        default=25,
        help="Number of top signals per week (default: 25)",
    )
    parser.add_argument(
        "--position_size",
        type=float,
        default=0.04,
        help="Position size as % of portfolio (default: 0.04 = 4%%)",
    )

    args = parser.parse_args()

    # Parse dates
    try:
        start_date = date.fromisoformat(args.start_date)
        end_date = date.fromisoformat(args.end_date)
    except ValueError as e:
        print(f"Error: Invalid date format. Use YYYY-MM-DD. {e}")
        return

    # Validate Mondays
    if start_date.weekday() != 0:
        print(f"Error: {args.start_date} is not a Monday")
        return
    if end_date.weekday() != 0:
        print(f"Error: {args.end_date} is not a Monday")
        return

    # Run backtest
    results = backtest_period(
        start_date=start_date,
        end_date=end_date,
        top_n=args.top_n,
        position_size_pct=args.position_size,
    )

    # Print report
    print_backtest_report(results)


if __name__ == "__main__":
    main()
