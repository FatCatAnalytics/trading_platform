"""
Market regime and cross-asset features for Trading Signals system.

Provides:
- VIX level (market fear/greed indicator)
- SPY correlation (market beta)
- Sector ETF performance
- Market breadth indicators
"""

from datetime import date, timedelta

import pandas as pd
import structlog
from sqlalchemy import text

from app.db import fetch_dataframe

logger = structlog.get_logger()


def get_vix_level(as_of_date: date) -> float | None:
    """
    Get VIX level for a given date.

    VIX > 20 = high volatility/fear
    VIX < 15 = low volatility/calm

    Args:
        as_of_date: Date to get VIX for

    Returns:
        VIX level or None if not available
    """
    # Try to get from price data if we have VIX ticker
    # For now, return None - would need to add VIX to tickers.txt
    # In production, fetch from external API or add VIX to price ingestion
    return None


def get_spy_performance(
    start_date: date, end_date: date
) -> dict[str, float | None]:
    """
    Get SPY (S&P 500) performance metrics.

    Args:
        start_date: Start date
        end_date: End date

    Returns:
        Dict with return, volatility, etc.
    """
    query = """
        SELECT date, close, volume
        FROM fact_price_daily
        WHERE ticker = 'SPY'
          AND date >= :start_date
          AND date <= :end_date
        ORDER BY date
    """
    df = fetch_dataframe(query, {"start_date": start_date, "end_date": end_date})

    if df.empty:
        return {
            "return": None,
            "volatility": None,
            "volume_avg": None,
        }

    df["return"] = df["close"].pct_change()

    return {
        "return": float(df["return"].sum()) if len(df) > 1 else None,
        "volatility": float(df["return"].std()) if len(df) > 1 else None,
        "volume_avg": float(df["volume"].mean()) if not df.empty else None,
    }


def calculate_ticker_correlation_with_spy(
    ticker: str, start_date: date, end_date: date, lookback_days: int = 60
) -> float | None:
    """
    Calculate correlation between ticker and SPY over lookback period.

    Args:
        ticker: Ticker symbol
        start_date: End date for correlation window
        end_date: Not used (backward compatibility)
        lookback_days: Days to look back for correlation

    Returns:
        Correlation coefficient (-1 to 1) or None
    """
    correlation_start = start_date - timedelta(days=lookback_days)

    query = """
        SELECT 
            p1.date,
            p1.close as ticker_close,
            p2.close as spy_close
        FROM fact_price_daily p1
        JOIN fact_price_daily p2 ON p1.date = p2.date
        WHERE p1.ticker = :ticker
          AND p2.ticker = 'SPY'
          AND p1.date >= :start_date
          AND p1.date <= :end_date
        ORDER BY p1.date
    """
    df = fetch_dataframe(
        query,
        {
            "ticker": ticker,
            "start_date": correlation_start,
            "end_date": start_date,
        },
    )

    if df.empty or len(df) < 20:
        return None

    # Calculate returns
    df["ticker_return"] = df["ticker_close"].pct_change()
    df["spy_return"] = df["spy_close"].pct_change()

    # Calculate correlation
    correlation = df["ticker_return"].corr(df["spy_return"])

    return float(correlation) if pd.notna(correlation) else None


def get_sector_performance(
    sector: str, start_date: date, end_date: date
) -> dict[str, float | None]:
    """
    Get sector ETF performance.

    Common sector ETFs:
    - XLV (Healthcare)
    - XLK (Technology)
    - XLF (Financials)
    - XLE (Energy)
    - XLI (Industrials)

    Args:
        sector: Sector name
        end_date: End date
        start_date: Start date

    Returns:
        Dict with sector performance metrics
    """
    # Map sectors to ETFs (simplified)
    sector_etf_map = {
        "health care": "XLV",
        "healthcare": "XLV",
        "technology": "XLK",
        "information technology": "XLK",
        "financials": "XLF",
        "financial services": "XLF",
        "energy": "XLE",
        "industrials": "XLI",
    }

    etf = sector_etf_map.get(sector.lower())
    if not etf:
        return {"return": None, "volatility": None}

    query = """
        SELECT date, close
        FROM fact_price_daily
        WHERE ticker = :etf
          AND date >= :start_date
          AND date <= :end_date
        ORDER BY date
    """
    df = fetch_dataframe(query, {"etf": etf, "start_date": start_date, "end_date": end_date})

    if df.empty or len(df) < 2:
        return {"return": None, "volatility": None}

    df["return"] = df["close"].pct_change()

    return {
        "return": float(df["return"].sum()) if len(df) > 1 else None,
        "volatility": float(df["return"].std()) if len(df) > 1 else None,
    }


def calculate_market_regime_features(
    as_of_date: date, lookback_days: int = 20
) -> dict[str, float | None]:
    """
    Calculate market regime features.

    Features:
    - Market trend (SPY momentum)
    - Market volatility (SPY volatility)
    - Market breadth (advancing vs declining - simplified)

    Args:
        as_of_date: Date to calculate features for
        lookback_days: Days to look back

    Returns:
        Dict of market regime features
    """
    start_date = as_of_date - timedelta(days=lookback_days)

    spy_data = get_spy_performance(start_date, as_of_date)

    # Calculate market trend (momentum)
    market_trend = spy_data.get("return")

    # Market volatility
    market_volatility = spy_data.get("volatility")

    return {
        "market_trend": market_trend,
        "market_volatility": market_volatility,
        "market_regime": (
            "bull" if market_trend and market_trend > 0.02
            else "bear" if market_trend and market_trend < -0.02
            else "neutral"
        ) if market_trend else None,
    }


def add_market_features_to_dataframe(
    df: pd.DataFrame, week_start: date
) -> pd.DataFrame:
    """
    Add market regime and cross-asset features to feature DataFrame.

    Args:
        df: DataFrame with ticker features
        week_start: Week start date

    Returns:
        DataFrame with added market features
    """
    result = df.copy()

    # Get market regime
    market_regime = calculate_market_regime_features(week_start)

    # Add market features to all rows
    result["market_trend"] = market_regime.get("market_trend")
    result["market_volatility"] = market_regime.get("market_volatility")

    # Calculate SPY correlation for each ticker
    if "ticker" in result.columns:
        correlations = []
        for ticker in result["ticker"]:
            corr = calculate_ticker_correlation_with_spy(ticker, week_start, week_start)
            correlations.append(corr)
        result["spy_correlation"] = correlations

    # Add sector performance if sector column exists
    if "sector" in result.columns:
        sector_returns = []
        for sector in result["sector"]:
            if sector:
                sector_perf = get_sector_performance(
                    sector, week_start - timedelta(days=7), week_start
                )
                sector_returns.append(sector_perf.get("return"))
            else:
                sector_returns.append(None)
        result["sector_return"] = sector_returns

    return result
