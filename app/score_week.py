"""
Weekly scoring module for Trading Signals system.

Loads the trained model, scores all eligible tickers for the upcoming week,
calculates key drivers and risk flags, and saves results to fact_weekly_scores.
"""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import structlog
from sqlalchemy import text

from app.config import (
    ALLOWED_INDUSTRIES,
    ALLOWED_SECTORS,
    ARTIFACTS_DIR,
    EXCLUDED_COUNTRIES,
    EXCLUDED_KEYWORDS,
    HIGH_VOLATILITY_THRESHOLD,
    LONDON_TZ,
    LOW_LIQUIDITY_THRESHOLD,
    MIN_AVG_DOLLAR_VOLUME,
    MIN_CLOSE_PRICE,
    NEGATIVE_SENTIMENT_THRESHOLD,
    get_next_week_start,
    settings,
)
from app.db import fetch_dataframe, fetch_one, get_session

logger = structlog.get_logger()


def load_latest_model() -> tuple[object, dict]:
    """
    Load the latest active model from dim_model_version.

    Returns:
        Tuple of (model object, model metadata dict)

    Raises:
        ValueError: If no active model found
    """
    query = """
        SELECT 
            version_id,
            model_path,
            feature_columns,
            training_start_date,
            training_end_date,
            training_weeks,
            accuracy,
            f1_score
        FROM dim_model_version
        WHERE is_active = TRUE
        ORDER BY created_at DESC
        LIMIT 1
    """
    row = fetch_one(query)

    if not row:
        raise ValueError("No active model found in dim_model_version")

    model_path = Path(row["model_path"])

    # Handle relative paths
    if not model_path.is_absolute():
        model_path = ARTIFACTS_DIR / model_path

    if not model_path.exists():
        raise FileNotFoundError(f"Model file not found: {model_path}")

    model = joblib.load(model_path)

    metadata = {
        "version_id": row["version_id"],
        "model_path": str(model_path),
        "feature_columns": row["feature_columns"] or [],
        "accuracy": float(row["accuracy"]) if row["accuracy"] else None,
        "f1_score": float(row["f1_score"]) if row["f1_score"] else None,
    }

    logger.info(
        "model_loaded",
        version_id=metadata["version_id"],
        features=len(metadata["feature_columns"]),
        accuracy=metadata["accuracy"],
    )

    return model, metadata


def get_features_for_week(week_start: date) -> pd.DataFrame:
    """
    Fetch features for all tickers for a given week.

    Args:
        week_start: Monday of the week to score

    Returns:
        DataFrame with ticker and all feature columns
    """
    query = """
        SELECT 
            f.ticker,
            f.week_start_monday,
            f.news_count,
            f.pos_news_count,
            f.neg_news_count,
            f.avg_sentiment,
            f.sentiment_volatility,
            f.freshness_weighted_sentiment,
            f.earnings_count,
            f.ma_count,
            f.guidance_count,
            f.fda_count,
            f.financing_count,
            f.contract_count,
            f.litigation_count,
            f.macro_count,
            f.other_count,
            f.prior_week_return,
            f.prior_4w_momentum,
            f.realized_vol_1w,
            f.volume_zscore_20d,
            f.avg_dollar_vol_20d,
            f.last_close,
            t.name,
            t.sector,
            t.industry,
            t.country,
            t.is_excluded
        FROM feat_ticker_week f
        JOIN dim_ticker t ON f.ticker = t.ticker
        WHERE f.week_start_monday = :week_start
          AND t.is_active = TRUE
    """
    df = fetch_dataframe(query, {"week_start": week_start})
    logger.info("features_loaded", week_start=str(week_start), tickers=len(df))
    return df


def apply_filters(df: pd.DataFrame) -> pd.DataFrame:
    """
    Apply eligibility filters for scoring.

    Filters:
    - Minimum close price
    - Minimum dollar volume
    - Allowed industries/sectors
    - Excluded countries
    - Excluded keywords in name

    Args:
        df: DataFrame with features and ticker metadata

    Returns:
        Filtered DataFrame
    """
    initial_count = len(df)

    # Filter: is_excluded flag
    if "is_excluded" in df.columns:
        df = df[df["is_excluded"] != True]  # noqa: E712

    # Filter: Minimum close price
    if "last_close" in df.columns:
        df = df[df["last_close"] >= MIN_CLOSE_PRICE]

    # Filter: Minimum dollar volume
    if "avg_dollar_vol_20d" in df.columns:
        df = df[df["avg_dollar_vol_20d"] >= MIN_AVG_DOLLAR_VOLUME]

    # Filter: Industry/Sector (case-insensitive)
    if "industry" in df.columns and "sector" in df.columns:
        def check_industry(row):
            industry = (row.get("industry") or "").lower()
            sector = (row.get("sector") or "").lower()
            return industry in ALLOWED_INDUSTRIES or sector in ALLOWED_SECTORS

        mask = df.apply(check_industry, axis=1)
        df = df[mask]

    # Filter: Excluded countries
    if "country" in df.columns:
        df = df[~df["country"].str.lower().isin(EXCLUDED_COUNTRIES)]

    # Filter: Excluded keywords in name
    if "name" in df.columns:
        def has_excluded_keyword(name):
            if not name:
                return False
            name_lower = name.lower()
            return any(kw in name_lower for kw in EXCLUDED_KEYWORDS)

        df = df[~df["name"].apply(has_excluded_keyword)]

    logger.info(
        "filters_applied",
        before=initial_count,
        after=len(df),
        removed=initial_count - len(df),
    )

    return df


def calculate_key_drivers(
    model: object,
    feature_columns: list[str],
    feature_values: pd.Series,
    top_n: int = 3,
) -> list[dict]:
    """
    Calculate top contributing features for a prediction.

    Uses model coefficients (LogisticRegression) or feature importances (tree models).

    Args:
        model: Trained sklearn model
        feature_columns: List of feature names
        feature_values: Feature values for this ticker
        top_n: Number of top drivers to return

    Returns:
        List of dicts with feature name and contribution
    """
    try:
        # Get feature importances/coefficients
        if hasattr(model, "coef_"):
            # LogisticRegression - use coefficients
            coefficients = model.coef_[0]
        elif hasattr(model, "feature_importances_"):
            # Tree-based models
            coefficients = model.feature_importances_
        else:
            return []

        # Calculate contribution = coefficient * feature_value
        contributions = []
        for i, col in enumerate(feature_columns):
            if col in feature_values.index:
                val = feature_values[col]
                if pd.notna(val) and i < len(coefficients):
                    contribution = coefficients[i] * float(val)
                    contributions.append({
                        "feature": col,
                        "value": round(float(val), 4),
                        "contribution": round(contribution, 4),
                    })

        # Sort by absolute contribution descending
        contributions.sort(key=lambda x: abs(x["contribution"]), reverse=True)

        return contributions[:top_n]

    except Exception as e:
        logger.warning("key_drivers_calculation_failed", error=str(e))
        return []


def calculate_risk_flags(row: pd.Series) -> list[str]:
    """
    Calculate risk flags for a ticker.

    Flags:
    - HIGH_VOL: Realized volatility > threshold
    - LOW_LIQ: Dollar volume < threshold
    - NEG_SENTIMENT: Sentiment < threshold

    Args:
        row: Series with ticker features

    Returns:
        List of risk flag strings
    """
    flags = []

    # High volatility
    vol = row.get("realized_vol_1w")
    if pd.notna(vol) and float(vol) > HIGH_VOLATILITY_THRESHOLD:
        flags.append("HIGH_VOL")

    # Low liquidity
    liq = row.get("avg_dollar_vol_20d")
    if pd.notna(liq) and float(liq) < LOW_LIQUIDITY_THRESHOLD:
        flags.append("LOW_LIQ")

    # Negative sentiment
    sentiment = row.get("avg_sentiment")
    if pd.notna(sentiment) and float(sentiment) < NEGATIVE_SENTIMENT_THRESHOLD:
        flags.append("NEG_SENTIMENT")

    return flags


def score_tickers(
    df: pd.DataFrame,
    model: object,
    feature_columns: list[str],
) -> pd.DataFrame:
    """
    Score all tickers using the model.

    Args:
        df: DataFrame with features
        model: Trained sklearn model
        feature_columns: List of feature columns to use

    Returns:
        DataFrame with scores and rankings
    """
    if df.empty:
        logger.warning("score_tickers_empty_input")
        return pd.DataFrame()

    # Prepare feature matrix
    available_features = [c for c in feature_columns if c in df.columns]
    missing_features = set(feature_columns) - set(available_features)

    if missing_features:
        logger.warning("missing_features", features=list(missing_features))
        # Add missing features with default value 0 (for backward compatibility)
        for feat in missing_features:
            df[feat] = 0

    # Use all feature columns (now including defaults for missing ones)
    X = df[feature_columns].copy()

    # Fill NaN with 0 for scoring
    X = X.fillna(0)

    # Get probability scores
    if hasattr(model, "predict_proba"):
        probas = model.predict_proba(X)
        # Probability of class 1 (positive return)
        scores = probas[:, 1]
    else:
        # Fallback to decision function
        scores = model.decision_function(X)
        # Normalize to 0-1 range
        scores = (scores - scores.min()) / (scores.max() - scores.min() + 1e-10)

    # Add scores to dataframe
    df = df.copy()
    df["score"] = scores

    # Rank by score descending
    df["rank"] = df["score"].rank(ascending=False, method="min").astype(int)

    # Calculate key drivers and risk flags for each ticker
    key_drivers_list = []
    risk_flags_list = []

    for idx, row in df.iterrows():
        drivers = calculate_key_drivers(model, feature_columns, row, top_n=3)
        key_drivers_list.append(drivers)

        flags = calculate_risk_flags(row)
        risk_flags_list.append(flags)

    df["key_drivers"] = key_drivers_list
    df["risk_flags"] = risk_flags_list

    # Sort by rank
    df = df.sort_values("rank")

    logger.info("scoring_complete", tickers=len(df), top_score=df["score"].max())

    return df


def save_scores(
    df: pd.DataFrame,
    week_start: date,
    model_version: str,
) -> int:
    """
    Save scores to fact_weekly_scores table.

    Args:
        df: DataFrame with scores
        week_start: Monday of the scored week
        model_version: Model version ID

    Returns:
        Number of records saved
    """
    if df.empty:
        return 0

    with get_session() as session:
        # Delete existing scores for this week/model (for idempotency)
        session.execute(
            text("""
                DELETE FROM fact_weekly_scores
                WHERE week_start_monday = :week_start
                  AND model_version = :model_version
            """),
            {"week_start": week_start, "model_version": model_version},
        )

        # Insert new scores (with upsert for idempotency)
        stmt = text("""
            INSERT INTO fact_weekly_scores (
                ticker, week_start_monday, model_version,
                score, rank, key_drivers, risk_flags,
                avg_sentiment, prior_week_return, realized_vol_1w, avg_dollar_vol_20d
            ) VALUES (
                :ticker, :week_start, :model_version,
                :score, :rank, :key_drivers, :risk_flags,
                :avg_sentiment, :prior_week_return, :realized_vol_1w, :avg_dollar_vol_20d
            )
            ON CONFLICT (ticker, week_start_monday, model_version) DO UPDATE SET
                score = EXCLUDED.score,
                rank = EXCLUDED.rank,
                key_drivers = EXCLUDED.key_drivers,
                risk_flags = EXCLUDED.risk_flags,
                avg_sentiment = EXCLUDED.avg_sentiment,
                prior_week_return = EXCLUDED.prior_week_return,
                realized_vol_1w = EXCLUDED.realized_vol_1w,
                avg_dollar_vol_20d = EXCLUDED.avg_dollar_vol_20d,
                scored_at = NOW()
        """)

        for _, row in df.iterrows():
            session.execute(stmt, {
                "ticker": row["ticker"],
                "week_start": week_start,
                "model_version": model_version,
                "score": float(row["score"]),
                "rank": int(row["rank"]),
                "key_drivers": json.dumps(row.get("key_drivers", [])),
                "risk_flags": json.dumps(row.get("risk_flags", [])),
                "avg_sentiment": float(row["avg_sentiment"]) if pd.notna(row.get("avg_sentiment")) else None,
                "prior_week_return": float(row["prior_week_return"]) if pd.notna(row.get("prior_week_return")) else None,
                "realized_vol_1w": float(row["realized_vol_1w"]) if pd.notna(row.get("realized_vol_1w")) else None,
                "avg_dollar_vol_20d": float(row["avg_dollar_vol_20d"]) if pd.notna(row.get("avg_dollar_vol_20d")) else None,
            })

    logger.info("scores_saved", count=len(df), week_start=str(week_start))
    return len(df)


def score_week(
    week_start: date | None = None,
    top_n: int = 25,
    save: bool = True,
    min_sentiment: float | None = None,
) -> pd.DataFrame:
    """
    Score all eligible tickers for a given week.

    Args:
        week_start: Monday of week to score (default: next week)
        top_n: Number of top tickers to return
        save: Whether to save results to database
        min_sentiment: Optional minimum sentiment threshold (filters out stocks below this)

    Returns:
        DataFrame with top_n scored tickers
    """
    # Default to next week
    if week_start is None:
        week_start = get_next_week_start()

    logger.info(
        "score_week_start",
        week_start=str(week_start),
        top_n=top_n,
        min_sentiment=min_sentiment,
    )

    # Load model
    model, metadata = load_latest_model()
    feature_columns = metadata["feature_columns"]
    model_version = metadata["version_id"]

    # Get features
    df = get_features_for_week(week_start)

    if df.empty:
        logger.warning("no_features_for_week", week_start=str(week_start))
        return pd.DataFrame()

    # Apply filters
    df = apply_filters(df)

    # Apply sentiment filter if specified
    if min_sentiment is not None:
        initial_count = len(df)
        df = df[df["avg_sentiment"] >= min_sentiment]
        logger.info(
            "sentiment_filter_applied",
            min_sentiment=min_sentiment,
            before=initial_count,
            after=len(df),
            removed=initial_count - len(df),
        )

    if df.empty:
        logger.warning("no_tickers_after_filters", week_start=str(week_start))
        return pd.DataFrame()

    # Score tickers
    df = score_tickers(df, model, feature_columns)

    # Save to database
    if save:
        save_scores(df, week_start, model_version)

    # Return top_n
    result = df.head(top_n).copy()

    # Select output columns (include last_close for position sizing)
    output_cols = [
        "rank",
        "ticker",
        "name",
        "score",
        "avg_sentiment",
        "prior_week_return",
        "realized_vol_1w",
        "avg_dollar_vol_20d",
        "last_close",  # Required for position sizing
        "key_drivers",
        "risk_flags",
    ]
    available_output = [c for c in output_cols if c in result.columns]
    result = result[available_output]

    logger.info(
        "score_week_complete",
        week_start=str(week_start),
        scored=len(df),
        returned=len(result),
    )

    return result


def main() -> None:
    """CLI entry point for weekly scoring."""
    parser = argparse.ArgumentParser(
        description="Score tickers for the upcoming week and generate rankings"
    )
    parser.add_argument(
        "--top_n",
        type=int,
        default=settings.default_top_n,
        help=f"Number of top tickers to return (default: {settings.default_top_n})",
    )
    parser.add_argument(
        "--min_sentiment",
        type=float,
        default=None,
        help="Optional minimum sentiment threshold (e.g., -0.2 to filter negative sentiment)",
    )
    parser.add_argument(
        "--week_start",
        type=str,
        help="Week start date (YYYY-MM-DD, default: next Monday)",
    )
    parser.add_argument(
        "--no_save",
        action="store_true",
        help="Don't save results to database",
    )
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Show what would be done without making changes",
    )

    args = parser.parse_args()

    # Parse week start
    week_start = None
    if args.week_start:
        from app.utils import parse_date
        week_start = parse_date(args.week_start)

    if args.dry_run:
        target_week = week_start or get_next_week_start()
        print(f"\n[DRY RUN] Would score tickers for week starting {target_week}")
        print(f"  Top N: {args.top_n}")
        if args.min_sentiment is not None:
            print(f"  Min Sentiment: {args.min_sentiment}")
        print(f"  Save to DB: {not args.no_save}")
        return

    # Run scoring
    result = score_week(
        week_start=week_start,
        top_n=args.top_n,
        min_sentiment=args.min_sentiment,
        save=not args.no_save,
    )

    # Print results
    print("\n" + "=" * 70)
    print(f"Weekly Scores - Week Starting {week_start or get_next_week_start()}")
    print("=" * 70)

    if result.empty:
        print("No tickers scored. Check features and filters.")
    else:
        # Format for display
        display_df = result.copy()

        # Format numeric columns
        if "score" in display_df.columns:
            display_df["score"] = display_df["score"].apply(lambda x: f"{x:.3f}")
        if "avg_sentiment" in display_df.columns:
            display_df["avg_sentiment"] = display_df["avg_sentiment"].apply(
                lambda x: f"{x:.2f}" if pd.notna(x) else "-"
            )
        if "prior_week_return" in display_df.columns:
            display_df["prior_week_return"] = display_df["prior_week_return"].apply(
                lambda x: f"{x*100:.1f}%" if pd.notna(x) else "-"
            )
        if "risk_flags" in display_df.columns:
            display_df["risk_flags"] = display_df["risk_flags"].apply(
                lambda x: ",".join(x) if x else "-"
            )

        # Drop verbose columns for display
        if "key_drivers" in display_df.columns:
            display_df = display_df.drop(columns=["key_drivers"])
        if "avg_dollar_vol_20d" in display_df.columns:
            display_df = display_df.drop(columns=["avg_dollar_vol_20d"])
        if "realized_vol_1w" in display_df.columns:
            display_df = display_df.drop(columns=["realized_vol_1w"])

        print(display_df.to_string(index=False))
        print(f"\nTotal tickers in output: {len(result)}")


if __name__ == "__main__":
    main()
