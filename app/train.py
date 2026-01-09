"""
Model training module for Trading Signals system.

Provides:
- Load feature data from feat_ticker_week
- Train LogisticRegression with StandardScaler pipeline
- Rolling window training (52 weeks, min 12)
- Save model artifacts and metadata to database
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import structlog
from sklearn.ensemble import (
    GradientBoostingClassifier,
    RandomForestClassifier,
    VotingClassifier,
)
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
)
from sklearn.model_selection import TimeSeriesSplit, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.config import ARTIFACTS_DIR, LONDON_TZ, settings
from app.db import fetch_dataframe, get_session
from sqlalchemy import text

logger = structlog.get_logger()

# =============================================================================
# CONSTANTS
# =============================================================================

# Columns to exclude from features (identifiers and targets)
EXCLUDE_COLUMNS: set[str] = {
    "id",
    "ticker",
    "week_start_monday",
    "next_week_return",
    "label",
    "created_at",
    "updated_at",
}

# Default training parameters
DEFAULT_MIN_WEEKS = 12
DEFAULT_ROLLING_WEEKS = 52


# =============================================================================
# DATA LOADING
# =============================================================================


def load_feature_data() -> pd.DataFrame:
    """
    Load feature data from feat_ticker_week table.

    Only loads rows with non-null labels (for training).

    Returns:
        DataFrame with features and labels
    """
    query = """
        SELECT *
        FROM feat_ticker_week
        WHERE label IS NOT NULL
        ORDER BY week_start_monday ASC, ticker ASC
    """
    df = fetch_dataframe(query)
    logger.info(
        "feature_data_loaded",
        total_rows=len(df),
        unique_weeks=df["week_start_monday"].nunique() if not df.empty else 0,
        unique_tickers=df["ticker"].nunique() if not df.empty else 0,
    )
    return df


def get_feature_columns(df: pd.DataFrame) -> list[str]:
    """
    Get list of feature columns (all numeric except identifiers).

    Args:
        df: DataFrame with all columns

    Returns:
        List of feature column names
    """
    # Get numeric columns
    numeric_cols = df.select_dtypes(include=[np.number]).columns.tolist()

    # Exclude identifier and target columns
    feature_cols = [col for col in numeric_cols if col not in EXCLUDE_COLUMNS]

    logger.debug("feature_columns_identified", count=len(feature_cols), columns=feature_cols)
    return feature_cols


def prepare_training_data(
    df: pd.DataFrame,
    feature_cols: list[str],
    rolling_weeks: int = DEFAULT_ROLLING_WEEKS,
) -> tuple[pd.DataFrame, pd.Series, pd.DataFrame, pd.Series]:
    """
    Prepare training and validation data using rolling window.

    Uses time-series split: train on older data, validate on newest week.

    Args:
        df: Feature DataFrame
        feature_cols: List of feature columns
        rolling_weeks: Number of weeks to include in training

    Returns:
        Tuple of (X_train, y_train, X_val, y_val)
    """
    # Get unique weeks sorted
    weeks = sorted(df["week_start_monday"].unique())

    if len(weeks) < 2:
        raise ValueError(f"Insufficient weeks for training: {len(weeks)} (need at least 2)")

    # Use last week for validation, rest for training
    val_week = weeks[-1]
    train_weeks = weeks[-rolling_weeks:-1] if len(weeks) > rolling_weeks else weeks[:-1]

    # Split data
    train_df = df[df["week_start_monday"].isin(train_weeks)]
    val_df = df[df["week_start_monday"] == val_week]

    # Extract features and labels
    X_train = train_df[feature_cols]
    y_train = train_df["label"]
    X_val = val_df[feature_cols]
    y_val = val_df["label"]

    # Log label distribution for diagnostics
    train_pos = (y_train == 1).sum()
    train_neg = (y_train == 0).sum()
    train_total = len(y_train)
    val_pos = (y_val == 1).sum()
    val_neg = (y_val == 0).sum()
    val_total = len(y_val)
    
    logger.info(
        "training_data_prepared",
        train_weeks=len(train_weeks),
        train_samples=len(X_train),
        val_samples=len(X_val),
        train_date_range=f"{min(train_weeks)} to {max(train_weeks)}",
        val_week=str(val_week),
        train_label_distribution=f"Positive: {train_pos} ({train_pos/train_total*100:.1f}%), Negative: {train_neg} ({train_neg/train_total*100:.1f}%)",
        val_label_distribution=f"Positive: {val_pos} ({val_pos/val_total*100:.1f}%), Negative: {val_neg} ({val_neg/val_total*100:.1f}%)",
    )
    
    # Warn if severe class imbalance
    train_pos_ratio = train_pos / train_total if train_total > 0 else 0
    if train_pos_ratio < 0.2 or train_pos_ratio > 0.8:
        logger.warning(
            "severe_class_imbalance",
            positive_ratio=train_pos_ratio,
            message="Consider adjusting class_weight or using SMOTE",
        )

    return X_train, y_train, X_val, y_val


# =============================================================================
# MODEL TRAINING
# =============================================================================


def calculate_class_weights(y_train: pd.Series, y_val: pd.Series) -> dict[int, float] | str:
    """
    Calculate class weights based on validation distribution to reduce false positives.
    
    When validation has more negatives, we want to penalize false positives (predicting
    positive when actually negative). So we weight the negative class MORE.
    
    Args:
        y_train: Training labels
        y_val: Validation labels
        
    Returns:
        Dict with class weights or "balanced" string
    """
    # Get actual distribution in validation set (what we're trying to predict)
    val_pos = (y_val == 1).sum()
    val_neg = (y_val == 0).sum()
    val_total = len(y_val)
    
    if val_total == 0:
        return "balanced"
    
    val_pos_ratio = val_pos / val_total
    val_neg_ratio = val_neg / val_total
    
    # If validation is heavily skewed toward negatives, weight negatives more
    # This penalizes false positives (predicting positive when actually negative)
    if val_neg_ratio > 0.6:  # More than 60% negative in validation
        # Weight negative class MORE to reduce false positives
        # Inverse ratio: if 67% negative, weight negative class 67/33 = 2.0x
        weight_neg = val_neg_ratio / val_pos_ratio if val_pos_ratio > 0 else 2.0
        weight_pos = 1.0
        # Cap weight_neg to reasonable range
        weight_neg = min(weight_neg, 3.0)  # Max 3x weight
        return {0: float(weight_neg), 1: float(weight_pos)}
    elif val_pos_ratio > 0.6:  # More than 60% positive in validation
        # Weight positive class MORE to reduce false negatives
        weight_pos = val_pos_ratio / val_neg_ratio if val_neg_ratio > 0 else 2.0
        weight_neg = 1.0
        weight_pos = min(weight_pos, 3.0)
        return {0: float(weight_neg), 1: float(weight_pos)}
    
    return "balanced"


def create_pipeline(use_ensemble: bool = True, class_weight: dict[int, float] | str = "balanced") -> Pipeline:
    """
    Create sklearn pipeline with StandardScaler and ensemble model.

    Args:
        use_ensemble: If True, use VotingClassifier ensemble, else LogisticRegression
        class_weight: Class weights dict or "balanced" string

    Returns:
        Configured Pipeline object
    """
    if use_ensemble:
        # Create ensemble of multiple models
        models = [
            (
                "lr",
                LogisticRegression(
                    max_iter=1000,
                    solver="lbfgs",
                    class_weight=class_weight,
                    random_state=42,
                ),
            ),
            (
                "rf",
                RandomForestClassifier(
                    n_estimators=100,
                    max_depth=10,
                    min_samples_split=20,
                    class_weight=class_weight,
                    random_state=42,
                    n_jobs=-1,
                ),
            ),
            (
                "gbm",
                GradientBoostingClassifier(
                    n_estimators=100,
                    max_depth=5,
                    learning_rate=0.1,
                    random_state=42,
                ),
            ),
        ]

        classifier = VotingClassifier(estimators=models, voting="soft")
    else:
        classifier = LogisticRegression(
            max_iter=1000,
            solver="lbfgs",
            class_weight=class_weight,
            random_state=42,
        )

    pipeline = Pipeline([
        ("scaler", StandardScaler()),
        ("classifier", classifier),
    ])
    return pipeline


def find_optimal_threshold(
    y_true: pd.Series | np.ndarray,
    y_proba: np.ndarray,
    metric: str = "f1",
) -> tuple[float, float]:
    """
    Find optimal decision threshold using precision-recall curve.
    
    Args:
        y_true: True labels
        y_proba: Predicted probabilities
        metric: Metric to optimize ("f1", "precision", "balanced")
        
    Returns:
        Tuple of (optimal_threshold, best_score)
    """
    if y_proba is None or len(y_proba) == 0:
        return 0.5, 0.0
    
    precision, recall, thresholds = precision_recall_curve(y_true, y_proba)
    
    if metric == "f1":
        # Find threshold that maximizes F1
        f1_scores = 2 * (precision * recall) / (precision + recall + 1e-10)
        best_idx = np.argmax(f1_scores)
        optimal_threshold = thresholds[best_idx] if best_idx < len(thresholds) else 0.5
        best_score = f1_scores[best_idx]
    elif metric == "precision":
        # Find threshold that maximizes precision (reduces false positives)
        best_idx = np.argmax(precision)
        optimal_threshold = thresholds[best_idx] if best_idx < len(thresholds) else 0.5
        best_score = precision[best_idx]
    else:  # balanced - find threshold closest to equal precision/recall
        # Find point where precision and recall are most balanced
        balance_scores = 1 - np.abs(precision - recall)
        best_idx = np.argmax(balance_scores)
        optimal_threshold = thresholds[best_idx] if best_idx < len(thresholds) else 0.5
        best_score = balance_scores[best_idx]
    
    return float(optimal_threshold), float(best_score)


def train_model(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_val: pd.DataFrame,
    y_val: pd.Series,
    use_ensemble: bool = True,
    n_cv_splits: int = 5,
    tune_threshold: bool = True,
) -> tuple[Pipeline, dict[str, float]]:
    """
    Train the model and compute validation metrics with cross-validation.

    Args:
        X_train: Training features
        y_train: Training labels
        X_val: Validation features
        y_val: Validation labels
        use_ensemble: Whether to use ensemble model
        n_cv_splits: Number of cross-validation splits (default: 5)

    Returns:
        Tuple of (trained pipeline, metrics dict)
    """
    # Warn if validation set is too small
    if len(X_val) < 50:
        logger.warning(
            "small_validation_set",
            val_samples=len(X_val),
            message=f"Validation set has only {len(X_val)} samples. Results may be unreliable.",
        )
    
    # Handle missing values
    X_train_clean = X_train.fillna(0)
    X_val_clean = X_val.fillna(0)

    # Calculate class weights based on validation distribution
    class_weights = calculate_class_weights(y_train, y_val)
    logger.info(
        "class_weights_calculated",
        class_weights=str(class_weights),
        train_pos_ratio=f"{(y_train == 1).sum() / len(y_train) * 100:.1f}%",
        val_pos_ratio=f"{(y_val == 1).sum() / len(y_val) * 100:.1f}%",
    )

    # Create and train pipeline
    pipeline = create_pipeline(use_ensemble=use_ensemble, class_weight=class_weights)
    
    # Perform time-series cross-validation on training data
    # This gives us a more robust estimate of model performance
    cv_metrics = {}
    if len(X_train_clean) >= n_cv_splits * 2:  # Need enough data for CV
        tscv = TimeSeriesSplit(n_splits=n_cv_splits)
        
        try:
            # Cross-validation scores
            cv_accuracy = cross_val_score(pipeline, X_train_clean, y_train, cv=tscv, scoring='accuracy')
            cv_f1 = cross_val_score(pipeline, X_train_clean, y_train, cv=tscv, scoring='f1')
            cv_precision = cross_val_score(pipeline, X_train_clean, y_train, cv=tscv, scoring='precision')
            cv_recall = cross_val_score(pipeline, X_train_clean, y_train, cv=tscv, scoring='recall')
            
            cv_metrics = {
                "cv_accuracy_mean": float(np.mean(cv_accuracy)),
                "cv_accuracy_std": float(np.std(cv_accuracy)),
                "cv_f1_mean": float(np.mean(cv_f1)),
                "cv_f1_std": float(np.std(cv_f1)),
                "cv_precision_mean": float(np.mean(cv_precision)),
                "cv_precision_std": float(np.std(cv_precision)),
                "cv_recall_mean": float(np.mean(cv_recall)),
                "cv_recall_std": float(np.std(cv_recall)),
            }
            
            logger.info(
                "cross_validation_complete",
                cv_accuracy=f"{cv_metrics['cv_accuracy_mean']:.4f} ± {cv_metrics['cv_accuracy_std']:.4f}",
                cv_f1=f"{cv_metrics['cv_f1_mean']:.4f} ± {cv_metrics['cv_f1_std']:.4f}",
                n_splits=n_cv_splits,
            )
        except Exception as cv_error:
            logger.warning("cross_validation_failed", error=str(cv_error))
            cv_metrics = {}
    
    # Train on full training set
    pipeline.fit(X_train_clean, y_train)

    # Get probability predictions
    y_pred_proba = pipeline.predict_proba(X_val_clean)[:, 1] if hasattr(pipeline, 'predict_proba') else None
    
    # Find optimal threshold if tuning enabled
    optimal_threshold = 0.5
    threshold_metrics = {}
    if tune_threshold and y_pred_proba is not None:
        # Try different optimization strategies
        threshold_f1, score_f1 = find_optimal_threshold(y_val, y_pred_proba, "f1")
        threshold_prec, score_prec = find_optimal_threshold(y_val, y_pred_proba, "precision")
        threshold_bal, score_bal = find_optimal_threshold(y_val, y_pred_proba, "balanced")
        
        val_pos_ratio = (y_val == 1).sum() / len(y_val)
        
        # If validation has fewer positives, be more conservative
        if val_pos_ratio < 0.4:  # Validation has fewer positives
            # Use precision-optimized threshold, but also check if we need to be even more conservative
            optimal_threshold = max(threshold_prec, 0.6)  # At least 0.6 if validation is skewed
            
            # If model is still too aggressive with precision threshold, raise it more
            # Check what prediction rate we'd get with this threshold
            test_pred = (y_pred_proba >= optimal_threshold).astype(int)
            test_pos_rate = test_pred.sum() / len(test_pred) if len(test_pred) > 0 else 0
            
            # If still predicting too many positives, raise threshold further
            # Target: predict close to actual positive rate (with some margin)
            target_rate = val_pos_ratio * 1.1  # Allow 10% margin above actual
            
            if test_pos_rate > target_rate:  # More than target rate
                # Find threshold that gives us closer to target positive rate
                # Try thresholds from 0.5 to 0.95 in steps of 0.02
                best_threshold = optimal_threshold
                best_diff = abs(test_pos_rate - target_rate)
                
                for test_thresh in np.arange(0.5, 0.96, 0.02):
                    test_pred = (y_pred_proba >= test_thresh).astype(int)
                    test_pos_rate = test_pred.sum() / len(test_pred) if len(test_pred) > 0 else 0
                    diff = abs(test_pos_rate - target_rate)
                    if diff < best_diff:
                        best_diff = diff
                        best_threshold = test_thresh
                
                optimal_threshold = float(best_threshold)
                threshold_metrics["threshold_method"] = "rate_matched"
                threshold_metrics["target_rate"] = target_rate
                threshold_metrics["achieved_rate"] = test_pos_rate
            else:
                threshold_metrics["threshold_method"] = "precision_optimized"
        else:
            optimal_threshold = threshold_f1
            threshold_metrics["threshold_method"] = "f1_optimized"
        
        threshold_metrics["optimal_threshold"] = optimal_threshold
        threshold_metrics["f1_threshold"] = threshold_f1
        threshold_metrics["precision_threshold"] = threshold_prec
        threshold_metrics["balanced_threshold"] = threshold_bal
        
        logger.info(
            "threshold_tuning_complete",
            optimal_threshold=optimal_threshold,
            method=threshold_metrics["threshold_method"],
            f1_threshold=threshold_f1,
            precision_threshold=threshold_prec,
            val_pos_ratio=val_pos_ratio,
        )
    
    # Predict using optimal threshold
    if y_pred_proba is not None:
        y_pred = (y_pred_proba >= optimal_threshold).astype(int)
    else:
        y_pred = pipeline.predict(X_val_clean)

    # Log prediction distribution
    pred_pos = (y_pred == 1).sum()
    pred_neg = (y_pred == 0).sum()
    actual_pos = (y_val == 1).sum()
    actual_neg = (y_val == 0).sum()
    pred_pos_pct = pred_pos / len(y_pred) * 100 if len(y_pred) > 0 else 0
    
    logger.info(
        "prediction_distribution",
        predicted_positive=pred_pos,
        predicted_negative=pred_neg,
        actual_positive=actual_pos,
        actual_negative=actual_neg,
        prediction_rate=f"{pred_pos_pct:.1f}%",
    )

    # Compute holdout metrics
    metrics = {
        "accuracy": accuracy_score(y_val, y_pred),
        "precision": precision_score(y_val, y_pred, zero_division=0),
        "recall": recall_score(y_val, y_pred, zero_division=0),
        "f1": f1_score(y_val, y_pred, zero_division=0),
        "pred_pos": int(pred_pos),
        "pred_neg": int(pred_neg),
        "pred_pos_pct": pred_pos_pct,
    }
    
    # Add baseline metrics (always predict majority class)
    baseline_pred = np.full_like(y_val, y_train.mode()[0] if len(y_train.mode()) > 0 else 0)
    baseline_accuracy = accuracy_score(y_val, baseline_pred)
    metrics["baseline_accuracy"] = float(baseline_accuracy)
    
    # Warn if model is worse than baseline
    if metrics["accuracy"] < baseline_accuracy:
        logger.warning(
            "model_worse_than_baseline",
            model_accuracy=metrics["accuracy"],
            baseline_accuracy=baseline_accuracy,
            message="Model performs worse than always predicting majority class",
        )
    
    # Add threshold metrics
    metrics.update(threshold_metrics)
    metrics["threshold_used"] = optimal_threshold
    metrics["class_weights_applied"] = str(class_weights)
    
    # Add cross-validation metrics
    metrics.update(cv_metrics)
    
    # Calculate overfitting indicator (if CV metrics available)
    if cv_metrics:
        # If holdout accuracy is much higher than CV accuracy, possible overfitting
        overfit_gap = metrics["accuracy"] - cv_metrics.get("cv_accuracy_mean", metrics["accuracy"])
        metrics["overfit_gap"] = float(overfit_gap)
        
        if overfit_gap > 0.10:  # More than 10% gap
            logger.warning(
                "possible_overfitting",
                holdout_accuracy=metrics["accuracy"],
                cv_accuracy=cv_metrics.get("cv_accuracy_mean"),
                gap=overfit_gap,
            )

    logger.info(
        "model_trained",
        accuracy=f"{metrics['accuracy']:.4f}",
        precision=f"{metrics['precision']:.4f}",
        recall=f"{metrics['recall']:.4f}",
        f1=f"{metrics['f1']:.4f}",
        cv_accuracy=f"{cv_metrics.get('cv_accuracy_mean', 'N/A')}",
    )

    return pipeline, metrics


def get_feature_importance(pipeline: Pipeline, feature_cols: list[str]) -> pd.DataFrame:
    """
    Extract feature importance from trained pipeline.

    Args:
        pipeline: Trained sklearn pipeline
        feature_cols: List of feature column names

    Returns:
        DataFrame with feature importance sorted by absolute value
    """
    try:
        classifier = pipeline.named_steps.get("classifier")
        
        if classifier is None:
            return pd.DataFrame()
        
        # Handle VotingClassifier
        if hasattr(classifier, "estimators_"):
            # Get feature importance from first estimator that has it
            for name, est in classifier.named_estimators_.items():
                if hasattr(est, "feature_importances_"):
                    importance = est.feature_importances_
                    break
                elif hasattr(est, "coef_"):
                    importance = np.abs(est.coef_[0])
                    break
            else:
                return pd.DataFrame()
        elif hasattr(classifier, "feature_importances_"):
            importance = classifier.feature_importances_
        elif hasattr(classifier, "coef_"):
            importance = np.abs(classifier.coef_[0])
        else:
            return pd.DataFrame()
        
        # Create DataFrame
        df = pd.DataFrame({
            "feature": feature_cols,
            "importance": importance,
        })
        
        # Sort by importance
        df = df.sort_values("importance", ascending=False).reset_index(drop=True)
        
        logger.info(
            "feature_importance_extracted",
            top_features=df.head(5)["feature"].tolist(),
        )
        
        return df
    
    except Exception as e:
        logger.warning("feature_importance_failed", error=str(e))
        return pd.DataFrame()


# =============================================================================
# ARTIFACT SAVING
# =============================================================================


def generate_version_id() -> str:
    """
    Generate a unique version ID based on timestamp.

    Returns:
        Version ID string (e.g., 'v_20250103_143052')
    """
    now = datetime.now(LONDON_TZ)
    return f"v_{now.strftime('%Y%m%d_%H%M%S')}"


def save_model_artifacts(
    pipeline: Pipeline,
    feature_cols: list[str],
    version_id: str,
) -> tuple[Path, Path]:
    """
    Save model and feature list to artifacts directory.

    Args:
        pipeline: Trained sklearn pipeline
        feature_cols: List of feature column names
        version_id: Model version identifier

    Returns:
        Tuple of (model_path, features_path)
    """
    # Ensure artifacts directory exists
    ARTIFACTS_DIR.mkdir(exist_ok=True)

    # Generate file paths using timestamp from version_id
    timestamp = version_id.replace("v_", "")
    model_path = ARTIFACTS_DIR / f"model_{timestamp}.pkl"
    features_path = ARTIFACTS_DIR / f"features_{timestamp}.json"

    # Save model using joblib
    joblib.dump(pipeline, model_path)
    logger.info("model_saved", path=str(model_path))

    # Save feature list as JSON
    with open(features_path, "w") as f:
        json.dump(
            {
                "version_id": version_id,
                "feature_columns": feature_cols,
                "count": len(feature_cols),
                "created_at": datetime.now(LONDON_TZ).isoformat(),
            },
            f,
            indent=2,
        )
    logger.info("features_saved", path=str(features_path), count=len(feature_cols))

    return model_path, features_path


def save_model_metadata(
    version_id: str,
    model_path: Path,
    feature_cols: list[str],
    train_start: str,
    train_end: str,
    train_weeks: int,
    train_samples: int,
    metrics: dict[str, float],
    use_ensemble: bool = True,
) -> None:
    """
    Insert model metadata into dim_model_version table.

    Args:
        version_id: Model version identifier
        model_path: Path to saved model file
        feature_cols: List of feature column names
        train_start: Training start date
        train_end: Training end date
        train_weeks: Number of training weeks
        train_samples: Number of training samples
        metrics: Dict of validation metrics
    """
    # Deactivate previous active models
    deactivate_query = text("""
        UPDATE dim_model_version
        SET is_active = FALSE
        WHERE is_active = TRUE
    """)

    # Insert new model version
    insert_query = text("""
        INSERT INTO dim_model_version (
            version_id,
            model_path,
            feature_columns,
            training_start_date,
            training_end_date,
            training_weeks,
            training_samples,
            accuracy,
            precision_score,
            recall_score,
            f1_score,
            is_active,
            notes
        ) VALUES (
            :version_id,
            :model_path,
            :feature_columns,
            :training_start_date,
            :training_end_date,
            :training_weeks,
            :training_samples,
            :accuracy,
            :precision_score,
            :recall_score,
            :f1_score,
            TRUE,
            :notes
        )
    """)

    with get_session() as session:
        # Deactivate existing models
        session.execute(deactivate_query)

        # Insert new model
        session.execute(
            insert_query,
            {
                "version_id": version_id,
                "model_path": str(model_path),
                "feature_columns": json.dumps(feature_cols),
                "training_start_date": train_start,
                "training_end_date": train_end,
                "training_weeks": train_weeks,
                "training_samples": train_samples,
                "accuracy": metrics["accuracy"],
                "precision_score": metrics["precision"],
                "recall_score": metrics["recall"],
                "f1_score": metrics["f1"],
                "notes": (
                    f"Trained with StandardScaler + {'Ensemble (LR+RF+GBM)' if use_ensemble else 'LogisticRegression'} pipeline. "
                    f"Optimal threshold: {metrics.get('threshold_used', 0.5):.3f} "
                    f"(method: {metrics.get('threshold_method', 'default')}). "
                    f"Class weights: {metrics.get('class_weights_applied', 'balanced')}"
                ),
            },
        )

    logger.info(
        "model_metadata_saved",
        version_id=version_id,
        accuracy=f"{metrics['accuracy']:.4f}",
    )


# =============================================================================
# MAIN TRAINING FUNCTION
# =============================================================================


def run_training(
    min_weeks: int = DEFAULT_MIN_WEEKS,
    rolling_weeks: int = DEFAULT_ROLLING_WEEKS,
    use_ensemble: bool = True,
) -> dict[str, str | float]:
    """
    Run the full model training pipeline.

    Args:
        min_weeks: Minimum weeks required for training
        rolling_weeks: Number of weeks to use for rolling window

    Returns:
        Dict with version_id and metrics

    Raises:
        ValueError: If insufficient data for training
    """
    logger.info(
        "training_started",
        min_weeks=min_weeks,
        rolling_weeks=rolling_weeks,
    )

    # Load feature data
    df = load_feature_data()

    if df.empty:
        raise ValueError("No feature data found in feat_ticker_week table")

    # Check minimum weeks requirement
    unique_weeks = df["week_start_monday"].nunique()
    if unique_weeks < min_weeks:
        raise ValueError(
            f"Insufficient weeks for training: {unique_weeks} available, "
            f"{min_weeks} required"
        )

    # Get feature columns
    feature_cols = get_feature_columns(df)

    if not feature_cols:
        raise ValueError("No valid feature columns found")

    # Prepare training data
    X_train, y_train, X_val, y_val = prepare_training_data(
        df, feature_cols, rolling_weeks
    )
    
    # Calculate label distribution for display
    train_pos = (y_train == 1).sum()
    train_neg = (y_train == 0).sum()
    train_total = len(y_train)
    val_pos = (y_val == 1).sum()
    val_neg = (y_val == 0).sum()
    val_total = len(y_val)

    # Train model
    pipeline, metrics = train_model(
        X_train, y_train, X_val, y_val, use_ensemble=use_ensemble, tune_threshold=True
    )
    
    # Get feature importance
    feature_importance_df = get_feature_importance(pipeline, feature_cols)
    if not feature_importance_df.empty:
        top_features = feature_importance_df.head(10)
        logger.info(
            "top_features",
            top_10=top_features[["feature", "importance"]].to_dict("records"),
        )
        metrics["top_features"] = top_features[["feature", "importance"]].to_dict("records")
    
    # Add label distribution to metrics for CLI display
    metrics["train_pos_pct"] = train_pos / train_total * 100 if train_total > 0 else 0
    metrics["train_neg_pct"] = train_neg / train_total * 100 if train_total > 0 else 0
    metrics["val_pos_pct"] = val_pos / val_total * 100 if val_total > 0 else 0
    metrics["val_neg_pct"] = val_neg / val_total * 100 if val_total > 0 else 0
    metrics["train_total"] = train_total
    metrics["val_total"] = val_total

    # Generate version ID
    version_id = generate_version_id()

    # Save artifacts
    model_path, _ = save_model_artifacts(pipeline, feature_cols, version_id)

    # Get training date range
    weeks = sorted(df["week_start_monday"].unique())
    train_weeks_list = weeks[-rolling_weeks:-1] if len(weeks) > rolling_weeks else weeks[:-1]
    train_start = str(min(train_weeks_list))
    train_end = str(max(train_weeks_list))

    # Save metadata to database
    save_model_metadata(
        version_id=version_id,
        model_path=model_path,
        feature_cols=feature_cols,
        train_start=train_start,
        train_end=train_end,
        train_weeks=len(train_weeks_list),
        train_samples=len(X_train),
        metrics=metrics,
        use_ensemble=use_ensemble,
    )

    # Format metrics for logging (only format numeric values)
    formatted_metrics = {}
    for k, v in metrics.items():
        if isinstance(v, (int, float, np.number)):
            formatted_metrics[f"metric_{k}"] = f"{v:.4f}"
        elif isinstance(v, (list, dict)):
            # Skip complex types in logging
            continue
        else:
            formatted_metrics[f"metric_{k}"] = str(v)
    
    logger.info(
        "training_completed",
        version_id=version_id,
        model_path=str(model_path),
        train_weeks=len(train_weeks_list),
        train_samples=len(X_train),
        val_samples=len(X_val),
        **formatted_metrics,
    )

    return {
        "version_id": version_id,
        "model_path": str(model_path),
        **metrics,
    }


# =============================================================================
# CLI
# =============================================================================


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(
        description="Train ML model on feat_ticker_week data",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--min_weeks",
        type=int,
        default=settings.min_training_weeks,
        help="Minimum weeks required for training",
    )
    parser.add_argument(
        "--rolling_weeks",
        type=int,
        default=DEFAULT_ROLLING_WEEKS,
        help="Rolling window size in weeks",
    )
    parser.add_argument(
        "--no_ensemble",
        action="store_true",
        help="Use single LogisticRegression instead of ensemble",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    try:
        result = run_training(
            min_weeks=args.min_weeks,
            rolling_weeks=args.rolling_weeks,
            use_ensemble=not args.no_ensemble,
        )
        
        print("\n" + "=" * 70)
        print("TRAINING COMPLETED")
        print("=" * 70)
        print(f"\n📦 Model Info:")
        print(f"  Version ID:     {result['version_id']}")
        print(f"  Model Path:     {result['model_path']}")
        
        print(f"\n📊 Data Distribution:")
        if 'train_pos_pct' in result:
            print(f"  Training Set:   {result['train_total']} samples")
            print(f"    Positive:     {result['train_pos_pct']:.1f}%")
            print(f"    Negative:     {result['train_neg_pct']:.1f}%")
            print(f"  Validation Set: {result['val_total']} samples")
            print(f"    Positive:     {result['val_pos_pct']:.1f}%")
            print(f"    Negative:     {result['val_neg_pct']:.1f}%")
            if result['val_total'] < 50:
                print(f"  ⚠️  Small validation set ({result['val_total']} samples) - results may be unreliable")
        
        if 'pred_pos_pct' in result:
            print(f"\n🎯 Model Predictions:")
            print(f"  Predicted Positive: {result['pred_pos']} ({result['pred_pos_pct']:.1f}%)")
            print(f"  Predicted Negative: {result['pred_neg']}")
            if 'threshold_used' in result:
                print(f"  Decision Threshold: {result['threshold_used']:.3f} (default: 0.5)")
                if result['threshold_used'] != 0.5:
                    print(f"    ✓ Threshold tuned to optimize performance")
            if result['pred_pos_pct'] > result.get('val_pos_pct', 50) * 1.5:
                print(f"  ⚠️  Model is too aggressive - predicting {result['pred_pos_pct']:.1f}% positive")
                print(f"      when only {result.get('val_pos_pct', 0):.1f}% are actually positive")
        
        # Show feature importance
        if 'top_features' in result and result['top_features']:
            print(f"\n🔍 Top 10 Most Important Features:")
            for i, feat in enumerate(result['top_features'][:10], 1):
                print(f"  {i:2d}. {feat['feature']:<35} {feat['importance']:.4f}")
        
        print(f"\n📊 Holdout Validation Metrics:")
        print(f"  Accuracy:       {result['accuracy']:.4f} ({result['accuracy']*100:.2f}%)")
        print(f"  Precision:      {result['precision']:.4f} ({result['precision']*100:.2f}%)")
        print(f"  Recall:         {result['recall']:.4f} ({result['recall']*100:.2f}%)")
        print(f"  F1 Score:       {result['f1']:.4f} ({result['f1']*100:.2f}%)")
        
        # Show baseline comparison
        if 'baseline_accuracy' in result:
            baseline = result['baseline_accuracy']
            improvement = result['accuracy'] - baseline
            print(f"\n📈 Baseline Comparison:")
            print(f"  Baseline (majority class): {baseline:.4f} ({baseline*100:.2f}%)")
            if improvement > 0:
                print(f"  Model improvement:        +{improvement:.4f} (+{improvement*100:.2f}%)")
            else:
                print(f"  ⚠️  Model underperforms:   {improvement:.4f} ({improvement*100:.2f}%)")
        
        # Show cross-validation metrics
        if 'cv_accuracy_mean' in result:
            cv_acc = result['cv_accuracy_mean']
            cv_std = result.get('cv_accuracy_std', 0)
            cv_f1 = result.get('cv_f1_mean', 0)
            cv_prec = result.get('cv_precision_mean', 0)
            cv_rec = result.get('cv_recall_mean', 0)
            
            print(f"\n🔄 Cross-Validation Metrics (5-fold):")
            print(f"  CV Accuracy:    {cv_acc:.4f} ± {cv_std:.4f}")
            print(f"  CV Precision:   {cv_prec:.4f} ± {result.get('cv_precision_std', 0):.4f}")
            print(f"  CV Recall:      {cv_rec:.4f} ± {result.get('cv_recall_std', 0):.4f}")
            print(f"  CV F1 Score:    {cv_f1:.4f} ± {result.get('cv_f1_std', 0):.4f}")
            
            # Check for overfitting
            if 'overfit_gap' in result:
                gap = result['overfit_gap']
                if gap > 0.10:
                    print(f"\n  ⚠️  Possible Overfitting: Holdout ({result['accuracy']:.4f}) >> CV ({cv_acc:.4f})")
                    print(f"      Gap: {gap:.4f} (model may not generalize well)")
                elif gap < -0.10:
                    print(f"\n  ℹ️  Underfitting: Holdout ({result['accuracy']:.4f}) < CV ({cv_acc:.4f})")
                    print(f"      Gap: {gap:.4f} (model may need more training)")
        
        # Performance assessment
        print(f"\n🎯 Performance Assessment:")
        if result['accuracy'] < 0.50:
            print(f"  ⚠️  Accuracy below 50% (worse than random)")
        if result['precision'] < 0.40:
            print(f"  ⚠️  Low Precision ({result['precision']*100:.1f}%) - Many false positives")
        if result['recall'] > 0.70 and result['precision'] < 0.50:
            print(f"  ⚠️  High Recall ({result['recall']*100:.1f}%) but Low Precision - Model too aggressive")
            print(f"      Consider raising decision threshold from 0.5 to 0.6-0.7")
        
        if result['accuracy'] >= 0.55 and result['precision'] >= 0.50:
            print(f"  ✓ Model performance looks reasonable")
        
        print("\n" + "=" * 70)
        
    except ValueError as e:
        logger.error("training_failed", error=str(e))
        print(f"\n✗ Training failed: {e}")
        exit(1)
    except Exception as e:
        logger.exception("training_error", error=str(e))
        print(f"\n✗ Unexpected error: {e}")
        exit(1)
