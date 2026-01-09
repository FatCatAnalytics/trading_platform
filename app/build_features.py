"""
Feature engineering module for Trading Signals system.

Builds weekly aggregated features for each ticker from:
- News data (sentiment, event counts) from the prior completed week
- Price data (returns, momentum, volatility) strictly point-in-time

CRITICAL: No lookahead bias - all features computed from data available at prediction time.
"""

import argparse
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import structlog
from sqlalchemy import text

from app.config import (
    ALLOWED_INDUSTRIES,
    LONDON_TZ,
    MIN_AVG_DOLLAR_VOLUME,
    MIN_CLOSE_PRICE,
    MIN_PRICE_HISTORY_DAYS,
    get_current_week_start,
    get_prior_week_range,
    get_week_start,
)
from app.db import engine, fetch_dataframe, get_session
from app.market_features import (
    add_market_features_to_dataframe,
    calculate_ticker_correlation_with_spy,
    get_sector_performance,
)
from app.news_quality import calculate_time_decay_weight
from app.technical_indicators import calculate_all_indicators

logger = structlog.get_logger()

# Default lookback
DEFAULT_WEEKS_BACK = 8


# =============================================================================
# DATE BOUNDARY HELPERS
# =============================================================================


def get_feature_date_boundaries(week_start_monday: date) -> dict[str, date]:
    """
    Calculate all date boundaries for feature computation.

    For scoring week starting Monday Jan 6:
    - prior_friday = Jan 3 (end of prior completed week)
    - prior_monday = Dec 30 (start of prior completed week)
    - data_cutoff = Jan 5 (Sunday before week_start - latest data allowed)
    - four_weeks_prior = Dec 6 (for 4-week momentum)
    - twenty_days_prior = Dec 16 (for 20-day volume stats)

    Args:
        week_start_monday: Monday of the target prediction week

    Returns:
        Dict with all date boundaries
    """
    prior_monday, prior_friday = get_prior_week_range(week_start_monday)
    data_cutoff = week_start_monday - timedelta(days=1)  # Sunday
    four_weeks_prior = prior_friday - timedelta(weeks=4)
    twenty_days_prior = data_cutoff - timedelta(days=30)  # Extra buffer for 20 trading days

    return {
        "week_start_monday": week_start_monday,
        "prior_monday": prior_monday,
        "prior_friday": prior_friday,
        "data_cutoff": data_cutoff,
        "four_weeks_prior": four_weeks_prior,
        "twenty_days_prior": twenty_days_prior,
    }


def generate_week_starts(weeks_back: int) -> list[date]:
    """
    Generate list of week start Mondays going back N weeks from current week.

    Args:
        weeks_back: Number of weeks to go back

    Returns:
        List of Monday dates (oldest first)
    """
    current_monday = get_current_week_start()
    week_starts = []

    for i in range(weeks_back, 0, -1):
        week_monday = current_monday - timedelta(weeks=i)
        week_starts.append(week_monday)

    return week_starts


# =============================================================================
# NEWS FEATURES
# =============================================================================


def fetch_news_features(
    ticker: str,
    prior_monday: date,
    prior_friday: date,
) -> dict:
    """
    Compute news-derived features for a ticker from the prior completed week.

    Features computed:
    - news_count, pos_news_count, neg_news_count
    - avg_sentiment, sentiment_volatility
    - freshness_weighted_sentiment (weighted by day of week)
    - confidence_weighted_sentiment (weighted by FinBERT confidence)
    - forward_looking_count, high_uncertainty_count
    - Event type counts

    Args:
        ticker: Ticker symbol
        prior_monday: Start of prior week (Monday)
        prior_friday: End of prior week (Friday)

    Returns:
        Dict of news feature values
    """
    # Query enriched news for the prior week (including new FinBERT features and quality scores)
    query = """
        SELECT 
            r.ticker,
            r.published_at,
            EXTRACT(DOW FROM r.published_at) as day_of_week,
            e.sentiment_score,
            e.sentiment_confidence,
            e.uncertainty_score,
            e.is_forward_looking,
            e.event_type,
            e.quality_score,
            e.source_credibility_score,
            e.content_quality_score,
            e.ticker_relevance_score
        FROM fact_news_raw r
        JOIN fact_news_enriched e ON r.news_id = e.news_id
        WHERE r.ticker = :ticker
          AND r.published_at::date >= :start_date
          AND r.published_at::date <= :end_date
        ORDER BY r.published_at
    """

    df = fetch_dataframe(
        query,
        params={
            "ticker": ticker,
            "start_date": prior_monday,
            "end_date": prior_friday,
        },
    )

    # Initialize default values
    features = {
        "news_count": 0,
        "pos_news_count": 0,
        "neg_news_count": 0,
        "avg_sentiment": None,
        "sentiment_volatility": None,
        "freshness_weighted_sentiment": None,
        "confidence_weighted_sentiment": None,
        "quality_weighted_sentiment": None,  # NEW: Quality-weighted sentiment
        "time_decay_weighted_sentiment": None,  # NEW: Time-decay weighted sentiment
        "forward_looking_count": 0,
        "high_uncertainty_count": 0,
        "avg_confidence": None,
        "avg_quality_score": None,  # NEW: Average quality score
        "earnings_count": 0,
        "ma_count": 0,
        "guidance_count": 0,
        "fda_count": 0,
        "financing_count": 0,
        "contract_count": 0,
        "litigation_count": 0,
        "macro_count": 0,
        "other_count": 0,
    }

    if df.empty:
        return features

    # Basic counts
    features["news_count"] = len(df)
    features["pos_news_count"] = int((df["sentiment_score"] > 0.2).sum())
    features["neg_news_count"] = int((df["sentiment_score"] < -0.2).sum())
    
    # New feature counts
    if "is_forward_looking" in df.columns:
        features["forward_looking_count"] = int(df["is_forward_looking"].fillna(False).sum())
    if "uncertainty_score" in df.columns:
        features["high_uncertainty_count"] = int((df["uncertainty_score"].fillna(0) > 0.3).sum())

    # Sentiment statistics
    valid_sentiment = df["sentiment_score"].dropna()
    if len(valid_sentiment) > 0:
        features["avg_sentiment"] = float(valid_sentiment.mean())
        if len(valid_sentiment) > 1:
            features["sentiment_volatility"] = float(valid_sentiment.std())
    
    # Average confidence
    if "sentiment_confidence" in df.columns:
        valid_conf = df["sentiment_confidence"].dropna()
        if len(valid_conf) > 0:
            features["avg_confidence"] = float(valid_conf.mean())

    # Freshness-weighted sentiment (Mon=0.6, Tue=0.7, Wed=0.8, Thu=0.9, Fri=1.0)
    # PostgreSQL DOW: 0=Sunday, 1=Monday, ..., 5=Friday
    weight_map = {1: 0.6, 2: 0.7, 3: 0.8, 4: 0.9, 5: 1.0}
    df["freshness_weight"] = df["day_of_week"].map(weight_map).fillna(0.5)

    valid_weighted = df[df["sentiment_score"].notna() & (df["freshness_weight"] > 0)]
    if len(valid_weighted) > 0:
        weighted_sum = (valid_weighted["sentiment_score"] * valid_weighted["freshness_weight"]).sum()
        weight_sum = valid_weighted["freshness_weight"].sum()
        if weight_sum > 0:
            features["freshness_weighted_sentiment"] = float(weighted_sum / weight_sum)
    
    # Confidence-weighted sentiment (higher confidence = higher weight)
    # This is key: sentiment from articles where FinBERT is more confident matters more
    if "sentiment_confidence" in df.columns:
        valid_conf_sentiment = df[
            df["sentiment_score"].notna() & 
            df["sentiment_confidence"].notna() & 
            (df["sentiment_confidence"] > 0)
        ]
        if len(valid_conf_sentiment) > 0:
            conf_weighted_sum = (
                valid_conf_sentiment["sentiment_score"] * 
                valid_conf_sentiment["sentiment_confidence"]
            ).sum()
            conf_sum = valid_conf_sentiment["sentiment_confidence"].sum()
            if conf_sum > 0:
                features["confidence_weighted_sentiment"] = float(conf_weighted_sum / conf_sum)

    # Quality-weighted sentiment (NEW: higher quality = higher weight)
    # Combines quality_score with sentiment for better aggregation
    if "quality_score" in df.columns:
        valid_quality_sentiment = df[
            df["sentiment_score"].notna() & 
            df["quality_score"].notna() & 
            (df["quality_score"] > 0)
        ]
        if len(valid_quality_sentiment) > 0:
            quality_weighted_sum = (
                valid_quality_sentiment["sentiment_score"] * 
                valid_quality_sentiment["quality_score"]
            ).sum()
            quality_sum = valid_quality_sentiment["quality_score"].sum()
            if quality_sum > 0:
                features["quality_weighted_sentiment"] = float(quality_weighted_sum / quality_sum)

    # Time-decay weighted sentiment (NEW: more recent = higher weight)
    # Uses exponential decay: weight = 0.5 ^ (days_old / 2.0)
    # Reference date is the end of the prior week (prior_friday)
    if "published_at" in df.columns:
        valid_time_sentiment = df[df["sentiment_score"].notna()].copy()
        if len(valid_time_sentiment) > 0:
            # Calculate time decay weights
            valid_time_sentiment["time_decay_weight"] = valid_time_sentiment["published_at"].apply(
                lambda x: calculate_time_decay_weight(x, prior_friday, half_life_days=2.0)
            )
            
            # Weighted sentiment by time decay
            time_weighted_sum = (
                valid_time_sentiment["sentiment_score"] * 
                valid_time_sentiment["time_decay_weight"]
            ).sum()
            time_weight_sum = valid_time_sentiment["time_decay_weight"].sum()
            if time_weight_sum > 0:
                features["time_decay_weighted_sentiment"] = float(time_weighted_sum / time_weight_sum)

    # Average quality score (NEW)
    if "quality_score" in df.columns:
        valid_quality = df["quality_score"].dropna()
        if len(valid_quality) > 0:
            features["avg_quality_score"] = float(valid_quality.mean())

    # Event type counts
    event_map = {
        "earnings": "earnings_count",
        "m&a": "ma_count",
        "guidance": "guidance_count",
        "fda": "fda_count",
        "financing": "financing_count",
        "contract": "contract_count",
        "litigation": "litigation_count",
        "macro": "macro_count",
        "other": "other_count",
    }

    for event_type, col_name in event_map.items():
        features[col_name] = int((df["event_type"] == event_type).sum())

    return features


# =============================================================================
# PRICE FEATURES
# =============================================================================


def fetch_price_features(
    ticker: str,
    boundaries: dict[str, date],
) -> dict:
    """
    Compute price-derived features strictly point-in-time.

    Features computed:
    - prior_week_return: (Friday close - Monday close) / Monday close
    - prior_4w_momentum: (Friday close - close 4 weeks ago) / close 4 weeks ago
    - realized_vol_1w: std of daily returns over prior week
    - volume_zscore_20d: (last week avg vol - 20d avg) / 20d std
    - avg_dollar_vol_20d: average dollar volume over 20 days
    - last_close: most recent closing price

    Args:
        ticker: Ticker symbol
        boundaries: Date boundaries from get_feature_date_boundaries()

    Returns:
        Dict of price feature values
    """
    # Query all price data needed (from 4+ weeks prior to data cutoff)
    # Include high/low for technical indicators
    query = """
        SELECT 
            ticker,
            date,
            open,
            high,
            low,
            close,
            volume,
            dollar_volume
        FROM fact_price_daily
        WHERE ticker = :ticker
          AND date >= :start_date
          AND date <= :end_date
        ORDER BY date
    """

    df = fetch_dataframe(
        query,
        params={
            "ticker": ticker,
            "start_date": boundaries["twenty_days_prior"],
            "end_date": boundaries["data_cutoff"],
        },
    )

    # Initialize defaults
    features = {
        "prior_week_return": None,
        "prior_4w_momentum": None,
        "realized_vol_1w": None,
        "volume_zscore_20d": None,
        "avg_dollar_vol_20d": None,
        "last_close": None,
        "price_days": 0,
        # Technical indicators
        "rsi_14": None,
        "macd": None,
        "macd_signal": None,
        "macd_histogram": None,
        "bb_position": None,
        "price_vs_sma20": None,
        "price_vs_sma50": None,
        "atr_14": None,
        "stoch_k": None,
        "stoch_d": None,
    }

    if df.empty:
        return features

    # Convert date column
    df["date"] = pd.to_datetime(df["date"]).dt.date

    features["price_days"] = len(df)
    features["last_close"] = float(df["close"].iloc[-1])

    # Calculate technical indicators if we have enough data
    if len(df) >= 50:  # Need enough history for indicators
        try:
            indicators_df = calculate_all_indicators(df)
            last_row = indicators_df.iloc[-1]

            # Extract latest indicator values
            if pd.notna(last_row.get("rsi_14")):
                features["rsi_14"] = float(last_row["rsi_14"])
            if pd.notna(last_row.get("macd")):
                features["macd"] = float(last_row["macd"])
            if pd.notna(last_row.get("macd_signal")):
                features["macd_signal"] = float(last_row["macd_signal"])
            if pd.notna(last_row.get("macd_histogram")):
                features["macd_histogram"] = float(last_row["macd_histogram"])
            if pd.notna(last_row.get("bb_position")):
                features["bb_position"] = float(last_row["bb_position"])
            if pd.notna(last_row.get("price_vs_sma20")):
                features["price_vs_sma20"] = float(last_row["price_vs_sma20"])
            if pd.notna(last_row.get("price_vs_sma50")):
                features["price_vs_sma50"] = float(last_row["price_vs_sma50"])
            if pd.notna(last_row.get("atr_14")):
                features["atr_14"] = float(last_row["atr_14"])
            if pd.notna(last_row.get("stoch_k")):
                features["stoch_k"] = float(last_row["stoch_k"])
            if pd.notna(last_row.get("stoch_d")):
                features["stoch_d"] = float(last_row["stoch_d"])
        except Exception as e:
            logger.warning("technical_indicators_failed", ticker=ticker, error=str(e))

    # Prior week data (Monday to Friday of prior week)
    prior_week_df = df[
        (df["date"] >= boundaries["prior_monday"]) & (df["date"] <= boundaries["prior_friday"])
    ]

    if len(prior_week_df) >= 2:
        # Prior week return (first close to last close of the week)
        mon_close = prior_week_df["close"].iloc[0]
        fri_close = prior_week_df["close"].iloc[-1]
        if mon_close > 0:
            features["prior_week_return"] = float((fri_close - mon_close) / mon_close)

        # Realized volatility (std of daily returns)
        daily_returns = prior_week_df["close"].pct_change().dropna()
        if len(daily_returns) > 1:
            features["realized_vol_1w"] = float(daily_returns.std())

    # 4-week momentum
    four_week_data = df[df["date"] <= boundaries["four_weeks_prior"]]
    if len(four_week_data) > 0 and len(prior_week_df) > 0:
        close_4w_ago = four_week_data["close"].iloc[-1]
        fri_close = prior_week_df["close"].iloc[-1]
        if close_4w_ago > 0:
            features["prior_4w_momentum"] = float((fri_close - close_4w_ago) / close_4w_ago)

    # 20-day volume statistics
    last_20_df = df.tail(20)
    if len(last_20_df) >= MIN_PRICE_HISTORY_DAYS:
        avg_vol_20d = last_20_df["volume"].mean()
        std_vol_20d = last_20_df["volume"].std()
        avg_dollar_vol_20d = last_20_df["dollar_volume"].mean()

        features["avg_dollar_vol_20d"] = float(avg_dollar_vol_20d) if pd.notna(avg_dollar_vol_20d) else None

        # Last week's average volume vs 20-day stats
        last_5_vol = df.tail(5)["volume"].mean()
        if std_vol_20d > 0 and pd.notna(std_vol_20d):
            features["volume_zscore_20d"] = float((last_5_vol - avg_vol_20d) / std_vol_20d)

    return features


# =============================================================================
# NEXT WEEK RETURN (LABEL)
# =============================================================================


def fetch_next_week_return(
    ticker: str,
    week_start_monday: date,
) -> tuple[float | None, int | None]:
    """
    Compute next week return for training labels.

    Label = 1 if (Friday close - Monday open) / Monday open > 0, else 0

    Args:
        ticker: Ticker symbol
        week_start_monday: Monday of the prediction week (week to predict)

    Returns:
        Tuple of (next_week_return, label)
    """
    week_end_friday = week_start_monday + timedelta(days=4)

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
        params={
            "ticker": ticker,
            "start_date": week_start_monday,
            "end_date": week_end_friday,
        },
    )

    if df.empty or len(df) < 2:
        return None, None

    # Monday open and Friday close
    df["date"] = pd.to_datetime(df["date"]).dt.date
    mon_open = df["open"].iloc[0]
    fri_close = df["close"].iloc[-1]

    if mon_open <= 0:
        return None, None

    next_week_return = (fri_close - mon_open) / mon_open
    label = 1 if next_week_return > 0 else 0

    return float(next_week_return), label


# =============================================================================
# FILTERING
# =============================================================================


def get_filtered_tickers() -> list[str]:
    """
    Get list of tickers that pass industry/exclusion filters.

    Filters applied:
    - is_active = TRUE
    - is_excluded = FALSE
    - industry in ALLOWED_INDUSTRIES

    Returns:
        List of ticker symbols
    """
    # Build industry filter
    industry_list = "', '".join(ALLOWED_INDUSTRIES)

    query = f"""
        SELECT DISTINCT ticker
        FROM dim_ticker
        WHERE is_active = TRUE
          AND is_excluded = FALSE
          AND LOWER(industry) IN ('{industry_list}')
        ORDER BY ticker
    """

    df = fetch_dataframe(query)
    return df["ticker"].tolist() if not df.empty else []


def passes_liquidity_filter(
    last_close: float | None,
    avg_dollar_vol_20d: float | None,
    price_days: int,
) -> bool:
    """
    Check if ticker passes liquidity/price filters.

    Args:
        last_close: Most recent closing price
        avg_dollar_vol_20d: 20-day average dollar volume
        price_days: Number of price history days available

    Returns:
        True if passes all filters
    """
    if last_close is None or last_close <= MIN_CLOSE_PRICE:
        return False

    if avg_dollar_vol_20d is None or avg_dollar_vol_20d <= MIN_AVG_DOLLAR_VOLUME:
        return False

    if price_days < MIN_PRICE_HISTORY_DAYS:
        return False

    return True


# =============================================================================
# MAIN FEATURE BUILDING
# =============================================================================


def build_features_for_week(
    week_start_monday: date,
    compute_labels: bool = True,
) -> int:
    """
    Build features for all tickers for a single week.

    Args:
        week_start_monday: Monday of the target prediction week
        compute_labels: Whether to compute next_week_return/label (for training)

    Returns:
        Number of records upserted
    """
    boundaries = get_feature_date_boundaries(week_start_monday)

    logger.info(
        "building_features_for_week",
        week_start=str(week_start_monday),
        prior_week=f"{boundaries['prior_monday']} to {boundaries['prior_friday']}",
        data_cutoff=str(boundaries["data_cutoff"]),
    )

    # Get filtered tickers
    tickers = get_filtered_tickers()
    if not tickers:
        logger.warning("no_tickers_after_filter", week_start=str(week_start_monday))
        return 0

    logger.info("tickers_after_industry_filter", count=len(tickers))

    records = []
    skipped_liquidity = 0

    for ticker in tickers:
        # Compute price features
        price_features = fetch_price_features(ticker, boundaries)

        # Apply liquidity/price filters
        if not passes_liquidity_filter(
            price_features.get("last_close"),
            price_features.get("avg_dollar_vol_20d"),
            price_features.get("price_days", 0),
        ):
            skipped_liquidity += 1
            continue

        # Compute news features
        news_features = fetch_news_features(
            ticker,
            boundaries["prior_monday"],
            boundaries["prior_friday"],
        )

        # Compute label if requested
        next_week_return = None
        label = None
        if compute_labels:
            next_week_return, label = fetch_next_week_return(ticker, week_start_monday)

        # Get ticker metadata for market features
        ticker_metadata = fetch_dataframe(
            """
            SELECT ticker, sector, industry
            FROM dim_ticker
            WHERE ticker = :ticker
            """,
            {"ticker": ticker},
        )

        sector = ticker_metadata["sector"].iloc[0] if not ticker_metadata.empty else None

        # Calculate market/cross-asset features
        spy_correlation = calculate_ticker_correlation_with_spy(
            ticker, boundaries["data_cutoff"], boundaries["data_cutoff"]
        )

        sector_return = None
        if sector:
            sector_perf = get_sector_performance(
                sector,
                boundaries["prior_monday"] - timedelta(days=7),
                boundaries["prior_friday"],
            )
            sector_return = sector_perf.get("return")

        # Build record
        record = {
            "ticker": ticker,
            "week_start_monday": week_start_monday,
            # News features
            "news_count": news_features["news_count"],
            "pos_news_count": news_features["pos_news_count"],
            "neg_news_count": news_features["neg_news_count"],
            "avg_sentiment": news_features["avg_sentiment"],
            "sentiment_volatility": news_features["sentiment_volatility"],
            "freshness_weighted_sentiment": news_features["freshness_weighted_sentiment"],
            # FinBERT-enhanced features
            "confidence_weighted_sentiment": news_features.get("confidence_weighted_sentiment"),
            "avg_confidence": news_features.get("avg_confidence"),
            # Quality-weighted features (NEW)
            "quality_weighted_sentiment": news_features.get("quality_weighted_sentiment"),
            "time_decay_weighted_sentiment": news_features.get("time_decay_weighted_sentiment"),
            "avg_quality_score": news_features.get("avg_quality_score"),
            "forward_looking_count": news_features.get("forward_looking_count", 0),
            "high_uncertainty_count": news_features.get("high_uncertainty_count", 0),
            # Event counts
            "earnings_count": news_features["earnings_count"],
            "ma_count": news_features["ma_count"],
            "guidance_count": news_features["guidance_count"],
            "fda_count": news_features["fda_count"],
            "financing_count": news_features["financing_count"],
            "contract_count": news_features["contract_count"],
            "litigation_count": news_features["litigation_count"],
            "macro_count": news_features["macro_count"],
            "other_count": news_features["other_count"],
            # Price features
            "prior_week_return": price_features["prior_week_return"],
            "prior_4w_momentum": price_features["prior_4w_momentum"],
            "realized_vol_1w": price_features["realized_vol_1w"],
            "volume_zscore_20d": price_features["volume_zscore_20d"],
            "avg_dollar_vol_20d": price_features["avg_dollar_vol_20d"],
            "last_close": price_features["last_close"],
            # Technical indicators
            "rsi_14": price_features.get("rsi_14"),
            "macd": price_features.get("macd"),
            "macd_signal": price_features.get("macd_signal"),
            "macd_histogram": price_features.get("macd_histogram"),
            "bb_position": price_features.get("bb_position"),
            "price_vs_sma20": price_features.get("price_vs_sma20"),
            "price_vs_sma50": price_features.get("price_vs_sma50"),
            "atr_14": price_features.get("atr_14"),
            "stoch_k": price_features.get("stoch_k"),
            "stoch_d": price_features.get("stoch_d"),
            # Market/cross-asset features
            "spy_correlation": spy_correlation,
            "sector_return": sector_return,
            # Labels
            "next_week_return": next_week_return,
            "label": label,
        }

        records.append(record)

    logger.info(
        "features_computed",
        week_start=str(week_start_monday),
        tickers_passed=len(records),
        skipped_liquidity=skipped_liquidity,
    )

    if not records:
        return 0

    # Upsert to database
    upserted = upsert_features(records)
    return upserted


def upsert_features(records: list[dict]) -> int:
    """
    Upsert feature records into feat_ticker_week table.

    Args:
        records: List of feature dicts

    Returns:
        Number of records upserted
    """
    if not records:
        return 0

    with get_session() as session:
        stmt = text("""
            INSERT INTO feat_ticker_week (
                ticker, week_start_monday,
                news_count, pos_news_count, neg_news_count,
                avg_sentiment, sentiment_volatility, freshness_weighted_sentiment,
                confidence_weighted_sentiment, avg_confidence,
                quality_weighted_sentiment, time_decay_weighted_sentiment, avg_quality_score,
                forward_looking_count, high_uncertainty_count,
                earnings_count, ma_count, guidance_count, fda_count,
                financing_count, contract_count, litigation_count, macro_count, other_count,
                prior_week_return, prior_4w_momentum, realized_vol_1w,
                volume_zscore_20d, avg_dollar_vol_20d, last_close,
                rsi_14, macd, macd_signal, macd_histogram, bb_position,
                price_vs_sma20, price_vs_sma50, atr_14, stoch_k, stoch_d,
                spy_correlation, sector_return,
                next_week_return, label
            ) VALUES (
                :ticker, :week_start_monday,
                :news_count, :pos_news_count, :neg_news_count,
                :avg_sentiment, :sentiment_volatility, :freshness_weighted_sentiment,
                :confidence_weighted_sentiment, :avg_confidence,
                :quality_weighted_sentiment, :time_decay_weighted_sentiment, :avg_quality_score,
                :forward_looking_count, :high_uncertainty_count,
                :earnings_count, :ma_count, :guidance_count, :fda_count,
                :financing_count, :contract_count, :litigation_count, :macro_count, :other_count,
                :prior_week_return, :prior_4w_momentum, :realized_vol_1w,
                :volume_zscore_20d, :avg_dollar_vol_20d, :last_close,
                :rsi_14, :macd, :macd_signal, :macd_histogram, :bb_position,
                :price_vs_sma20, :price_vs_sma50, :atr_14, :stoch_k, :stoch_d,
                :spy_correlation, :sector_return,
                :next_week_return, :label
            )
            ON CONFLICT (ticker, week_start_monday) DO UPDATE SET
                news_count = EXCLUDED.news_count,
                pos_news_count = EXCLUDED.pos_news_count,
                neg_news_count = EXCLUDED.neg_news_count,
                avg_sentiment = EXCLUDED.avg_sentiment,
                sentiment_volatility = EXCLUDED.sentiment_volatility,
                freshness_weighted_sentiment = EXCLUDED.freshness_weighted_sentiment,
                confidence_weighted_sentiment = EXCLUDED.confidence_weighted_sentiment,
                avg_confidence = EXCLUDED.avg_confidence,
                quality_weighted_sentiment = EXCLUDED.quality_weighted_sentiment,
                time_decay_weighted_sentiment = EXCLUDED.time_decay_weighted_sentiment,
                avg_quality_score = EXCLUDED.avg_quality_score,
                forward_looking_count = EXCLUDED.forward_looking_count,
                high_uncertainty_count = EXCLUDED.high_uncertainty_count,
                earnings_count = EXCLUDED.earnings_count,
                ma_count = EXCLUDED.ma_count,
                guidance_count = EXCLUDED.guidance_count,
                fda_count = EXCLUDED.fda_count,
                financing_count = EXCLUDED.financing_count,
                contract_count = EXCLUDED.contract_count,
                litigation_count = EXCLUDED.litigation_count,
                macro_count = EXCLUDED.macro_count,
                other_count = EXCLUDED.other_count,
                prior_week_return = EXCLUDED.prior_week_return,
                prior_4w_momentum = EXCLUDED.prior_4w_momentum,
                realized_vol_1w = EXCLUDED.realized_vol_1w,
                volume_zscore_20d = EXCLUDED.volume_zscore_20d,
                avg_dollar_vol_20d = EXCLUDED.avg_dollar_vol_20d,
                last_close = EXCLUDED.last_close,
                rsi_14 = EXCLUDED.rsi_14,
                macd = EXCLUDED.macd,
                macd_signal = EXCLUDED.macd_signal,
                macd_histogram = EXCLUDED.macd_histogram,
                bb_position = EXCLUDED.bb_position,
                price_vs_sma20 = EXCLUDED.price_vs_sma20,
                price_vs_sma50 = EXCLUDED.price_vs_sma50,
                atr_14 = EXCLUDED.atr_14,
                stoch_k = EXCLUDED.stoch_k,
                stoch_d = EXCLUDED.stoch_d,
                spy_correlation = EXCLUDED.spy_correlation,
                sector_return = EXCLUDED.sector_return,
                next_week_return = EXCLUDED.next_week_return,
                label = EXCLUDED.label,
                updated_at = NOW()
        """)

        for record in records:
            session.execute(stmt, record)

    logger.info("features_upserted", count=len(records))
    return len(records)


def build_features(
    weeks_back: int = DEFAULT_WEEKS_BACK,
    compute_labels: bool = True,
) -> dict:
    """
    Build features for all weeks in the specified range.

    Args:
        weeks_back: Number of weeks to go back from current week
        compute_labels: Whether to compute training labels

    Returns:
        Dict with build statistics
    """
    week_starts = generate_week_starts(weeks_back)

    logger.info(
        "build_features_start",
        weeks_back=weeks_back,
        first_week=str(week_starts[0]) if week_starts else None,
        last_week=str(week_starts[-1]) if week_starts else None,
    )

    total_records = 0
    weeks_processed = 0

    for week_start in week_starts:
        try:
            records = build_features_for_week(week_start, compute_labels=compute_labels)
            total_records += records
            weeks_processed += 1
        except Exception as e:
            logger.error(
                "week_feature_build_failed",
                week_start=str(week_start),
                error=str(e),
            )

    stats = {
        "weeks_requested": len(week_starts),
        "weeks_processed": weeks_processed,
        "total_records": total_records,
        "first_week": str(week_starts[0]) if week_starts else None,
        "last_week": str(week_starts[-1]) if week_starts else None,
    }

    logger.info("build_features_complete", **stats)
    return stats


# =============================================================================
# CLI
# =============================================================================


def main() -> None:
    """CLI entry point for feature building."""
    parser = argparse.ArgumentParser(
        description="Build weekly aggregated features for ML model training"
    )
    parser.add_argument(
        "--weeks_back",
        type=int,
        default=DEFAULT_WEEKS_BACK,
        help=f"Number of weeks to go back (default: {DEFAULT_WEEKS_BACK})",
    )
    parser.add_argument(
        "--no_labels",
        action="store_true",
        help="Skip computing next_week_return/label (for scoring only)",
    )
    parser.add_argument(
        "--single_week",
        type=str,
        help="Build features for a single week (format: YYYY-MM-DD, must be a Monday)",
    )
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Show what would be done without making changes",
    )

    args = parser.parse_args()

    if args.single_week:
        # Parse and validate single week
        try:
            week_start = datetime.strptime(args.single_week, "%Y-%m-%d").date()
            if week_start.weekday() != 0:
                print(f"Error: {args.single_week} is not a Monday")
                return
        except ValueError:
            print(f"Error: Invalid date format: {args.single_week}")
            return

        if args.dry_run:
            boundaries = get_feature_date_boundaries(week_start)
            print(f"\n[DRY RUN] Would build features for week starting {week_start}")
            print(f"  Prior week: {boundaries['prior_monday']} to {boundaries['prior_friday']}")
            print(f"  Data cutoff: {boundaries['data_cutoff']}")
            print(f"  Compute labels: {not args.no_labels}")
            return

        records = build_features_for_week(week_start, compute_labels=not args.no_labels)
        print(f"\nFeatures built for {week_start}: {records} records")
        return

    # Build for multiple weeks
    if args.dry_run:
        week_starts = generate_week_starts(args.weeks_back)
        print(f"\n[DRY RUN] Would build features for {len(week_starts)} weeks")
        print(f"  Range: {week_starts[0]} to {week_starts[-1]}")
        print(f"  Compute labels: {not args.no_labels}")
        return

    stats = build_features(weeks_back=args.weeks_back, compute_labels=not args.no_labels)

    # Print summary
    print("\n" + "=" * 50)
    print("Feature Building Complete")
    print("=" * 50)
    print(f"  Weeks requested:    {stats['weeks_requested']}")
    print(f"  Weeks processed:    {stats['weeks_processed']}")
    print(f"  Total records:      {stats['total_records']}")
    print(f"  Date range:         {stats['first_week']} to {stats['last_week']}")


if __name__ == "__main__":
    main()
