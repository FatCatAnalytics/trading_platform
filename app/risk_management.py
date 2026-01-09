"""
Risk management module for Trading Signals system.

Provides:
- Position sizing (Kelly Criterion, volatility-based)
- Stop loss calculations
- Portfolio limits and constraints
- Correlation filtering
"""

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import text

from app.config import LONDON_TZ
from app.db import fetch_dataframe, get_session

logger = structlog.get_logger()

# Risk management constants
DEFAULT_MAX_POSITION_SIZE = 0.05  # 5% max per position
DEFAULT_MAX_SECTOR_EXPOSURE = 0.20  # 20% max per sector
DEFAULT_STOP_LOSS_PCT = 0.05  # 5% stop loss
DEFAULT_MAX_CORRELATION = 0.70  # Max correlation between positions
DEFAULT_MAX_DRAWDOWN = 0.15  # 15% max portfolio drawdown
DEFAULT_DAILY_LOSS_LIMIT = 0.03  # 3% max daily loss
DEFAULT_MAX_CONSECUTIVE_LOSSES = 5  # Circuit breaker after 5 consecutive losses


def calculate_kelly_position_size(
    win_rate: float, avg_win: float, avg_loss: float, kelly_fraction: float = 0.25
) -> float:
    """
    Calculate position size using Kelly Criterion.

    Kelly % = (win_rate * avg_win - (1 - win_rate) * abs(avg_loss)) / avg_win

    Args:
        win_rate: Historical win rate (0-1)
        avg_win: Average winning trade return (e.g., 0.05 for 5%)
        avg_loss: Average losing trade return (e.g., -0.03 for -3%)
        kelly_fraction: Fraction of Kelly to use (default 0.25 = quarter Kelly)

    Returns:
        Position size as fraction of portfolio (0-1)
    """
    if avg_win <= 0 or win_rate <= 0:
        return 0.0

    kelly_pct = (win_rate * avg_win - (1 - win_rate) * abs(avg_loss)) / avg_win

    # Use fractional Kelly for safety
    position_size = kelly_pct * kelly_fraction

    # Cap at reasonable maximum
    return min(max(position_size, 0.0), DEFAULT_MAX_POSITION_SIZE)


def calculate_volatility_position_size(
    volatility: float, target_volatility: float = 0.15, base_size: float = 0.04
) -> float:
    """
    Calculate position size based on volatility.

    Lower volatility = larger position, higher volatility = smaller position.

    Args:
        volatility: Stock's realized volatility (e.g., 0.20 for 20%)
        target_volatility: Target portfolio volatility (default: 15%)
        base_size: Base position size (default: 4%)

    Returns:
        Position size as fraction of portfolio
    """
    if volatility <= 0:
        return base_size

    # Scale position inversely with volatility
    vol_ratio = target_volatility / volatility
    position_size = base_size * vol_ratio

    return min(max(position_size, 0.01), DEFAULT_MAX_POSITION_SIZE)


def calculate_stop_loss_price(entry_price: float, stop_loss_pct: float = DEFAULT_STOP_LOSS_PCT) -> float:
    """
    Calculate stop loss price.

    Args:
        entry_price: Entry price
        stop_loss_pct: Stop loss percentage (default: 5%)

    Returns:
        Stop loss price
    """
    return entry_price * (1 - stop_loss_pct)


def calculate_trailing_stop(
    entry_price: float,
    current_price: float,
    highest_price: float,
    trailing_pct: float = 0.03,
) -> float:
    """
    Calculate trailing stop loss price.

    Args:
        entry_price: Original entry price
        current_price: Current price
        highest_price: Highest price since entry
        trailing_pct: Trailing stop percentage (default: 3%)

    Returns:
        Trailing stop price
    """
    # Trailing stop follows highest price down
    trailing_stop = highest_price * (1 - trailing_pct)

    # Never go below entry stop loss
    entry_stop = calculate_stop_loss_price(entry_price)
    return max(trailing_stop, entry_stop)


def check_drawdown_limit(
    current_equity: float,
    peak_equity: float,
    max_drawdown: float = DEFAULT_MAX_DRAWDOWN,
) -> dict[str, any]:
    """
    Check if portfolio drawdown exceeds limit.

    Args:
        current_equity: Current portfolio value
        peak_equity: Peak portfolio value
        max_drawdown: Maximum allowed drawdown (default: 15%)

    Returns:
        Dict with drawdown info and trading allowed status
    """
    if peak_equity <= 0:
        return {
            "drawdown_pct": 0.0,
            "max_drawdown": max_drawdown,
            "trading_allowed": True,
            "message": "No peak equity recorded",
        }

    current_drawdown = (peak_equity - current_equity) / peak_equity

    trading_allowed = current_drawdown < max_drawdown

    message = ""
    if not trading_allowed:
        message = f"⚠️ CIRCUIT BREAKER: Drawdown {current_drawdown*100:.1f}% exceeds limit {max_drawdown*100:.1f}%"
        logger.warning(
            "drawdown_limit_exceeded",
            current_drawdown=current_drawdown,
            max_drawdown=max_drawdown,
            current_equity=current_equity,
            peak_equity=peak_equity,
        )

    return {
        "drawdown_pct": current_drawdown,
        "max_drawdown": max_drawdown,
        "trading_allowed": trading_allowed,
        "message": message,
    }


def check_daily_loss_limit(
    daily_pnl: float,
    portfolio_value: float,
    daily_loss_limit: float = DEFAULT_DAILY_LOSS_LIMIT,
) -> dict[str, any]:
    """
    Check if daily loss exceeds limit.

    Args:
        daily_pnl: Today's P&L (negative for loss)
        portfolio_value: Total portfolio value
        daily_loss_limit: Maximum allowed daily loss (default: 3%)

    Returns:
        Dict with daily loss info and trading allowed status
    """
    if portfolio_value <= 0:
        return {
            "daily_loss_pct": 0.0,
            "daily_loss_limit": daily_loss_limit,
            "trading_allowed": True,
            "message": "No portfolio value",
        }

    daily_loss_pct = -daily_pnl / portfolio_value if daily_pnl < 0 else 0.0
    trading_allowed = daily_loss_pct < daily_loss_limit

    message = ""
    if not trading_allowed:
        message = f"⚠️ DAILY LOSS LIMIT: Lost {daily_loss_pct*100:.1f}% today (limit: {daily_loss_limit*100:.1f}%)"
        logger.warning(
            "daily_loss_limit_exceeded",
            daily_loss_pct=daily_loss_pct,
            daily_loss_limit=daily_loss_limit,
            daily_pnl=daily_pnl,
        )

    return {
        "daily_loss_pct": daily_loss_pct,
        "daily_loss_limit": daily_loss_limit,
        "trading_allowed": trading_allowed,
        "message": message,
    }


def check_consecutive_losses(
    recent_trades: list[dict],
    max_consecutive: int = DEFAULT_MAX_CONSECUTIVE_LOSSES,
) -> dict[str, any]:
    """
    Check for consecutive losing trades (circuit breaker).

    Args:
        recent_trades: List of recent trade dicts with 'pnl' key
        max_consecutive: Maximum consecutive losses before circuit breaker

    Returns:
        Dict with consecutive loss info and trading allowed status
    """
    if not recent_trades:
        return {
            "consecutive_losses": 0,
            "max_consecutive": max_consecutive,
            "trading_allowed": True,
            "message": "",
        }

    # Count consecutive losses from most recent
    consecutive_losses = 0
    for trade in reversed(recent_trades):
        pnl = trade.get("pnl", 0)
        if pnl < 0:
            consecutive_losses += 1
        else:
            break

    trading_allowed = consecutive_losses < max_consecutive

    message = ""
    if not trading_allowed:
        message = f"⚠️ CIRCUIT BREAKER: {consecutive_losses} consecutive losses (limit: {max_consecutive})"
        logger.warning(
            "consecutive_loss_limit_exceeded",
            consecutive_losses=consecutive_losses,
            max_consecutive=max_consecutive,
        )

    return {
        "consecutive_losses": consecutive_losses,
        "max_consecutive": max_consecutive,
        "trading_allowed": trading_allowed,
        "message": message,
    }


def validate_risk_limits(
    current_equity: float = 0.0,
    peak_equity: float = 0.0,
    daily_pnl: float = 0.0,
    portfolio_value: float = 0.0,
    recent_trades: list[dict] | None = None,
) -> dict[str, any]:
    """
    Validate all risk limits and return combined status.

    Args:
        current_equity: Current portfolio equity
        peak_equity: Peak portfolio equity
        daily_pnl: Today's P&L
        portfolio_value: Total portfolio value
        recent_trades: List of recent trades

    Returns:
        Dict with overall trading allowed status and details
    """
    results = {
        "trading_allowed": True,
        "messages": [],
        "checks": {},
    }

    # Check drawdown
    drawdown_check = check_drawdown_limit(current_equity, peak_equity)
    results["checks"]["drawdown"] = drawdown_check
    if not drawdown_check["trading_allowed"]:
        results["trading_allowed"] = False
        results["messages"].append(drawdown_check["message"])

    # Check daily loss
    daily_check = check_daily_loss_limit(daily_pnl, portfolio_value)
    results["checks"]["daily_loss"] = daily_check
    if not daily_check["trading_allowed"]:
        results["trading_allowed"] = False
        results["messages"].append(daily_check["message"])

    # Check consecutive losses
    consec_check = check_consecutive_losses(recent_trades or [])
    results["checks"]["consecutive_losses"] = consec_check
    if not consec_check["trading_allowed"]:
        results["trading_allowed"] = False
        results["messages"].append(consec_check["message"])

    if results["trading_allowed"]:
        logger.info("risk_limits_ok")
    else:
        logger.warning(
            "risk_limits_breached",
            messages=results["messages"],
        )

    return results


def get_portfolio_correlations(tickers: list[str], lookback_days: int = 60) -> pd.DataFrame:
    """
    Get correlation matrix for a list of tickers.

    Args:
        tickers: List of ticker symbols
        lookback_days: Number of days to use for correlation

    Returns:
        Correlation matrix DataFrame
    """
    if not tickers:
        return pd.DataFrame()

    # Get recent price data
    query = """
        SELECT ticker, date, close
        FROM fact_price_daily
        WHERE ticker = ANY(:tickers)
          AND date >= CURRENT_DATE - INTERVAL ':lookback_days days'
        ORDER BY ticker, date
    """

    df = fetch_dataframe(query, {"tickers": tickers, "lookback_days": lookback_days})

    if df.empty:
        return pd.DataFrame()

    # Pivot to get returns
    df["date"] = pd.to_datetime(df["date"])
    df_pivot = df.pivot(index="date", columns="ticker", values="close")

    # Calculate returns
    returns = df_pivot.pct_change().dropna()

    # Calculate correlation
    correlation = returns.corr()

    return correlation


def filter_by_correlation(
    tickers: list[str],
    max_correlation: float = DEFAULT_MAX_CORRELATION,
    lookback_days: int = 60,
) -> list[str]:
    """
    Filter tickers to avoid highly correlated positions.

    Args:
        tickers: List of ticker symbols
        max_correlation: Maximum allowed correlation (default: 0.70)
        lookback_days: Days to use for correlation calculation

    Returns:
        Filtered list of tickers
    """
    if len(tickers) <= 1:
        return tickers

    correlation = get_portfolio_correlations(tickers, lookback_days)

    if correlation.empty:
        return tickers

    # Greedy selection: keep first ticker, then add others if not too correlated
    selected = [tickers[0]]
    remaining = tickers[1:]

    for ticker in remaining:
        # Check correlation with all selected tickers
        max_corr_with_selected = 0.0
        for selected_ticker in selected:
            if ticker in correlation.index and selected_ticker in correlation.columns:
                corr = abs(correlation.loc[ticker, selected_ticker])
                max_corr_with_selected = max(max_corr_with_selected, corr)

        if max_corr_with_selected < max_correlation:
            selected.append(ticker)

    logger.info(
        "correlation_filter_applied",
        input_count=len(tickers),
        output_count=len(selected),
        max_correlation=max_correlation,
    )

    return selected


def check_portfolio_limits(
    positions: dict[str, float],
    ticker_sectors: dict[str, str],
    max_position_size: float = DEFAULT_MAX_POSITION_SIZE,
    max_sector_exposure: float = DEFAULT_MAX_SECTOR_EXPOSURE,
) -> dict[str, list[str]]:
    """
    Check if portfolio violates position or sector limits.

    Args:
        positions: Dict of {ticker: position_size}
        ticker_sectors: Dict of {ticker: sector}
        max_position_size: Maximum position size (default: 5%)
        max_sector_exposure: Maximum sector exposure (default: 20%)

    Returns:
        Dict with 'violations' list and 'warnings' list
    """
    violations = []
    warnings = []

    # Check individual position sizes
    for ticker, size in positions.items():
        if size > max_position_size:
            violations.append(f"{ticker}: Position size {size*100:.1f}% exceeds max {max_position_size*100:.1f}%")

    # Check sector exposure
    sector_exposure: dict[str, float] = {}
    for ticker, size in positions.items():
        sector = ticker_sectors.get(ticker, "Unknown")
        sector_exposure[sector] = sector_exposure.get(sector, 0.0) + size

    for sector, exposure in sector_exposure.items():
        if exposure > max_sector_exposure:
            violations.append(
                f"Sector {sector}: Exposure {exposure*100:.1f}% exceeds max {max_sector_exposure*100:.1f}%"
            )
        elif exposure > max_sector_exposure * 0.8:  # Warning at 80% of limit
            warnings.append(
                f"Sector {sector}: Exposure {exposure*100:.1f}% approaching limit {max_sector_exposure*100:.1f}%"
            )

    return {"violations": violations, "warnings": warnings}


def calculate_position_sizes(
    signals: pd.DataFrame,
    method: str = "score_weighted",
    portfolio_value: float = 100000.0,
    max_position_size: float = DEFAULT_MAX_POSITION_SIZE,
    min_score_threshold: float = 0.6,
    score_weight_power: float = 2.0,
) -> pd.DataFrame:
    """
    Calculate position sizes for a list of signals.

    Now weights positions by signal score - higher scores get larger positions.
    Only invests in signals above minimum threshold.
    
    For small budgets (< $1000), automatically adjusts to use larger position sizes
    to ensure you can actually buy shares.

    Args:
        signals: DataFrame with columns: ticker, score, realized_vol_1w, last_close
        method: Sizing method:
            - 'score_weighted': Weight by signal score (RECOMMENDED)
            - 'equal': Equal weight (ignores scores)
            - 'volatility': Inverse volatility (ignores scores)
            - 'kelly': Kelly Criterion (ignores scores)
        portfolio_value: Total portfolio value
        max_position_size: Maximum position size per ticker
        min_score_threshold: Minimum score to invest (default: 0.6)
        score_weight_power: Power to apply to scores (default: 2.0 = squared)

    Returns:
        DataFrame with added 'position_size', 'shares', and 'position_value' columns
    """
    result = signals.copy()
    
    # Handle None max_position_size (use default)
    if max_position_size is None:
        max_position_size = DEFAULT_MAX_POSITION_SIZE
    
    # Store original max_position_size to check if it was explicitly set
    original_max_position_size = max_position_size
    
    # For small budgets, adjust max position size to ensure we can buy shares
    # With $500, 5% = $25, which might not buy 1 share of expensive stocks
    # With $1000, 5% = $50, which might still not buy 1 share of expensive stocks
    # BUT: Only adjust if using default (DEFAULT_MAX_POSITION_SIZE), not if explicitly set
    if portfolio_value < 2000 and max_position_size == DEFAULT_MAX_POSITION_SIZE:
        # Use larger position sizes for small budgets (20-50% per position)
        # This ensures we can actually buy shares
        if portfolio_value < 1000:
            # Very small budget: 50% max per position
            max_position_size = min(0.50, max_position_size * 10)  # Cap at 50%
        else:
            # Small budget ($1000-2000): 20-30% per position
            max_position_size = min(0.30, max_position_size * 6)  # Cap at 30%
        logger.info(
            "small_budget_adjustment",
            portfolio_value=portfolio_value,
            adjusted_max_position_size=max_position_size,
        )
    elif max_position_size != DEFAULT_MAX_POSITION_SIZE and max_position_size != original_max_position_size:
        # Explicitly set max_position_size (e.g., for concentrated strategy)
        logger.info(
            "explicit_max_position_size",
            max_position_size=max_position_size,
            portfolio_value=portfolio_value,
        )
    """
    Calculate position sizes for a list of signals.

    Now weights positions by signal score - higher scores get larger positions.
    Only invests in signals above minimum threshold.

    Args:
        signals: DataFrame with columns: ticker, score, realized_vol_1w, last_close
        method: Sizing method:
            - 'score_weighted': Weight by signal score (RECOMMENDED)
            - 'equal': Equal weight (ignores scores)
            - 'volatility': Inverse volatility (ignores scores)
            - 'kelly': Kelly Criterion (ignores scores)
        portfolio_value: Total portfolio value
        max_position_size: Maximum position size per ticker
        min_score_threshold: Minimum score to invest (default: 0.6)
        score_weight_power: Power to apply to scores (default: 2.0 = squared)

    Returns:
        DataFrame with added 'position_size', 'shares', and 'position_value' columns
    """
    result = signals.copy()

    # Filter by minimum score threshold (don't invest in everything!)
    if "score" in result.columns:
        initial_count = len(result)
        result = result[result["score"] >= min_score_threshold].copy()
        filtered_count = initial_count - len(result)
        if filtered_count > 0:
            logger.info(
                "signals_filtered_by_score",
                threshold=min_score_threshold,
                filtered_out=filtered_count,
                remaining=len(result),
            )

    if result.empty:
        result["position_size"] = 0.0
        result["position_value"] = 0.0
        result["shares"] = 0
        return result

    if method == "score_weighted":
        # Weight positions by signal score (higher score = larger position)
        # This is the recommended method - it uses your model's confidence
        
        if "score" not in result.columns:
            logger.warning("score_column_missing_fallback_to_equal")
            method = "equal"
        else:
            # Normalize scores to 0-1 range (they should already be, but ensure)
            scores = result["score"].clip(0, 1)
            
            # Apply power to emphasize differences (squared by default)
            # Score 0.9 vs 0.6: 0.9^2 = 0.81, 0.6^2 = 0.36 (2.25x difference)
            weighted_scores = scores ** score_weight_power
            
            # Normalize to sum to 1.0 (proportional allocation)
            total_weight = weighted_scores.sum()
            if total_weight > 0:
                score_weights = weighted_scores / total_weight
            else:
                # Fallback if all scores are 0
                score_weights = pd.Series([1.0 / len(result)] * len(result), index=result.index)
            
            # Scale to max position size
            # Top signal gets max_position_size, others scale proportionally
            max_weight = score_weights.max()
            if max_weight > 0:
                # Scale so highest score gets max_position_size
                scale_factor = max_position_size / max_weight
                result["position_size"] = (score_weights * scale_factor).clip(0.01, max_position_size)
            else:
                # Equal fallback
                result["position_size"] = min(1.0 / len(result), max_position_size)
            
            logger.info(
                "score_weighted_sizing",
                signals=len(result),
                min_score=float(scores.min()),
                max_score=float(scores.max()),
                min_position_pct=float(result["position_size"].min() * 100),
                max_position_pct=float(result["position_size"].max() * 100),
            )

    elif method == "equal":
        # Equal weight all positions (ignores scores - not recommended)
        num_positions = len(result)
        if num_positions > 0:
            position_size = min(1.0 / num_positions, max_position_size)
            result["position_size"] = position_size
        else:
            result["position_size"] = 0.0

    elif method == "volatility":
        # Size inversely with volatility, but also weight by score
        if "realized_vol_1w" in result.columns and "score" in result.columns:
            # Combine volatility and score weighting
            base_size = max_position_size * 0.8
            
            # Volatility component (inverse)
            vol_sizes = result["realized_vol_1w"].apply(
                lambda vol: calculate_volatility_position_size(
                    vol if pd.notna(vol) and vol > 0 else 0.20, base_size=base_size
                )
            )
            
            # Score component (proportional to score)
            scores = result["score"].clip(0, 1)
            score_weights = scores / scores.sum() if scores.sum() > 0 else pd.Series([1.0/len(result)] * len(result), index=result.index)
            score_sizes = score_weights * max_position_size
            
            # Combine: 50% volatility, 50% score
            result["position_size"] = (vol_sizes * 0.5 + score_sizes * 0.5).clip(0.01, max_position_size)
        elif "realized_vol_1w" in result.columns:
            # Fallback to volatility only
            base_size = max_position_size * 0.8
            result["position_size"] = result["realized_vol_1w"].apply(
                lambda vol: calculate_volatility_position_size(
                    vol if pd.notna(vol) and vol > 0 else 0.20, base_size=base_size
                )
            )
        else:
            # Fallback to equal if no volatility data
            num_positions = len(result)
            position_size = min(1.0 / num_positions, max_position_size) if num_positions > 0 else 0.0
            result["position_size"] = position_size

    elif method == "kelly":
        # Kelly Criterion with score weighting
        win_rate = 0.55  # Assume 55% win rate
        avg_win = 0.05  # Assume 5% average win
        avg_loss = -0.03  # Assume 3% average loss

        kelly_base = calculate_kelly_position_size(win_rate, avg_win, avg_loss)
        
        # Weight Kelly size by score
        if "score" in result.columns:
            scores = result["score"].clip(0, 1)
            score_multiplier = scores / scores.max() if scores.max() > 0 else 1.0
            result["position_size"] = (kelly_base * score_multiplier).clip(0.01, max_position_size)
        else:
            result["position_size"] = min(kelly_base, max_position_size)

    else:
        raise ValueError(f"Unknown sizing method: {method}. Use 'score_weighted', 'equal', 'volatility', or 'kelly'")

    # Calculate number of shares (requires last_close price)
    if "last_close" in result.columns:
        result["position_value"] = result["position_size"] * portfolio_value
        
        # For small budgets (< $1000), ensure minimum position value of $25
        # This ensures you can actually buy at least 1 share of most stocks
        min_position_value = 25.0 if portfolio_value < 1000 else 10.0
        result["position_value"] = result["position_value"].clip(lower=min_position_value)
        
        # Recalculate position_size based on adjusted position_value
        result["position_size"] = result["position_value"] / portfolio_value
        
        result["shares"] = (result["position_value"] / result["last_close"]).round(0).astype(int)
        # Filter out zero-share positions
        result = result[result["shares"] > 0].copy()
        
        # Recalculate actual position_value based on shares bought
        result["position_value"] = result["shares"] * result["last_close"]
    else:
        result["position_value"] = 0.0
        result["shares"] = 0

    return result


def apply_risk_filters(
    signals: pd.DataFrame,
    max_position_size: float = DEFAULT_MAX_POSITION_SIZE,
    max_sector_exposure: float = DEFAULT_MAX_SECTOR_EXPOSURE,
    apply_correlation_filter: bool = True,
) -> pd.DataFrame:
    """
    Apply all risk filters to signals.

    Args:
        signals: DataFrame with signals
        max_position_size: Maximum position size
        max_sector_exposure: Maximum sector exposure
        apply_correlation_filter: Whether to filter by correlation

    Returns:
        Filtered DataFrame
    """
    if signals.empty:
        return signals

    result = signals.copy()

    # Filter by correlation if requested
    if apply_correlation_filter and len(result) > 1:
        tickers = result["ticker"].tolist()
        filtered_tickers = filter_by_correlation(tickers)
        result = result[result["ticker"].isin(filtered_tickers)]

    # Check portfolio limits (for warnings only, don't filter)
    if "sector" in result.columns:
        positions = dict(zip(result["ticker"], result.get("position_size", [0.04] * len(result))))
        ticker_sectors = dict(zip(result["ticker"], result["sector"]))
        limits = check_portfolio_limits(positions, ticker_sectors, max_position_size, max_sector_exposure)

        if limits["violations"]:
            logger.warning("portfolio_limit_violations", violations=limits["violations"])
        if limits["warnings"]:
            logger.info("portfolio_limit_warnings", warnings=limits["warnings"])

    return result
