# Model Learning & Comparison System

## Overview

The database schema **fully supports** comparing models, tracking suggestions, weekend positions, and learning from outcomes to improve models. Here's what's available:

## Database Tables for Learning

### 1. **Model Version Tracking** (`dim_model_version`)
- Tracks all model versions with training metrics
- Stores accuracy, precision, recall, F1 scores
- Links to `fact_weekly_scores` and `fact_trade_executions`
- **Enables**: Comparing model performance over time

### 2. **Weekly Scores** (`fact_weekly_scores`)
- Stores predictions for each ticker/week/model combination
- Includes model version, score, rank, key drivers, risk flags
- **Enables**: Comparing what different models predicted for the same week

### 3. **Trade Executions** (`fact_trade_executions`)
- Records actual trades with entry/exit prices
- Links to model version that made the prediction
- Tracks P&L, win/loss, holding period
- **Enables**: Comparing predictions vs actual outcomes

### 4. **Strategy Suggestions** (`dim_strategy_suggestions`)
- Stores ML-generated improvement suggestions
- Tracks priority, confidence, applied status
- **Enables**: Learning from patterns and applying improvements

### 5. **Weekly Performance** (`fact_weekly_performance`)
- Aggregates portfolio performance per week
- Tracks win rate, returns, risk metrics
- **Enables**: Comparing strategy performance over time

## What You Can Do

### ✅ Compare Models

```bash
# Compare all model versions
python -m app.model_learning --compare

# Compare specific model
python -m app.model_learning --compare --model v_20260105_145739
```

**What it shows:**
- Training metrics (accuracy, F1, etc.)
- Real-world performance (win rate, avg return, total P&L)
- Trade counts per model
- Active vs inactive models

### ✅ Analyze Prediction Accuracy

```bash
# Analyze how accurate predictions were
python -m app.model_learning --accuracy

# Analyze last 4 weeks
python -m app.model_learning --accuracy --weeks 4
```

**What it shows:**
- Overall accuracy (% of correct predictions)
- False positives (predicted win but lost)
- False negatives (predicted loss but won)
- Performance by score range (e.g., 0.7-0.8 scores have 75% win rate)

### ✅ Learn from Mistakes

```bash
# Analyze losing trades to find patterns
python -m app.model_learning --learn
```

**What it shows:**
- Patterns in losing trades (negative sentiment, high volatility, etc.)
- Common features of failed predictions
- Examples of worst trades with their features

### ✅ Generate Improvement Suggestions

```bash
# Get actionable suggestions for model improvement
python -m app.model_learning --suggestions
```

**What it generates:**
- Threshold adjustments (e.g., "Raise threshold to 0.6")
- Filter recommendations (e.g., "Add sentiment filter")
- Feature importance insights
- Strategy adjustments

## Complete Learning Workflow

### Weekly Cycle

1. **Sunday**: Score week with model → Saved to `fact_weekly_scores`
2. **Monday-Friday**: Execute trades → Saved to `fact_trade_executions`
3. **Friday Evening**: Update exits → `update_trade_exits` script
4. **Saturday**: Run weekly review → `python -m app.weekly_review`
5. **Sunday**: Analyze & learn → `python -m app.model_learning`

### Model Improvement Cycle

1. **Train New Model** → Saved to `dim_model_version`
2. **Score Weeks** → Multiple models can score same week
3. **Compare Predictions** → See which model was right
4. **Analyze Outcomes** → Learn from mistakes
5. **Generate Suggestions** → Get improvement ideas
6. **Apply Improvements** → Update filters/thresholds
7. **Retrain** → New model with improvements

## Example Queries

### Compare Two Models on Same Week

```sql
-- Get predictions from two different models for same week
SELECT 
    s1.ticker,
    s1.model_version as model_v1,
    s1.score as score_v1,
    s2.model_version as model_v2,
    s2.score as score_v2,
    t.pnl_pct as actual_return
FROM fact_weekly_scores s1
JOIN fact_weekly_scores s2 ON (
    s1.ticker = s2.ticker 
    AND s1.week_start_monday = s2.week_start_monday
    AND s1.model_version != s2.model_version
)
LEFT JOIN fact_trade_executions t ON (
    t.ticker = s1.ticker
    AND t.week_start_monday = s1.week_start_monday
)
WHERE s1.week_start_monday = '2026-01-05'
ORDER BY s1.score DESC;
```

### Find High-Score Losers (Model Mistakes)

```sql
-- Stocks with high scores that lost money
SELECT 
    t.ticker,
    t.model_score,
    t.pnl_pct,
    s.avg_sentiment,
    s.risk_flags
FROM fact_trade_executions t
JOIN fact_weekly_scores s ON (
    t.ticker = s.ticker
    AND t.week_start_monday = s.week_start_monday
    AND t.model_version = s.model_version
)
WHERE t.model_score > 0.7
  AND t.is_winner = FALSE
  AND t.exit_date IS NOT NULL
ORDER BY t.model_score DESC;
```

### Model Performance Over Time

```sql
-- Compare model performance by week
SELECT 
    m.version_id,
    t.week_start_monday,
    COUNT(*) as trades,
    AVG(t.pnl_pct) as avg_return,
    SUM(CASE WHEN t.is_winner THEN 1 ELSE 0 END)::float / COUNT(*) as win_rate
FROM dim_model_version m
JOIN fact_trade_executions t ON m.version_id = t.model_version
WHERE t.exit_date IS NOT NULL
GROUP BY m.version_id, t.week_start_monday
ORDER BY t.week_start_monday DESC, m.version_id;
```

## Integration with Existing Tools

### Weekly Review Script
The `weekly_review.py` script already:
- ✅ Compares new vs old recommendations
- ✅ Records trades in feedback system
- ✅ Generates improvement suggestions

### Model Learning Script
The new `model_learning.py` script adds:
- ✅ Cross-model comparison
- ✅ Prediction accuracy analysis
- ✅ Pattern detection in mistakes
- ✅ Actionable improvement suggestions

## Next Steps

1. **Run weekly reviews** to track performance
2. **Use model learning** to identify patterns
3. **Apply suggestions** to improve filters/thresholds
4. **Retrain models** with new insights
5. **Compare new model** vs old model performance

## Summary

**YES**, the database fully supports:
- ✅ **Comparing models**: `dim_model_version` + `fact_weekly_scores` + `fact_trade_executions`
- ✅ **Suggestions**: `dim_strategy_suggestions` table exists
- ✅ **Weekend positions**: `fact_trade_executions` with `week_start_monday`
- ✅ **Learning**: All data needed to analyze patterns and improve models

The system is designed for continuous learning and improvement!
