"""
Day trading module for Trading Signals system.

Provides intraday trading strategies using real-time Alpaca data.
Works with Alpaca paper trading (real-time data available).

Strategies:
- Momentum breakout
- Mean reversion
- News-driven scalping
"""

import argparse
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd
import structlog
from zoneinfo import ZoneInfo

from app.config import LONDON_TZ

logger = structlog.get_logger()

# Market hours (ET)
MARKET_OPEN = datetime.strptime("09:30", "%H:%M").time()
MARKET_CLOSE = datetime.strptime("16:00", "%H:%M").time()


def is_market_open(now: datetime | None = None) -> bool:
    """
    Check if US market is currently open.

    Args:
        now: Current datetime (default: now in ET)

    Returns:
        True if market is open
    """
    if now is None:
        # Convert to ET
        et_tz = ZoneInfo("America/New_York")
        now = datetime.now(et_tz)

    # Check if weekday
    if now.weekday() >= 5:  # Saturday or Sunday
        return False

    current_time = now.time()
    return MARKET_OPEN <= current_time <= MARKET_CLOSE


def calculate_intraday_features(
    minute_bars: pd.DataFrame,
) -> dict[str, float | None]:
    """
    Calculate intraday features from minute bars.

    Features:
    - Opening gap (pre-market vs open)
    - First 15-min volume vs average
    - Intraday momentum (last 5 min vs first 5 min)
    - VWAP deviation
    - Time-of-day effects

    Args:
        minute_bars: DataFrame with columns: timestamp, open, high, low, close, volume

    Returns:
        Dict of feature values
    """
    if minute_bars.empty or len(minute_bars) < 30:
        return {
            "opening_gap": None,
            "volume_spike_15m": None,
            "intraday_momentum": None,
            "vwap_deviation": None,
            "time_of_day": None,
        }

    features = {}

    # Opening gap (first bar open vs previous close)
    if len(minute_bars) > 1:
        first_open = minute_bars["open"].iloc[0]
        # Would need previous day close from daily data
        features["opening_gap"] = None  # Placeholder

    # First 15 minutes volume vs average
    first_15m = minute_bars.head(15)
    if len(first_15m) >= 15:
        first_15m_volume = first_15m["volume"].sum()
        avg_volume_per_15m = minute_bars["volume"].sum() / (len(minute_bars) / 15)
        if avg_volume_per_15m > 0:
            features["volume_spike_15m"] = float(first_15m_volume / avg_volume_per_15m)

    # Intraday momentum (last 5 min vs first 5 min)
    if len(minute_bars) >= 10:
        first_5m_close = minute_bars["close"].iloc[4]
        last_5m_close = minute_bars["close"].iloc[-1]
        if first_5m_close > 0:
            features["intraday_momentum"] = float((last_5m_close - first_5m_close) / first_5m_close)

    # VWAP deviation
    if "volume" in minute_bars.columns and "close" in minute_bars.columns:
        vwap = (minute_bars["close"] * minute_bars["volume"]).sum() / minute_bars["volume"].sum()
        current_price = minute_bars["close"].iloc[-1]
        if vwap > 0:
            features["vwap_deviation"] = float((current_price - vwap) / vwap)

    # Time of day (normalized 0-1, where 0 = market open, 1 = market close)
    if "timestamp" in minute_bars.columns:
        first_time = pd.to_datetime(minute_bars["timestamp"].iloc[0])
        last_time = pd.to_datetime(minute_bars["timestamp"].iloc[-1])
        # Calculate minutes since market open
        market_open_dt = first_time.replace(hour=9, minute=30, second=0, microsecond=0)
        minutes_since_open = (last_time - market_open_dt).total_seconds() / 60
        total_minutes = 6.5 * 60  # 6.5 hours
        features["time_of_day"] = float(min(minutes_since_open / total_minutes, 1.0))

    return features


def momentum_breakout_signal(
    minute_bars: pd.DataFrame,
    resistance_level: float | None = None,
    volume_threshold: float = 1.5,
) -> dict[str, Any]:
    """
    Detect momentum breakout signal.

    Buy when price breaks above resistance with high volume.

    Args:
        minute_bars: DataFrame with minute bars
        resistance_level: Resistance price level (if None, use recent high)
        volume_threshold: Volume multiplier threshold (default: 1.5x average)

    Returns:
        Dict with signal info: {'signal': 'BUY'|'SELL'|'HOLD', 'strength': 0-1, ...}
    """
    if minute_bars.empty or len(minute_bars) < 20:
        return {"signal": "HOLD", "strength": 0.0, "reason": "Insufficient data"}

    current_price = minute_bars["close"].iloc[-1]
    current_volume = minute_bars["volume"].iloc[-1]
    avg_volume = minute_bars["volume"].tail(20).mean()

    # Determine resistance level
    if resistance_level is None:
        resistance_level = minute_bars["high"].tail(20).max()

    # Check for breakout
    if current_price > resistance_level and current_volume > avg_volume * volume_threshold:
        strength = min((current_price - resistance_level) / resistance_level * 10, 1.0)
        return {
            "signal": "BUY",
            "strength": float(strength),
            "reason": f"Breakout above {resistance_level:.2f} with volume {current_volume/avg_volume:.1f}x average",
            "entry_price": float(current_price),
            "stop_loss": float(current_price * 0.97),  # 3% stop loss
            "target": float(current_price * 1.05),  # 5% target
        }

    return {"signal": "HOLD", "strength": 0.0, "reason": "No breakout detected"}


def mean_reversion_signal(
    minute_bars: pd.DataFrame,
    vwap: float | None = None,
    deviation_threshold: float = 0.02,
) -> dict[str, Any]:
    """
    Detect mean reversion signal.

    Buy when price is significantly below VWAP (oversold).

    Args:
        minute_bars: DataFrame with minute bars
        vwap: VWAP level (if None, calculate from bars)
        deviation_threshold: Minimum deviation from VWAP (default: 2%)

    Returns:
        Dict with signal info
    """
    if minute_bars.empty or len(minute_bars) < 20:
        return {"signal": "HOLD", "strength": 0.0, "reason": "Insufficient data"}

    current_price = minute_bars["close"].iloc[-1]

    # Calculate VWAP if not provided
    if vwap is None:
        if "volume" in minute_bars.columns:
            vwap = (minute_bars["close"] * minute_bars["volume"]).sum() / minute_bars["volume"].sum()
        else:
            vwap = minute_bars["close"].mean()

    if vwap is None or vwap <= 0:
        return {"signal": "HOLD", "strength": 0.0, "reason": "Cannot calculate VWAP"}

    # Check for oversold condition (price below VWAP)
    deviation = (current_price - vwap) / vwap

    if deviation < -deviation_threshold:
        strength = min(abs(deviation) / deviation_threshold, 1.0)
        return {
            "signal": "BUY",
            "strength": float(strength),
            "reason": f"Oversold: {deviation*100:.1f}% below VWAP",
            "entry_price": float(current_price),
            "stop_loss": float(current_price * 0.98),  # 2% stop loss
            "target": float(vwap),  # Target VWAP
        }

    return {"signal": "HOLD", "strength": 0.0, "reason": "Not oversold"}


def news_scalping_signal(
    sentiment_score: float,
    confidence: float = 0.7,
    sentiment_threshold: float = 0.3,
) -> dict[str, Any]:
    """
    Generate scalping signal based on news sentiment.

    Quick in/out based on strong sentiment.

    Args:
        sentiment_score: News sentiment score (-1 to 1)
        confidence: Model confidence (0-1)
        sentiment_threshold: Minimum sentiment for signal (default: 0.3)

    Returns:
        Dict with signal info
    """
    if abs(sentiment_score) < sentiment_threshold or confidence < 0.6:
        return {"signal": "HOLD", "strength": 0.0, "reason": "Weak sentiment or low confidence"}

    if sentiment_score > 0:
        strength = min(sentiment_score * confidence, 1.0)
        return {
            "signal": "BUY",
            "strength": float(strength),
            "reason": f"Positive news sentiment: {sentiment_score:.2f} (confidence: {confidence:.2f})",
            "holding_time_minutes": 15,  # Quick scalping
            "target_pct": 0.01,  # 1% target
            "stop_loss_pct": 0.005,  # 0.5% stop loss
        }
    else:
        return {"signal": "HOLD", "strength": 0.0, "reason": "Negative sentiment - avoid"}


def generate_intraday_signals(
    ticker: str,
    minute_bars: pd.DataFrame,
    strategy: str = "momentum",
    **kwargs: Any,
) -> dict[str, Any]:
    """
    Generate intraday trading signals for a ticker.

    Args:
        ticker: Ticker symbol
        minute_bars: DataFrame with minute bars
        strategy: Strategy type ('momentum', 'mean_reversion', 'news')
        **kwargs: Additional strategy parameters

    Returns:
        Dict with signal information
    """
    if strategy == "momentum":
        return momentum_breakout_signal(minute_bars, **kwargs)
    elif strategy == "mean_reversion":
        return mean_reversion_signal(minute_bars, **kwargs)
    elif strategy == "news":
        sentiment = kwargs.get("sentiment_score", 0.0)
        confidence = kwargs.get("confidence", 0.7)
        return news_scalping_signal(sentiment, confidence)
    else:
        raise ValueError(f"Unknown strategy: {strategy}")


def main() -> None:
    """CLI entry point for day trading signals."""
    parser = argparse.ArgumentParser(description="Generate intraday trading signals")
    parser.add_argument(
        "--ticker",
        type=str,
        required=True,
        help="Ticker symbol",
    )
    parser.add_argument(
        "--strategy",
        type=str,
        choices=["momentum", "mean_reversion", "news"],
        default="momentum",
        help="Trading strategy",
    )
    parser.add_argument(
        "--sentiment",
        type=float,
        help="News sentiment score (for news strategy)",
    )
    parser.add_argument(
        "--confidence",
        type=float,
        default=0.7,
        help="Model confidence (for news strategy)",
    )

    args = parser.parse_args()

    # Note: This is a placeholder - in production, you would:
    # 1. Fetch real-time minute bars from Alpaca API
    # 2. Calculate features
    # 3. Generate signals
    # 4. Execute trades via Alpaca API

    print(f"\nDay Trading Signal Generator")
    print(f"Ticker: {args.ticker}")
    print(f"Strategy: {args.strategy}")
    print(f"\nNote: This module requires integration with Alpaca API for real-time data.")
    print(f"Use Alpaca MCP server tools to fetch minute bars and execute trades.")


if __name__ == "__main__":
    main()
