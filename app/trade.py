"""
Unified trading module for Trading Signals system.

Provides interface to choose between:
- Weekly trading (swing trades, hold for a week)
- Day trading (intraday trades, same-day exit)

Works with both strategies and manages execution.
"""

import argparse
from datetime import date, datetime
from typing import Any

import pandas as pd
import structlog
from zoneinfo import ZoneInfo

from app.config import LONDON_TZ, get_next_week_start, settings
from app.day_trading import (
    generate_intraday_signals,
    is_market_open,
    momentum_breakout_signal,
    mean_reversion_signal,
    news_scalping_signal,
)
from app.risk_management import (
    apply_risk_filters,
    calculate_position_sizes,
    check_portfolio_limits,
)
from app.score_week import score_week

logger = structlog.get_logger()


def weekly_trading_strategy(
    week_start: date | None = None,
    top_n: int = 25,
    position_size_method: str = "score_weighted",
    portfolio_value: float = 100000.0,
    apply_risk_filters_flag: bool = True,
    min_score_threshold: float = 0.6,
    max_position_size: float | None = None,
) -> pd.DataFrame:
    """
    Execute weekly trading strategy.

    Generates signals for the upcoming week, calculates position sizes,
    and applies risk management.

    Args:
        week_start: Monday of week to trade (default: next week)
        top_n: Number of top signals to include
        position_size_method: Sizing method ('equal', 'volatility', 'kelly')
        portfolio_value: Total portfolio value
        apply_risk_filters_flag: Whether to apply correlation/limit filters

    Returns:
        DataFrame with signals, position sizes, and risk info
    """
    logger.info(
        "weekly_strategy_start",
        week_start=str(week_start) if week_start else "next week",
        top_n=top_n,
        method=position_size_method,
    )

    # Get weekly signals
    signals = score_week(week_start=week_start, top_n=top_n, save=True)

    if signals.empty:
        logger.warning("no_weekly_signals")
        return pd.DataFrame()

    # Calculate position sizes (weighted by signal score)
    # If max_position_size is provided, use it; otherwise let calculate_position_sizes auto-adjust
    signals_with_sizes = calculate_position_sizes(
        signals,
        method=position_size_method,
        portfolio_value=portfolio_value,
        min_score_threshold=min_score_threshold,
        max_position_size=max_position_size,  # Pass through if provided
    )

    # Apply risk filters if requested
    if apply_risk_filters_flag:
        signals_with_sizes = apply_risk_filters(signals_with_sizes)

    # Add strategy metadata
    signals_with_sizes["strategy"] = "weekly"
    signals_with_sizes["holding_period"] = "1 week"
    signals_with_sizes["entry_time"] = "Monday open"
    signals_with_sizes["exit_time"] = "Friday close"

    logger.info(
        "weekly_strategy_complete",
        signals=len(signals_with_sizes),
        total_value=signals_with_sizes["position_value"].sum() if "position_value" in signals_with_sizes.columns else 0,
    )

    return signals_with_sizes


def day_trading_strategy(
    tickers: list[str] | None = None,
    strategy_type: str = "momentum",
    portfolio_value: float = 100000.0,
    max_positions: int = 5,
    **kwargs: Any,
) -> pd.DataFrame:
    """
    Execute day trading strategy.

    Generates intraday signals for specified tickers using chosen strategy.

    Args:
        tickers: List of tickers to trade (if None, uses top weekly signals)
        strategy_type: Strategy ('momentum', 'mean_reversion', 'news')
        portfolio_value: Total portfolio value
        max_positions: Maximum number of concurrent positions
        **kwargs: Additional strategy parameters

    Returns:
        DataFrame with intraday signals
    """
    logger.info(
        "day_trading_strategy_start",
        strategy=strategy_type,
        tickers=tickers or "auto",
        max_positions=max_positions,
    )

    # Check if market is open
    if not is_market_open():
        logger.warning("market_closed")
        return pd.DataFrame(columns=["ticker", "signal", "strategy", "reason"])

    # If no tickers specified, get top weekly signals
    if tickers is None:
        weekly_signals = score_week(top_n=10, save=False)
        if not weekly_signals.empty:
            tickers = weekly_signals["ticker"].head(max_positions).tolist()
        else:
            logger.warning("no_tickers_for_day_trading")
            return pd.DataFrame()

    # Generate signals for each ticker
    # Note: In production, you would fetch real-time minute bars from Alpaca
    signals_list = []

    for ticker in tickers[:max_positions]:
        try:
            # Placeholder: In production, fetch minute bars from Alpaca API
            # minute_bars = fetch_alpaca_minute_bars(ticker, minutes=60)
            # signal = generate_intraday_signals(ticker, minute_bars, strategy_type, **kwargs)

            # For now, return placeholder structure
            signal = {
                "ticker": ticker,
                "signal": "HOLD",  # Would be "BUY", "SELL", or "HOLD"
                "strength": 0.0,
                "reason": f"Day trading signal for {ticker} (requires Alpaca API integration)",
                "strategy": strategy_type,
                "holding_period": "Same day",
                "entry_time": "Market hours",
                "exit_time": "Before market close",
            }

            signals_list.append(signal)

        except Exception as e:
            logger.error("day_trading_signal_failed", ticker=ticker, error=str(e))
            continue

    if not signals_list:
        return pd.DataFrame()

    signals_df = pd.DataFrame(signals_list)

    # Filter to only BUY signals
    buy_signals = signals_df[signals_df["signal"] == "BUY"].copy()

    if not buy_signals.empty:
        # Calculate position sizes (smaller for day trading)
        buy_signals = calculate_position_sizes(
            buy_signals,
            method="volatility",
            portfolio_value=portfolio_value,
            max_position_size=0.02,  # 2% max for day trading
        )

    logger.info(
        "day_trading_strategy_complete",
        total_signals=len(signals_df),
        buy_signals=len(buy_signals),
    )

    return buy_signals


def trade(
    mode: str = "weekly",
    week_start: date | None = None,
    top_n: int = 25,
    tickers: list[str] | None = None,
    strategy: str = "momentum",
    position_size_method: str = "score_weighted",
    portfolio_value: float = 100000.0,
    min_score_threshold: float = 0.6,
    **kwargs: Any,
) -> pd.DataFrame:
    """
    Unified trading interface.

    Args:
        mode: Trading mode ('weekly' or 'day')
        week_start: Week start date (for weekly mode)
        top_n: Number of signals (for weekly mode)
        tickers: List of tickers (for day mode)
        strategy: Day trading strategy ('momentum', 'mean_reversion', 'news')
        position_size_method: Position sizing method
        portfolio_value: Total portfolio value
        **kwargs: Additional parameters

    Returns:
        DataFrame with trading signals
    """
    if mode == "weekly":
        return weekly_trading_strategy(
            week_start=week_start,
            top_n=top_n,
            position_size_method=position_size_method,
            portfolio_value=portfolio_value,
            min_score_threshold=min_score_threshold,
        )
    elif mode == "day":
        return day_trading_strategy(
            tickers=tickers,
            strategy_type=strategy,
            portfolio_value=portfolio_value,
            **kwargs,
        )
    else:
        raise ValueError(f"Unknown trading mode: {mode}. Use 'weekly' or 'day'")


def print_trading_signals(signals: pd.DataFrame, mode: str) -> None:
    """Print formatted trading signals."""
    if signals.empty:
        print(f"\nNo {mode} trading signals generated.")
        return

    print("\n" + "=" * 80)
    print(f"{mode.upper()} TRADING SIGNALS")
    print("=" * 80)

    # Select columns to display
    display_cols = ["ticker", "signal", "score", "position_size", "shares", "position_value"]
    available_cols = [c for c in display_cols if c in signals.columns]

    if "signal" in signals.columns:
        # Show BUY signals first
        buy_signals = signals[signals["signal"] == "BUY"]
        if not buy_signals.empty:
            print(f"\nBUY Signals ({len(buy_signals)}):")
            print(buy_signals[available_cols].to_string(index=False))

        # Show other signals
        other_signals = signals[signals["signal"] != "BUY"]
        if not other_signals.empty:
            print(f"\nOther Signals ({len(other_signals)}):")
            print(other_signals[available_cols].to_string(index=False))
    else:
        # Weekly signals format
        print(signals[available_cols].to_string(index=False))

    # Summary
    if "position_value" in signals.columns:
        total_value = signals["position_value"].sum()
        print(f"\nTotal Position Value: ${total_value:,.2f}")
        print(f"Portfolio Allocation: {total_value/100000*100:.1f}%")

    print("=" * 80)


def main() -> None:
    """CLI entry point for unified trading."""
    parser = argparse.ArgumentParser(
        description="Generate trading signals (weekly or day trading)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Weekly trading (default)
  python -m app.trade --mode weekly --top_n 25

  # Day trading with momentum strategy
  python -m app.trade --mode day --strategy momentum --tickers AAPL MSFT

  # Day trading with mean reversion
  python -m app.trade --mode day --strategy mean_reversion
        """,
    )

    parser.add_argument(
        "--mode",
        type=str,
        choices=["weekly", "day"],
        default="weekly",
        help="Trading mode: weekly (swing) or day (intraday)",
    )

    # Weekly trading arguments
    parser.add_argument(
        "--week_start",
        type=str,
        help="Week start date for weekly mode (YYYY-MM-DD, must be Monday)",
    )
    parser.add_argument(
        "--top_n",
        type=int,
        default=25,
        help="Number of top signals for weekly mode (default: 25)",
    )

    # Day trading arguments
    parser.add_argument(
        "--tickers",
        type=str,
        nargs="+",
        help="Tickers for day trading (if not provided, uses top weekly signals)",
    )
    parser.add_argument(
        "--strategy",
        type=str,
        choices=["momentum", "mean_reversion", "news"],
        default="momentum",
        help="Day trading strategy (default: momentum)",
    )
    parser.add_argument(
        "--max_positions",
        type=int,
        default=5,
        help="Maximum concurrent positions for day trading (default: 5)",
    )

    # Common arguments
    parser.add_argument(
        "--position_size",
        type=str,
        choices=["score_weighted", "equal", "volatility", "kelly"],
        default="score_weighted",
        help="Position sizing method (default: score_weighted - weights by signal score)",
    )
    parser.add_argument(
        "--min_score",
        type=float,
        default=0.6,
        help="Minimum score threshold to invest (0.0-1.0, default: 0.6)",
    )
    parser.add_argument(
        "--portfolio_value",
        type=float,
        default=settings.default_portfolio_value,
        help=f"Total portfolio value in USD (default: {settings.default_portfolio_value})",
    )

    args = parser.parse_args()

    # Parse week_start if provided
    week_start = None
    if args.week_start:
        try:
            week_start = date.fromisoformat(args.week_start)
            if week_start.weekday() != 0:
                print(f"Error: {args.week_start} is not a Monday")
                return
        except ValueError:
            print(f"Error: Invalid date format: {args.week_start}")
            return

    # Generate signals
    try:
        signals = trade(
            mode=args.mode,
            week_start=week_start,
            top_n=args.top_n,
            tickers=args.tickers,
            strategy=args.strategy,
            position_size_method=args.position_size,
            portfolio_value=args.portfolio_value,
            max_positions=args.max_positions,
            min_score_threshold=args.min_score,
        )

        # Print results
        print_trading_signals(signals, args.mode)

    except Exception as e:
        logger.exception("trading_failed", error=str(e))
        print(f"\n✗ Trading failed: {e}")
        exit(1)


if __name__ == "__main__":
    main()
