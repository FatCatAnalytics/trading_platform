"""
Technical indicators module for Trading Signals system.

Provides technical analysis indicators computed from price data:
- RSI (Relative Strength Index)
- MACD (Moving Average Convergence Divergence)
- Bollinger Bands
- Moving Averages (SMA, EMA)
- ATR (Average True Range)
- Stochastic Oscillator
"""

import numpy as np
import pandas as pd


def calculate_rsi(prices: pd.Series, period: int = 14) -> pd.Series:
    """
    Calculate Relative Strength Index (RSI).

    RSI measures momentum on a scale of 0-100.
    Values > 70 indicate overbought, < 30 indicate oversold.

    Args:
        prices: Series of closing prices
        period: Lookback period (default: 14)

    Returns:
        Series of RSI values
    """
    delta = prices.diff()
    gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()

    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))

    return rsi


def calculate_macd(
    prices: pd.Series,
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> dict[str, pd.Series]:
    """
    Calculate MACD (Moving Average Convergence Divergence).

    Returns MACD line, signal line, and histogram.

    Args:
        prices: Series of closing prices
        fast_period: Fast EMA period (default: 12)
        slow_period: Slow EMA period (default: 26)
        signal_period: Signal line EMA period (default: 9)

    Returns:
        Dict with 'macd', 'signal', 'histogram' Series
    """
    ema_fast = prices.ewm(span=fast_period, adjust=False).mean()
    ema_slow = prices.ewm(span=slow_period, adjust=False).mean()

    macd_line = ema_fast - ema_slow
    signal_line = macd_line.ewm(span=signal_period, adjust=False).mean()
    histogram = macd_line - signal_line

    return {
        "macd": macd_line,
        "signal": signal_line,
        "histogram": histogram,
    }


def calculate_bollinger_bands(
    prices: pd.Series, period: int = 20, num_std: float = 2.0
) -> dict[str, pd.Series]:
    """
    Calculate Bollinger Bands.

    Returns upper band, middle band (SMA), and lower band.

    Args:
        prices: Series of closing prices
        period: Moving average period (default: 20)
        num_std: Number of standard deviations (default: 2.0)

    Returns:
        Dict with 'upper', 'middle', 'lower' Series
    """
    middle = prices.rolling(window=period).mean()
    std = prices.rolling(window=period).std()

    upper = middle + (std * num_std)
    lower = middle - (std * num_std)

    return {
        "upper": upper,
        "middle": middle,
        "lower": lower,
    }


def calculate_sma(prices: pd.Series, period: int) -> pd.Series:
    """
    Calculate Simple Moving Average.

    Args:
        prices: Series of prices
        period: Moving average period

    Returns:
        Series of SMA values
    """
    return prices.rolling(window=period).mean()


def calculate_ema(prices: pd.Series, period: int) -> pd.Series:
    """
    Calculate Exponential Moving Average.

    Args:
        prices: Series of prices
        period: EMA period

    Returns:
        Series of EMA values
    """
    return prices.ewm(span=period, adjust=False).mean()


def calculate_atr(
    high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14
) -> pd.Series:
    """
    Calculate Average True Range (ATR).

    Measures volatility.

    Args:
        high: Series of high prices
        low: Series of low prices
        close: Series of closing prices
        period: ATR period (default: 14)

    Returns:
        Series of ATR values
    """
    high_low = high - low
    high_close = np.abs(high - close.shift())
    low_close = np.abs(low - close.shift())

    true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = true_range.rolling(window=period).mean()

    return atr


def calculate_stochastic(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    k_period: int = 14,
    d_period: int = 3,
) -> dict[str, pd.Series]:
    """
    Calculate Stochastic Oscillator (%K and %D).

    Args:
        high: Series of high prices
        low: Series of low prices
        close: Series of closing prices
        k_period: %K period (default: 14)
        d_period: %D smoothing period (default: 3)

    Returns:
        Dict with 'k' (%K) and 'd' (%D) Series
    """
    lowest_low = low.rolling(window=k_period).min()
    highest_high = high.rolling(window=k_period).max()

    k = 100 * ((close - lowest_low) / (highest_high - lowest_low))
    d = k.rolling(window=d_period).mean()

    return {"k": k, "d": d}


def calculate_price_position_in_bb(
    price: float, upper: float, lower: float
) -> float:
    """
    Calculate position of price within Bollinger Bands.

    Returns value between 0 (at lower band) and 1 (at upper band).

    Args:
        price: Current price
        upper: Upper Bollinger Band
        lower: Lower Bollinger Band

    Returns:
        Position value (0-1), or 0.5 if bands are equal
    """
    if upper == lower:
        return 0.5
    return (price - lower) / (upper - lower)


def calculate_all_indicators(
    df: pd.DataFrame,
    close_col: str = "close",
    high_col: str = "high",
    low_col: str = "low",
) -> pd.DataFrame:
    """
    Calculate all technical indicators for a price DataFrame.

    Args:
        df: DataFrame with OHLC price data
        close_col: Name of close price column
        high_col: Name of high price column
        low_col: Name of low price column

    Returns:
        DataFrame with added indicator columns
    """
    result = df.copy()

    # RSI
    result["rsi_14"] = calculate_rsi(result[close_col], period=14)

    # MACD
    macd = calculate_macd(result[close_col])
    result["macd"] = macd["macd"]
    result["macd_signal"] = macd["signal"]
    result["macd_histogram"] = macd["histogram"]

    # Bollinger Bands
    bb = calculate_bollinger_bands(result[close_col])
    result["bb_upper"] = bb["upper"]
    result["bb_middle"] = bb["middle"]
    result["bb_lower"] = bb["lower"]
    result["bb_position"] = result.apply(
        lambda row: calculate_price_position_in_bb(
            row[close_col], row["bb_upper"], row["bb_lower"]
        )
        if pd.notna(row["bb_upper"]) and pd.notna(row["bb_lower"])
        else None,
        axis=1,
    )

    # Moving Averages
    result["sma_20"] = calculate_sma(result[close_col], period=20)
    result["sma_50"] = calculate_sma(result[close_col], period=50)
    result["ema_12"] = calculate_ema(result[close_col], period=12)
    result["ema_26"] = calculate_ema(result[close_col], period=26)

    # ATR
    result["atr_14"] = calculate_atr(
        result[high_col], result[low_col], result[close_col], period=14
    )

    # Stochastic
    stoch = calculate_stochastic(result[high_col], result[low_col], result[close_col])
    result["stoch_k"] = stoch["k"]
    result["stoch_d"] = stoch["d"]

    # Price vs Moving Averages
    result["price_vs_sma20"] = (result[close_col] - result["sma_20"]) / result["sma_20"]
    result["price_vs_sma50"] = (result[close_col] - result["sma_50"]) / result["sma_50"]

    return result
