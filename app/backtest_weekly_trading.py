"""
Weekly trading backtest module for Trading Signals system.

Backtests weekly swing trading strategy:
- Buy Monday open, sell Friday close
- Uses top N signals from weekly scoring
- Respects industry/ticker filters
"""

import argparse
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import text

from app.config import LONDON_TZ, get_week_start
from app.db import fetch_dataframe
from app.risk_management import calculate_position_sizes

logger = structlog.get_logger()


def get_weekly_signals_for_week(week_start: date, top_n: int = 25) -> pd.DataFrame:
    """
    Get top N weekly signals for a given week.

    Args:
        week_start: Monday of the week
        top_n: Number of top signals

    Returns:
        DataFrame with signals
    """
    query = """
        SELECT 
            ticker,
            score,
            rank,
            avg_sentiment,
            prior_week_return,
            realized_vol_1w,
            avg_dollar_vol_20d
        FROM fact_weekly_scores
        WHERE week_start_monday = :week_start
        ORDER BY rank ASC
        LIMIT :top_n
    """
    return fetch_dataframe(query, {"week_start": week_start, "top_n": top_n})


def get_entry_exit_prices(ticker: str, week_start: date) -> dict[str, float | None]:
    """
    Get entry (Monday open) and exit (Friday close) prices.

    Args:
        ticker: Ticker symbol
        week_start: Monday of the week

    Returns:
        Dict with entry_price and exit_price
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

    entry_price = df["open"].iloc[0]  # Monday open
    exit_price = df["close"].iloc[-1]  # Friday close

    return {
        "entry_price": float(entry_price),
        "exit_price": float(exit_price),
    }


def backtest_weekly_strategy(
    start_week: date,
    end_week: date,
    top_n: int = 25,
    budget_usd: float = 1000.0,
    position_size_method: str = "volatility",
    max_position_size_pct: float = 0.05,  # 5% max per position
    slippage_pct: float = 0.001,  # 0.1% slippage per trade
    commission_per_trade: float = 0.0,  # $0 for most brokers now
) -> dict[str, Any]:
    """
    Backtest weekly trading strategy.

    Args:
        start_week: First Monday to trade
        end_week: Last Monday to trade
        top_n: Number of top signals per week
        budget_usd: Starting budget in USD
        position_size_method: Sizing method ('equal', 'volatility', 'kelly')
        max_position_size_pct: Maximum position size
        slippage_pct: Estimated slippage per trade (default 0.1%)
        commission_per_trade: Commission per trade in USD

    Returns:
        Dict with backtest results
    """
    logger.info(
        "weekly_backtest_start",
        start_week=str(start_week),
        end_week=str(end_week),
        top_n=top_n,
        budget_usd=budget_usd,
        slippage_pct=slippage_pct,
    )

    # Generate list of week starts (Mondays)
    week_starts = []
    current = start_week
    while current <= end_week:
        if current.weekday() == 0:  # Monday
            week_starts.append(current)
        current += timedelta(days=1)

    if not week_starts:
        return {"error": "No valid week starts in date range"}

    # Track portfolio (USD only)
    cash = budget_usd
    positions: dict[str, dict] = {}  # {ticker: {shares, entry_price, entry_week}}
    all_trades: list[dict] = []
    weekly_results: list[dict] = []

    # Process each week
    for week_start in week_starts:
        week_end = week_start + timedelta(days=4)

        # Close positions from previous week
        positions_to_close = list(positions.keys())
        for ticker in positions_to_close:
            pos = positions[ticker]
            prices = get_entry_exit_prices(ticker, pos["entry_week"])

            if prices["exit_price"] is not None:
                raw_exit_price = prices["exit_price"]
                # Apply slippage (sell at slightly lower price)
                slippage_amount = raw_exit_price * slippage_pct
                exit_price = raw_exit_price - slippage_amount
                proceeds = exit_price * pos["shares"] - commission_per_trade
                pnl = proceeds - (pos["entry_price"] * pos["shares"])
                cash += proceeds

                all_trades.append({
                    "week": pos["entry_week"],
                    "ticker": ticker,
                    "side": "SELL",
                    "shares": pos["shares"],
                    "price": exit_price,
                    "raw_price": raw_exit_price,
                    "entry_price": pos["entry_price"],
                    "slippage": slippage_amount * pos["shares"],
                    "commission": commission_per_trade,
                    "pnl": pnl,
                    "pnl_pct": (exit_price - pos["entry_price"]) / pos["entry_price"],
                    "holding_days": 5,
                })

            del positions[ticker]

        # Get new signals for this week
        signals = get_weekly_signals_for_week(week_start, top_n)

        if signals.empty:
            logger.debug("no_signals_for_week", week_start=str(week_start))
            weekly_results.append({
                "week_start": week_start,
                "cash": cash,
                "positions_value": 0,
                "total_equity": cash,
                "num_positions": 0,
                "num_trades": 0,
                "weekly_return": 0.0,
            })
            continue

        # Add last_close price for position sizing (get from most recent price data)
        # We need to get prices for position sizing
        ticker_list = signals["ticker"].tolist()
        if ticker_list:
            price_query = f"""
                SELECT ticker, close as last_close
                FROM fact_price_daily
                WHERE ticker = ANY(:tickers)
                  AND date < :week_start
                ORDER BY ticker, date DESC
            """
            recent_prices = fetch_dataframe(
                price_query, {"tickers": ticker_list, "week_start": week_start}
            )
            
            # Get latest price per ticker
            if not recent_prices.empty:
                latest_prices = recent_prices.groupby("ticker")["last_close"].first().to_dict()
                signals["last_close"] = signals["ticker"].map(latest_prices)
            else:
                signals["last_close"] = None

        # Calculate position sizes
        signals_with_sizes = calculate_position_sizes(
            signals,
            method=position_size_method,
            portfolio_value=cash,
            max_position_size=max_position_size_pct,
        )

        # Open new positions
        week_cash_start = cash
        week_trades = 0

        for _, signal in signals_with_sizes.iterrows():
            ticker = signal["ticker"]
            position_size = signal.get("position_size", 0.04)
            shares = signal.get("shares", 0)

            if shares <= 0:
                continue

            # Get entry price (Monday open)
            prices = get_entry_exit_prices(ticker, week_start)

            if prices["entry_price"] is None:
                continue

            entry_price = prices["entry_price"]
            cost = entry_price * shares

            if cash >= cost:
                # Apply slippage (buy at slightly higher price)
                slippage_amount = entry_price * slippage_pct
                adjusted_entry_price = entry_price + slippage_amount
                adjusted_cost = adjusted_entry_price * shares + commission_per_trade
                
                if cash >= adjusted_cost:
                    cash -= adjusted_cost

                    positions[ticker] = {
                        "shares": shares,
                        "entry_price": adjusted_entry_price,
                        "entry_week": week_start,
                    }

                    all_trades.append({
                        "week": week_start,
                        "ticker": ticker,
                        "side": "BUY",
                        "shares": shares,
                        "price": adjusted_entry_price,
                        "raw_price": entry_price,
                        "slippage": slippage_amount * shares,
                        "commission": commission_per_trade,
                        "cost": adjusted_cost,
                        "position_size": position_size,
                        "score": signal.get("score", 0),
                    })

                    week_trades += 1

        # Calculate end-of-week equity
        positions_value = 0
        for ticker, pos in positions.items():
            # Use Friday close for current week positions
            prices = get_entry_exit_prices(ticker, week_start)
            if prices["exit_price"] is not None:
                positions_value += prices["exit_price"] * pos["shares"]

        total_equity = cash + positions_value
        weekly_return = (total_equity - week_cash_start) / week_cash_start if week_cash_start > 0 else 0

        weekly_results.append({
            "week_start": week_start,
            "cash": cash,
            "positions_value": positions_value,
            "total_equity": total_equity,
            "num_positions": len(positions),
            "num_trades": week_trades,
            "weekly_return": weekly_return,
        })

    # Close any remaining positions
    final_week = week_starts[-1] if week_starts else end_week
    for ticker, pos in list(positions.items()):
        prices = get_entry_exit_prices(ticker, pos["entry_week"])
        if prices["exit_price"] is not None:
            raw_exit_price = prices["exit_price"]
            # Apply slippage (sell at slightly lower price)
            slippage_amount = raw_exit_price * slippage_pct
            exit_price = raw_exit_price - slippage_amount
            proceeds = exit_price * pos["shares"] - commission_per_trade
            pnl = proceeds - (pos["entry_price"] * pos["shares"])
            cash += proceeds

            all_trades.append({
                "week": pos["entry_week"],
                "ticker": ticker,
                "side": "SELL",
                "shares": pos["shares"],
                "price": exit_price,
                "raw_price": raw_exit_price,
                "entry_price": pos["entry_price"],
                "slippage": slippage_amount * pos["shares"],
                "commission": commission_per_trade,
                "pnl": pnl,
                "pnl_pct": (exit_price - pos["entry_price"]) / pos["entry_price"],
                "holding_days": 5,
            })

    # Calculate performance metrics
    trades_df = pd.DataFrame(all_trades)
    weekly_df = pd.DataFrame(weekly_results)

    if trades_df.empty or weekly_df.empty:
        return {"error": "No trades executed"}

    # Filter to completed trades
    sell_trades = trades_df[trades_df["side"] == "SELL"]

    if sell_trades.empty:
        return {"error": "No completed trades"}

    total_trades = len(sell_trades)
    total_pnl = sell_trades["pnl"].sum()
    final_equity = weekly_df["total_equity"].iloc[-1]
    total_return_pct = (final_equity - budget_usd) / budget_usd

    winning_trades = sell_trades[sell_trades["pnl"] > 0]
    losing_trades = sell_trades[sell_trades["pnl"] <= 0]

    win_rate = len(winning_trades) / total_trades if total_trades > 0 else 0
    avg_win = winning_trades["pnl"].mean() if not winning_trades.empty else 0
    avg_loss = losing_trades["pnl"].mean() if not losing_trades.empty else 0
    win_loss_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0

    # Sharpe ratio (weekly returns)
    if len(weekly_df) > 1:
        weekly_returns = weekly_df["weekly_return"]
        sharpe_ratio = (
            weekly_returns.mean() / weekly_returns.std() * np.sqrt(52)
            if weekly_returns.std() > 0
            else 0
        )
    else:
        sharpe_ratio = 0

    # Max drawdown
    weekly_df["cummax"] = weekly_df["total_equity"].cummax()
    weekly_df["drawdown"] = (weekly_df["total_equity"] - weekly_df["cummax"]) / weekly_df["cummax"]
    max_drawdown = weekly_df["drawdown"].min()

    # Additional metrics (Calmar, Sortino, Profit Factor)
    # Calmar ratio = Annual return / Max drawdown
    weeks_in_backtest = len(week_starts)
    annualized_return = total_return_pct * (52 / weeks_in_backtest) if weeks_in_backtest > 0 else 0
    calmar_ratio = abs(annualized_return / max_drawdown) if max_drawdown != 0 else 0

    # Sortino ratio = (Return - Risk-free) / Downside deviation
    if len(weekly_df) > 1:
        weekly_returns = weekly_df["weekly_return"]
        downside_returns = weekly_returns[weekly_returns < 0]
        downside_std = downside_returns.std() if len(downside_returns) > 0 else 0
        sortino_ratio = (
            weekly_returns.mean() / downside_std * np.sqrt(52)
            if downside_std > 0
            else 0
        )
    else:
        sortino_ratio = 0

    # Profit factor = Gross profit / Gross loss
    gross_profit = winning_trades["pnl"].sum() if not winning_trades.empty else 0
    gross_loss = abs(losing_trades["pnl"].sum()) if not losing_trades.empty else 0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")

    # Total slippage and commissions
    total_slippage = trades_df["slippage"].sum() if "slippage" in trades_df.columns else 0
    total_commissions = trades_df["commission"].sum() if "commission" in trades_df.columns else 0

    # Expectancy = (Win Rate * Avg Win) - (Loss Rate * Avg Loss)
    loss_rate = 1 - win_rate
    expectancy = (win_rate * avg_win) + (loss_rate * avg_loss)  # avg_loss is negative

    results = {
        "start_week": str(start_week),
        "end_week": str(end_week),
        "strategy": "weekly",
        "budget_usd": budget_usd,
        "final_equity_usd": final_equity,
        "total_return_pct": float(total_return_pct),
        "total_return_usd": float(final_equity - budget_usd),
        "annualized_return_pct": float(annualized_return),
        "total_trades": total_trades,
        "win_rate": float(win_rate),
        "avg_win": float(avg_win),
        "avg_loss": float(avg_loss),
        "win_loss_ratio": float(win_loss_ratio),
        "expectancy": float(expectancy),
        # Risk metrics
        "sharpe_ratio": float(sharpe_ratio),
        "sortino_ratio": float(sortino_ratio),
        "calmar_ratio": float(calmar_ratio),
        "max_drawdown": float(max_drawdown),
        "profit_factor": float(profit_factor) if profit_factor != float("inf") else 999.99,
        # Cost analysis
        "total_slippage": float(total_slippage),
        "total_commissions": float(total_commissions),
        "slippage_pct_used": slippage_pct,
        # Raw data
        "trades": trades_df.to_dict("records"),
        "weekly_results": weekly_df.to_dict("records"),
    }

    logger.info(
        "weekly_backtest_complete",
        total_trades=total_trades,
        final_return_pct=f"{total_return_pct*100:.2f}%",
        win_rate=f"{win_rate*100:.1f}%",
    )

    return results


def print_weekly_results(results: dict[str, Any]) -> None:
    """Print formatted weekly backtest results."""
    if "error" in results:
        print(f"\n✗ Backtest Error: {results['error']}")
        return

    print("\n" + "=" * 80)
    print("WEEKLY TRADING BACKTEST RESULTS")
    print("=" * 80)
    print(f"\nPeriod: {results['start_week']} to {results['end_week']}")
    print(f"Strategy: WEEKLY SWING TRADING")
    print(f"\nPortfolio (USD):")
    print(f"  Starting:       ${results['budget_usd']:,.2f}")
    print(f"  Final:          ${results['final_equity_usd']:,.2f}")
    print(f"  Return:         ${results['total_return_usd']:,.2f} ({results['total_return_pct']*100:+.2f}%)")
    print(f"  Annualized:     {results['annualized_return_pct']*100:+.2f}%")
    print(f"\nRisk Metrics:")
    print(f"  Sharpe Ratio:   {results['sharpe_ratio']:.2f}")
    print(f"  Sortino Ratio:  {results['sortino_ratio']:.2f}")
    print(f"  Calmar Ratio:   {results['calmar_ratio']:.2f}")
    print(f"  Max Drawdown:   {results['max_drawdown']*100:.2f}%")
    print(f"  Profit Factor:  {results['profit_factor']:.2f}")
    print(f"\nTrade Statistics:")
    print(f"  Total Trades:   {results['total_trades']}")
    print(f"  Win Rate:       {results['win_rate']*100:.1f}%")
    print(f"  Avg Win:        ${results['avg_win']:.2f}")
    print(f"  Avg Loss:       ${results['avg_loss']:.2f}")
    print(f"  Win/Loss Ratio: {results['win_loss_ratio']:.2f}")
    print(f"  Expectancy:     ${results['expectancy']:.2f}")
    print(f"\nCost Analysis:")
    print(f"  Total Slippage: ${results['total_slippage']:.2f}")
    print(f"  Total Commissions: ${results['total_commissions']:.2f}")
    print(f"  Slippage Rate:  {results['slippage_pct_used']*100:.2f}%")

    # Show weekly breakdown
    weekly_df = pd.DataFrame(results["weekly_results"])
    if not weekly_df.empty:
        print("\n" + "=" * 80)
        print("WEEKLY BREAKDOWN")
        print("=" * 80)
        print(f"{'Week':<12} {'Equity ($)':<15} {'Return %':<12} {'Positions':<12} {'Trades':<8}")
        print("-" * 80)
        for _, row in weekly_df.iterrows():
            week_str = str(row['week_start'])
            print(
                f"{week_str:<12} "
                f"${row['total_equity']:>10,.2f}  "
                f"{row['weekly_return']*100:>8.2f}%  "
                f"{int(row['num_positions']):>8}  "
                f"{int(row.get('num_trades', 0)):>6}"
            )

    print("=" * 80)


def main() -> None:
    """CLI entry point for weekly trading backtest."""
    parser = argparse.ArgumentParser(description="Backtest weekly trading strategy")
    parser.add_argument(
        "--start_week",
        type=str,
        required=True,
        help="Start week (YYYY-MM-DD, must be Monday)",
    )
    parser.add_argument(
        "--end_week",
        type=str,
        required=True,
        help="End week (YYYY-MM-DD, must be Monday)",
    )
    parser.add_argument(
        "--top_n",
        type=int,
        default=25,
        help="Number of top signals per week (default: 25)",
    )
    parser.add_argument(
        "--budget",
        type=float,
        default=1000.0,
        help="Starting budget in USD (default: 1000)",
    )
    parser.add_argument(
        "--slippage",
        type=float,
        default=0.001,
        help="Slippage percentage per trade (default: 0.001 = 0.1%%)",
    )
    parser.add_argument(
        "--position_size",
        type=str,
        choices=["equal", "volatility", "kelly"],
        default="volatility",
        help="Position sizing method (default: volatility)",
    )

    args = parser.parse_args()

    try:
        start_week = date.fromisoformat(args.start_week)
        end_week = date.fromisoformat(args.end_week)
    except ValueError as e:
        print(f"Error: Invalid date format. Use YYYY-MM-DD. {e}")
        return

    if start_week.weekday() != 0:
        print(f"Error: {args.start_week} is not a Monday")
        return
    if end_week.weekday() != 0:
        print(f"Error: {args.end_week} is not a Monday")
        return

    results = backtest_weekly_strategy(
        start_week=start_week,
        end_week=end_week,
        top_n=args.top_n,
        budget_usd=args.budget,
        position_size_method=args.position_size,
        slippage_pct=args.slippage,
    )

    print_weekly_results(results)


if __name__ == "__main__":
    main()
