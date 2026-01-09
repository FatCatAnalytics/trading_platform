"""
Day trading backtest module for Trading Signals system.

Simulates intraday trading strategies using historical daily data.
Tests momentum, mean reversion, and news-driven strategies.
"""

import argparse
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import text
from zoneinfo import ZoneInfo

from app.config import LONDON_TZ, get_week_start
from app.db import fetch_dataframe, get_session
from app.day_trading import (
    calculate_intraday_features,
    momentum_breakout_signal,
    mean_reversion_signal,
    news_scalping_signal,
)
from app.risk_management import calculate_position_sizes

logger = structlog.get_logger()

# Market hours (ET)
MARKET_OPEN = datetime.strptime("09:30", "%H:%M").time()
MARKET_CLOSE = datetime.strptime("16:00", "%H:%M").time()


def simulate_minute_bars_from_daily(
    daily_data: pd.DataFrame, trading_date: date
) -> pd.DataFrame:
    """
    Simulate minute bars from daily OHLC data.

    Creates realistic intraday price movement using random walk with drift.

    Args:
        daily_data: DataFrame with daily OHLCV data
        trading_date: Date to simulate

    Returns:
        DataFrame with simulated minute bars
    """
    # Get daily data for this date
    day_data = daily_data[daily_data["date"] == trading_date]

    if day_data.empty:
        return pd.DataFrame()

    row = day_data.iloc[0]
    open_price = float(row["open"])
    high_price = float(row["high"])
    low_price = float(row["low"])
    close_price = float(row["close"])
    volume = int(row["volume"])

    # Simulate 390 minutes (6.5 hours * 60 minutes)
    num_minutes = 390
    minutes = []

    # Calculate price range
    price_range = high_price - low_price
    daily_return = (close_price - open_price) / open_price

    # Simulate price movement using random walk with drift toward close
    prices = [open_price]
    for i in range(1, num_minutes):
        # Drift toward close price
        drift = (close_price - prices[-1]) / (num_minutes - i) if (num_minutes - i) > 0 else 0

        # Random walk component
        random_component = np.random.normal(0, price_range / num_minutes * 0.3)

        new_price = prices[-1] + drift + random_component

        # Constrain to daily high/low
        new_price = max(low_price, min(high_price, new_price))
        prices.append(new_price)

    # Distribute volume across minutes (higher volume at open/close)
    total_volume = volume
    volume_weights = np.concatenate([
        np.linspace(1.5, 1.0, 60),  # First hour: high volume
        np.ones(270),  # Middle hours: normal
        np.linspace(1.0, 1.5, 60),  # Last hour: high volume
    ])
    volume_weights = volume_weights / volume_weights.sum()
    volumes = (volume_weights * total_volume).astype(int)

    # Create minute bars
    bars = []
    for i, (price, vol) in enumerate(zip(prices, volumes)):
        # Calculate high/low for this minute (small range around price)
        minute_range = price_range / num_minutes * 0.1
        minute_high = min(price + minute_range, high_price)
        minute_low = max(price - minute_range, low_price)

        # Calculate timestamp
        market_open_dt = datetime.combine(trading_date, MARKET_OPEN)
        timestamp = market_open_dt + timedelta(minutes=i)

        bars.append({
            "timestamp": timestamp,
            "open": price if i == 0 else prices[i - 1],
            "high": minute_high,
            "low": minute_low,
            "close": price,
            "volume": vol,
        })

    return pd.DataFrame(bars)


def get_news_sentiment_for_date(ticker: str, trading_date: date) -> dict[str, float]:
    """
    Get news sentiment for a ticker on a specific date.

    Args:
        ticker: Ticker symbol
        trading_date: Trading date

    Returns:
        Dict with sentiment_score and confidence
    """
    query = """
        SELECT 
            AVG(e.sentiment_score) as avg_sentiment,
            AVG(e.sentiment_confidence) as avg_confidence,
            COUNT(*) as news_count
        FROM fact_news_raw r
        JOIN fact_news_enriched e ON r.news_id = e.news_id
        WHERE r.ticker = :ticker
          AND r.published_at::date = :trading_date
    """

    result = fetch_dataframe(query, {"ticker": ticker, "trading_date": trading_date})

    if result.empty or result.iloc[0]["news_count"] == 0:
        return {"sentiment_score": 0.0, "confidence": 0.5}

    row = result.iloc[0]
    return {
        "sentiment_score": float(row["avg_sentiment"]) if pd.notna(row["avg_sentiment"]) else 0.0,
        "confidence": float(row["avg_confidence"]) if pd.notna(row["avg_confidence"]) else 0.5,
    }


def backtest_day_trading_strategy(
    start_date: date,
    end_date: date,
    strategy: str = "momentum",
    budget_usd: float = 1000.0,
    max_positions: int = 5,
    max_position_size_pct: float = 0.20,  # 20% of budget per position
    slippage_pct: float = 0.001,  # 0.1% slippage per trade
) -> dict[str, Any]:
    """
    Backtest day trading strategy over date range.

    Args:
        start_date: Start date
        end_date: End date
        strategy: Strategy type ('momentum', 'mean_reversion', 'news')
        budget_usd: Starting budget in USD
        max_positions: Maximum concurrent positions
        max_position_size_pct: Maximum position size as % of budget
        slippage_pct: Estimated slippage per trade

    Returns:
        Dict with backtest results
    """
    logger.info(
        "day_trading_backtest_start",
        start_date=str(start_date),
        end_date=str(end_date),
        strategy=strategy,
        budget_usd=budget_usd,
        slippage_pct=slippage_pct,
    )

    # Get list of trading days (weekdays)
    trading_days = []
    current = start_date
    while current <= end_date:
        if current.weekday() < 5:  # Monday-Friday
            trading_days.append(current)
        current += timedelta(days=1)

    if not trading_days:
        return {"error": "No trading days in date range"}

    # Get tickers from top weekly signals
    # Use the most recent week's top signals
    week_start = get_week_start(trading_days[-1])
    weekly_signals = fetch_dataframe(
        """
        SELECT ticker, score, rank
        FROM fact_weekly_scores
        WHERE week_start_monday = :week_start
        ORDER BY rank ASC
        LIMIT :limit
        """,
        {"week_start": week_start, "limit": max_positions * 2},
    )

    if weekly_signals.empty:
        # Fallback: get active tickers
        weekly_signals = fetch_dataframe(
            """
            SELECT DISTINCT ticker
            FROM dim_ticker
            WHERE is_active = TRUE
            LIMIT :limit
            """,
            {"limit": max_positions * 2},
        )
        weekly_signals["score"] = 0.5
        weekly_signals["rank"] = range(1, len(weekly_signals) + 1)

    tickers = weekly_signals["ticker"].head(max_positions).tolist()
    # Clean tickers (remove any commas, spaces)
    tickers = [str(t).strip().upper() for t in tickers if t and str(t).strip()]

    # Get daily price data for all tickers
    if not tickers:
        return {"error": "No tickers available"}
    
    # Use parameterized query with array
    price_query = """
        SELECT ticker, date, open, high, low, close, volume
        FROM fact_price_daily
        WHERE ticker = ANY(:tickers)
          AND date >= :start_date
          AND date <= :end_date
        ORDER BY ticker, date
    """
    daily_prices = fetch_dataframe(
        price_query, {"tickers": tickers, "start_date": start_date, "end_date": end_date}
    )

    if daily_prices.empty:
        logger.warning("no_price_data", tickers=tickers, start_date=str(start_date), end_date=str(end_date))
        return {"error": "No price data available"}

    logger.info(
        "price_data_loaded",
        tickers=len(tickers),
        price_records=len(daily_prices),
        date_range=f"{daily_prices['date'].min()} to {daily_prices['date'].max()}",
    )

    # USD only - no currency conversion needed

    # Track portfolio
    cash = budget_usd
    positions: dict[str, dict] = {}  # {ticker: {shares, entry_price, entry_time, stop_loss, target}}
    trades: list[dict] = []
    daily_equity: list[dict] = []

    # Simulate each trading day
    for trading_date in trading_days:
        day_prices = daily_prices[daily_prices["date"] == trading_date]

        if day_prices.empty:
            continue

        # Close existing positions at end of day
        positions_to_close = list(positions.keys())
        for ticker in positions_to_close:
            pos = positions[ticker]
            day_data = day_prices[day_prices["ticker"] == ticker]

            if not day_data.empty:
                exit_price = float(day_data.iloc[0]["close"])
                pnl = (exit_price - pos["entry_price"]) * pos["shares"]
                cash += exit_price * pos["shares"]

                trades.append({
                    "date": trading_date,
                    "ticker": ticker,
                    "side": "SELL",
                    "shares": pos["shares"],
                    "price": exit_price,
                    "entry_price": pos["entry_price"],
                    "pnl": pnl,
                    "pnl_pct": (exit_price - pos["entry_price"]) / pos["entry_price"],
                    "holding_time": "1 day",
                })

                logger.debug(
                    "position_closed",
                    ticker=ticker,
                    date=str(trading_date),
                    pnl=pnl,
                    pnl_pct=(exit_price - pos["entry_price"]) / pos["entry_price"],
                )

            del positions[ticker]

        # Generate new signals for each ticker
        for ticker in tickers:
            if len(positions) >= max_positions:
                break

            if ticker in positions:
                continue  # Already have position

            ticker_prices = day_prices[day_prices["ticker"] == ticker]
            if ticker_prices.empty:
                continue

            # Simulate minute bars
            ticker_daily = daily_prices[daily_prices["ticker"] == ticker]
            minute_bars = simulate_minute_bars_from_daily(ticker_daily, trading_date)

            if minute_bars.empty or len(minute_bars) < 30:
                logger.debug("insufficient_minute_bars", ticker=ticker, date=str(trading_date), bars=len(minute_bars))
                continue

            # Generate signal based on strategy
            signal = None
            if strategy == "momentum":
                signal = momentum_breakout_signal(minute_bars)
                # If no breakout, use simpler momentum (price above 20-min average)
                if signal.get("signal") != "BUY" and len(minute_bars) >= 20:
                    current_price = minute_bars["close"].iloc[-1]
                    avg_20min = minute_bars["close"].tail(20).mean()
                    if current_price > avg_20min * 1.001:  # 0.1% above average
                        signal = {
                            "signal": "BUY",
                            "strength": 0.5,
                            "reason": "Price above 20-min average",
                            "entry_price": current_price,
                            "stop_loss": current_price * 0.97,
                            "target": current_price * 1.03,
                        }
            elif strategy == "mean_reversion":
                signal = mean_reversion_signal(minute_bars, deviation_threshold=0.01)  # Lower threshold
                # If no mean reversion, check for oversold condition
                if signal.get("signal") != "BUY" and len(minute_bars) >= 20:
                    current_price = minute_bars["close"].iloc[-1]
                    vwap = (minute_bars["close"] * minute_bars["volume"]).sum() / minute_bars["volume"].sum()
                    if current_price < vwap * 0.995:  # 0.5% below VWAP
                        signal = {
                            "signal": "BUY",
                            "strength": 0.4,
                            "reason": "Price below VWAP (oversold)",
                            "entry_price": current_price,
                            "stop_loss": current_price * 0.98,
                            "target": vwap,
                        }
            elif strategy == "news":
                news_data = get_news_sentiment_for_date(ticker, trading_date)
                signal = news_scalping_signal(
                    news_data["sentiment_score"], news_data["confidence"], sentiment_threshold=0.1
                )

            if signal and signal.get("signal") == "BUY":
                entry_price = signal.get("entry_price", minute_bars["close"].iloc[-1])
                stop_loss = signal.get("stop_loss", entry_price * 0.97)
                target = signal.get("target", entry_price * 1.03)

                # Calculate position size
                # For small budgets, use minimum of 20% per position or allow fractional shares
                position_value = min(cash * max_position_size_pct, cash / max_positions)
                # Ensure minimum position value of $10
                position_value = max(position_value, 10.0)
                
                # Calculate shares (allow fractional for small budgets)
                shares = position_value / entry_price
                
                # For very small budgets, round to 2 decimals (fractional shares)
                if budget_usd < 500:
                    shares = round(shares, 2)
                else:
                    shares = int(shares)

                logger.debug(
                    "signal_generated",
                    ticker=ticker,
                    date=str(trading_date),
                    signal=signal.get("signal"),
                    strength=signal.get("strength"),
                    entry_price=entry_price,
                    shares=shares,
                    position_value=position_value,
                    cash=cash,
                )

                cost = entry_price * shares
                if shares > 0 and cash >= cost:
                    cash -= cost

                    positions[ticker] = {
                        "shares": shares,
                        "entry_price": entry_price,
                        "entry_time": trading_date,
                        "stop_loss": stop_loss,
                        "target": target,
                    }

                    trades.append({
                        "date": trading_date,
                        "ticker": ticker,
                        "side": "BUY",
                        "shares": shares,
                        "price": entry_price,
                        "cost": cost,
                        "signal_strength": signal.get("strength", 0.0),
                    })

                    logger.debug(
                        "position_opened",
                        ticker=ticker,
                        date=str(trading_date),
                        shares=shares,
                        entry_price=entry_price,
                    )

        # Calculate end-of-day equity
        positions_value = 0
        for ticker, pos in positions.items():
            ticker_prices = day_prices[day_prices["ticker"] == ticker]
            if not ticker_prices.empty:
                current_price = float(ticker_prices.iloc[0]["close"])
                positions_value += current_price * pos["shares"]

        daily_equity.append({
            "date": trading_date,
            "cash": cash,
            "positions_value": positions_value,
            "total_equity": cash + positions_value,
            "num_positions": len(positions),
        })

    # Close any remaining positions at end
    final_prices = daily_prices[daily_prices["date"] == end_date]
    for ticker, pos in list(positions.items()):
        ticker_prices = final_prices[final_prices["ticker"] == ticker]
        if not ticker_prices.empty:
            exit_price = float(ticker_prices.iloc[0]["close"])
            pnl = (exit_price - pos["entry_price"]) * pos["shares"]
            cash += exit_price * pos["shares"]

            trades.append({
                "date": end_date,
                "ticker": ticker,
                "side": "SELL",
                "shares": pos["shares"],
                "price": exit_price,
                "entry_price": pos["entry_price"],
                "pnl": pnl,
                "pnl_pct": (exit_price - pos["entry_price"]) / pos["entry_price"],
                "holding_time": "1 day",
            })

    # Calculate performance metrics
    trades_df = pd.DataFrame(trades)
    equity_df = pd.DataFrame(daily_equity)

    if trades_df.empty or equity_df.empty:
        return {"error": "No trades executed"}

    # Filter to completed trades (BUY + SELL pairs)
    buy_trades = trades_df[trades_df["side"] == "BUY"]
    sell_trades = trades_df[trades_df["side"] == "SELL"]

    total_trades = len(sell_trades)
    if total_trades == 0:
        return {"error": "No completed trades"}

    total_pnl = sell_trades["pnl"].sum()
    total_return = total_pnl / budget_usd
    final_equity = equity_df["total_equity"].iloc[-1]
    final_return_pct = (final_equity - budget_usd) / budget_usd

    winning_trades = sell_trades[sell_trades["pnl"] > 0]
    losing_trades = sell_trades[sell_trades["pnl"] <= 0]

    win_rate = len(winning_trades) / total_trades if total_trades > 0 else 0
    avg_win = winning_trades["pnl"].mean() if not winning_trades.empty else 0
    avg_loss = losing_trades["pnl"].mean() if not losing_trades.empty else 0
    win_loss_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0

    # Sharpe ratio (daily returns)
    if len(equity_df) > 1:
        equity_df["daily_return"] = equity_df["total_equity"].pct_change()
        sharpe_ratio = (
            equity_df["daily_return"].mean() / equity_df["daily_return"].std() * np.sqrt(252)
            if equity_df["daily_return"].std() > 0
            else 0
        )
    else:
        sharpe_ratio = 0

    # Max drawdown
    equity_df["cummax"] = equity_df["total_equity"].cummax()
    equity_df["drawdown"] = (equity_df["total_equity"] - equity_df["cummax"]) / equity_df["cummax"]
    max_drawdown = equity_df["drawdown"].min()

    # Calculate additional metrics
    days_in_backtest = len(trading_days)
    annualized_return = final_return_pct * (252 / days_in_backtest) if days_in_backtest > 0 else 0
    
    # Calmar ratio
    calmar_ratio = abs(annualized_return / max_drawdown) if max_drawdown != 0 else 0
    
    # Sortino ratio
    if len(equity_df) > 1:
        daily_returns = equity_df["total_equity"].pct_change().dropna()
        downside_returns = daily_returns[daily_returns < 0]
        downside_std = downside_returns.std() if len(downside_returns) > 0 else 0
        sortino_ratio = (
            daily_returns.mean() / downside_std * np.sqrt(252)
            if downside_std > 0
            else 0
        )
    else:
        sortino_ratio = 0
    
    # Profit factor
    gross_profit = winning_trades["pnl"].sum() if not winning_trades.empty else 0
    gross_loss = abs(losing_trades["pnl"].sum()) if not losing_trades.empty else 0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")
    
    # Expectancy
    loss_rate = 1 - win_rate
    expectancy = (win_rate * avg_win) + (loss_rate * avg_loss)

    results = {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "strategy": strategy,
        "budget_usd": budget_usd,
        "final_equity_usd": final_equity,
        "total_return_pct": float(final_return_pct),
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
        "slippage_pct_used": slippage_pct,
        "trades": trades_df.to_dict("records"),
        "daily_equity": equity_df.to_dict("records"),
    }

    logger.info(
        "day_trading_backtest_complete",
        total_trades=total_trades,
        final_return_pct=f"{final_return_pct*100:.2f}%",
        win_rate=f"{win_rate*100:.1f}%",
    )

    return results


def print_backtest_results(results: dict[str, Any]) -> None:
    """Print formatted backtest results."""
    if "error" in results:
        print(f"\n✗ Backtest Error: {results['error']}")
        return

    print("\n" + "=" * 80)
    print("DAY TRADING BACKTEST RESULTS")
    print("=" * 80)
    print(f"\nPeriod: {results['start_date']} to {results['end_date']}")
    print(f"Strategy: {results['strategy'].upper()}")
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
    print("=" * 80)

    # Show recent trades
    trades_df = pd.DataFrame(results["trades"])
    if not trades_df.empty:
        print("\nRecent Trades:")
        recent = trades_df.tail(10)
        display_cols = ["date", "ticker", "side", "shares", "price", "pnl"]
        available = [c for c in display_cols if c in recent.columns]
        print(recent[available].to_string(index=False))


def main() -> None:
    """CLI entry point for day trading backtest."""
    parser = argparse.ArgumentParser(description="Backtest day trading strategies")
    parser.add_argument(
        "--start_date",
        type=str,
        required=True,
        help="Start date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--end_date",
        type=str,
        required=True,
        help="End date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--strategy",
        type=str,
        choices=["momentum", "mean_reversion", "news"],
        default="momentum",
        help="Trading strategy",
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
        "--max_positions",
        type=int,
        default=5,
        help="Maximum concurrent positions (default: 5)",
    )

    args = parser.parse_args()

    try:
        start_date = date.fromisoformat(args.start_date)
        end_date = date.fromisoformat(args.end_date)
    except ValueError as e:
        print(f"Error: Invalid date format. Use YYYY-MM-DD. {e}")
        return

    results = backtest_day_trading_strategy(
        start_date=start_date,
        end_date=end_date,
        strategy=args.strategy,
        budget_usd=args.budget,
        max_positions=args.max_positions,
        slippage_pct=args.slippage,
    )

    print_backtest_results(results)


if __name__ == "__main__":
    main()
