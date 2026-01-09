"""
Model Learning and Comparison System.

Analyzes:
1. Model performance comparison across versions
2. Trade outcomes vs predictions
3. Feature importance evolution
4. Learning from mistakes
5. Suggestions for model improvement
"""

import argparse
from datetime import date, timedelta
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import text

from app.config import get_week_start
from app.db import fetch_dataframe, fetch_one, get_session
from app.utils import configure_logging

logger = structlog.get_logger()


def compare_models(
    start_date: date | None = None,
    end_date: date | None = None,
) -> dict[str, Any]:
    """
    Compare performance of different model versions.
    
    Args:
        start_date: Start date for comparison
        end_date: End date for comparison
        
    Returns:
        Dict with model comparison results
    """
    if end_date is None:
        end_date = date.today()
    if start_date is None:
        start_date = end_date - timedelta(days=90)  # Last 90 days
    
    # Get all model versions
    models_query = """
        SELECT 
            version_id,
            created_at,
            accuracy,
            precision_score,
            recall_score,
            f1_score,
            training_weeks,
            is_active,
            notes
        FROM dim_model_version
        WHERE created_at >= :start_date
        ORDER BY created_at DESC
    """
    
    models_df = fetch_dataframe(models_query, {"start_date": start_date})
    
    if models_df.empty:
        return {"error": "No models found in date range"}
    
    # Get trade performance by model
    trades_query = """
        SELECT 
            model_version,
            COUNT(*) as total_trades,
            COUNT(*) FILTER (WHERE exit_date IS NOT NULL) as completed_trades,
            COUNT(*) FILTER (WHERE is_winner = TRUE) as winning_trades,
            COUNT(*) FILTER (WHERE is_winner = FALSE) as losing_trades,
            AVG(pnl_pct) FILTER (WHERE exit_date IS NOT NULL) as avg_return,
            AVG(model_score) as avg_model_score,
            AVG(model_score) FILTER (WHERE is_winner = TRUE) as avg_winner_score,
            AVG(model_score) FILTER (WHERE is_winner = FALSE) as avg_loser_score,
            SUM(pnl) FILTER (WHERE exit_date IS NOT NULL) as total_pnl
        FROM fact_trade_executions
        WHERE week_start_monday >= :start_date
          AND week_start_monday <= :end_date
        GROUP BY model_version
    """
    
    trades_df = fetch_dataframe(trades_query, {"start_date": start_date, "end_date": end_date})
    
    # Merge model metadata with trade performance
    comparison = pd.merge(models_df, trades_df, left_on="version_id", right_on="model_version", how="left")
    
    # Calculate win rates
    comparison["win_rate"] = (
        comparison["winning_trades"] / comparison["completed_trades"] * 100
        if comparison["completed_trades"].sum() > 0
        else 0
    )
    
    return {
        "models": comparison.to_dict("records"),
        "summary": {
            "total_models": len(models_df),
            "active_models": int(models_df["is_active"].sum()),
            "total_trades": int(trades_df["total_trades"].sum()) if not trades_df.empty else 0,
        },
    }


def analyze_prediction_accuracy(
    model_version: str | None = None,
    weeks_back: int = 8,
) -> dict[str, Any]:
    """
    Analyze how accurate model predictions were vs actual outcomes.
    
    Args:
        model_version: Specific model version (default: active model)
        weeks_back: Number of weeks to analyze
        
    Returns:
        Dict with accuracy analysis
    """
    # Get active model if not specified
    if model_version is None:
        model_query = """
            SELECT version_id
            FROM dim_model_version
            WHERE is_active = TRUE
            LIMIT 1
        """
        model_row = fetch_one(model_query)
        if not model_row:
            return {"error": "No active model found"}
        model_version = model_row["version_id"]
    
    # Get date range
    end_date = date.today()
    start_date = end_date - timedelta(weeks=weeks_back)
    
    # Get trades with predictions and outcomes
    query = """
        SELECT 
            ticker,
            week_start_monday,
            model_score,
            predicted_positive,
            is_winner,
            pnl_pct,
            exit_date
        FROM fact_trade_executions
        WHERE model_version = :model_version
          AND week_start_monday >= :start_date
          AND exit_date IS NOT NULL
        ORDER BY week_start_monday DESC
    """
    
    trades_df = fetch_dataframe(query, {"model_version": model_version, "start_date": start_date})
    
    if trades_df.empty:
        return {"error": "No completed trades found"}
    
    # Calculate accuracy metrics
    correct_predictions = (trades_df["predicted_positive"] == trades_df["is_winner"]).sum()
    total_predictions = len(trades_df)
    accuracy = correct_predictions / total_predictions if total_predictions > 0 else 0
    
    # Analyze by score ranges
    trades_df["score_range"] = pd.cut(
        trades_df["model_score"],
        bins=[0, 0.5, 0.6, 0.7, 0.8, 1.0],
        labels=["<0.5", "0.5-0.6", "0.6-0.7", "0.7-0.8", "0.8+"],
    )
    
    score_analysis = trades_df.groupby("score_range").agg({
        "is_winner": ["count", "sum", "mean"],
        "pnl_pct": "mean",
    }).round(4)
    
    # False positives (predicted win but lost)
    false_positives = trades_df[
        (trades_df["predicted_positive"] == True) & (trades_df["is_winner"] == False)
    ]
    
    # False negatives (predicted loss but won)
    false_negatives = trades_df[
        (trades_df["predicted_positive"] == False) & (trades_df["is_winner"] == True)
    ]
    
    return {
        "model_version": model_version,
        "period": {"start": str(start_date), "end": str(end_date)},
        "overall_accuracy": float(accuracy),
        "total_trades": int(total_predictions),
        "correct_predictions": int(correct_predictions),
        "false_positives": len(false_positives),
        "false_negatives": len(false_negatives),
        "score_range_analysis": score_analysis.to_dict(),
        "false_positive_examples": false_positives.head(10).to_dict("records"),
        "false_negative_examples": false_negatives.head(10).to_dict("records"),
    }


def learn_from_mistakes(
    model_version: str | None = None,
    weeks_back: int = 8,
) -> dict[str, Any]:
    """
    Analyze what went wrong with losing trades to learn patterns.
    
    Args:
        model_version: Specific model version (default: active model)
        weeks_back: Number of weeks to analyze
        
    Returns:
        Dict with learning insights
    """
    # Get active model if not specified
    if model_version is None:
        model_query = """
            SELECT version_id
            FROM dim_model_version
            WHERE is_active = TRUE
            LIMIT 1
        """
        model_row = fetch_one(model_query)
        if not model_row:
            return {"error": "No active model found"}
        model_version = model_row["version_id"]
    
    # Get date range
    end_date = date.today()
    start_date = end_date - timedelta(weeks=weeks_back)
    
    # Get losing trades with their features at entry
    query = """
        SELECT 
            t.ticker,
            t.week_start_monday,
            t.model_score,
            t.pnl_pct,
            s.avg_sentiment,
            s.prior_week_return,
            s.realized_vol_1w,
            s.avg_dollar_vol_20d,
            s.risk_flags,
            s.key_drivers
        FROM fact_trade_executions t
        JOIN fact_weekly_scores s ON (
            t.ticker = s.ticker
            AND t.week_start_monday = s.week_start_monday
            AND t.model_version = s.model_version
        )
        WHERE t.model_version = :model_version
          AND t.week_start_monday >= :start_date
          AND t.exit_date IS NOT NULL
          AND t.is_winner = FALSE
        ORDER BY t.pnl_pct ASC
        LIMIT 50
    """
    
    losers_df = fetch_dataframe(query, {"model_version": model_version, "start_date": start_date})
    
    if losers_df.empty:
        return {"error": "No losing trades found"}
    
    # Analyze patterns in losing trades
    insights = {}
    
    # Check sentiment patterns
    if "avg_sentiment" in losers_df.columns:
        negative_sentiment_losers = losers_df[losers_df["avg_sentiment"] < -0.2]
        insights["negative_sentiment_losers"] = {
            "count": len(negative_sentiment_losers),
            "pct": len(negative_sentiment_losers) / len(losers_df) * 100,
            "avg_loss": float(negative_sentiment_losers["pnl_pct"].mean()) if len(negative_sentiment_losers) > 0 else 0,
        }
    
    # Check volatility patterns
    if "realized_vol_1w" in losers_df.columns:
        high_vol_losers = losers_df[losers_df["realized_vol_1w"] > 0.05]  # >5% weekly vol
        insights["high_volatility_losers"] = {
            "count": len(high_vol_losers),
            "pct": len(high_vol_losers) / len(losers_df) * 100,
            "avg_loss": float(high_vol_losers["pnl_pct"].mean()) if len(high_vol_losers) > 0 else 0,
        }
    
    # Check score patterns
    high_score_losers = losers_df[losers_df["model_score"] > 0.7]
    insights["high_score_losers"] = {
        "count": len(high_score_losers),
        "pct": len(high_score_losers) / len(losers_df) * 100,
        "avg_loss": float(high_score_losers["pnl_pct"].mean()) if len(high_score_losers) > 0 else 0,
        "examples": high_score_losers.head(5).to_dict("records"),
    }
    
    return {
        "model_version": model_version,
        "total_losing_trades": len(losers_df),
        "avg_loss": float(losers_df["pnl_pct"].mean()),
        "worst_trades": losers_df.head(10).to_dict("records"),
        "insights": insights,
    }


def generate_model_improvements(
    model_version: str | None = None,
) -> list[dict[str, Any]]:
    """
    Generate specific suggestions for model improvement based on trade outcomes.
    
    Args:
        model_version: Specific model version (default: active model)
        
    Returns:
        List of improvement suggestions
    """
    suggestions = []
    
    # Get prediction accuracy
    accuracy_analysis = analyze_prediction_accuracy(model_version, weeks_back=8)
    
    if "error" in accuracy_analysis:
        return suggestions
    
    # Suggestion 1: Threshold adjustment
    if accuracy_analysis["overall_accuracy"] < 0.55:
        suggestions.append({
            "type": "threshold",
            "priority": 9,
            "title": "Adjust Decision Threshold",
            "description": f"Model accuracy is {accuracy_analysis['overall_accuracy']*100:.1f}%. Consider adjusting threshold.",
            "current_value": "0.5",
            "suggested_value": "0.6-0.7",
            "rationale": f"False positives: {accuracy_analysis['false_positives']}, False negatives: {accuracy_analysis['false_negatives']}",
        })
    
    # Suggestion 2: Score range filtering
    if "score_range_analysis" in accuracy_analysis:
        score_analysis = accuracy_analysis["score_range_analysis"]
        # Check if low scores perform poorly
        if "<0.5" in score_analysis.get("is_winner", {}).get("mean", {}):
            low_score_win_rate = score_analysis["is_winner"]["mean"]["<0.5"]
            if low_score_win_rate < 0.4:
                suggestions.append({
                    "type": "filtering",
                    "priority": 7,
                    "title": "Filter Low-Score Stocks",
                    "description": f"Stocks with score <0.5 have only {low_score_win_rate*100:.1f}% win rate.",
                    "current_value": "No minimum score filter",
                    "suggested_value": "min_score = 0.5",
                    "rationale": "Low-scoring stocks underperform significantly",
                })
    
    # Get learning from mistakes
    mistakes = learn_from_mistakes(model_version, weeks_back=8)
    
    if "error" not in mistakes and "insights" in mistakes:
        insights = mistakes["insights"]
        
        # Suggestion 3: Sentiment filter
        if "negative_sentiment_losers" in insights:
            neg_sent = insights["negative_sentiment_losers"]
            if neg_sent["pct"] > 30:  # More than 30% of losers had negative sentiment
                suggestions.append({
                    "type": "filtering",
                    "priority": 8,
                    "title": "Add Sentiment Filter",
                    "description": f"{neg_sent['pct']:.1f}% of losing trades had negative sentiment.",
                    "current_value": "No sentiment filter",
                    "suggested_value": "min_sentiment = -0.2",
                    "rationale": f"Average loss for negative sentiment stocks: {neg_sent['avg_loss']*100:.2f}%",
                })
        
        # Suggestion 4: High volatility filter
        if "high_volatility_losers" in insights:
            high_vol = insights["high_volatility_losers"]
            if high_vol["pct"] > 40:  # More than 40% of losers had high volatility
                suggestions.append({
                    "type": "filtering",
                    "priority": 6,
                    "title": "Filter High Volatility Stocks",
                    "description": f"{high_vol['pct']:.1f}% of losing trades had high volatility (>5%).",
                    "current_value": "No volatility filter",
                    "suggested_value": "max_volatility = 0.05",
                    "rationale": f"High volatility stocks are risky",
                })
    
    return suggestions


def print_model_comparison(comparison: dict[str, Any]) -> None:
    """Print formatted model comparison."""
    if "error" in comparison:
        print(f"✗ {comparison['error']}")
        return
    
    print("\n" + "=" * 80)
    print("MODEL VERSION COMPARISON")
    print("=" * 80)
    
    summary = comparison["summary"]
    print(f"\nTotal Models: {summary['total_models']}")
    print(f"Active Models: {summary['active_models']}")
    print(f"Total Trades: {summary['total_trades']}")
    
    models = comparison["models"]
    if not models:
        print("\nNo model data available")
        return
    
    print(f"\n{'Model Version':<20} {'Created':<12} {'Trades':<8} {'Win Rate':<10} {'Avg Return':<12} {'Total P&L':<12}")
    print("-" * 80)
    
    for model in models:
        version = model.get("version_id", "N/A")[:18]
        created = str(model.get("created_at", ""))[:10] if model.get("created_at") else "N/A"
        trades = model.get("completed_trades", 0) or 0
        win_rate = f"{model.get('win_rate', 0):.1f}%" if model.get("win_rate") else "N/A"
        avg_return = f"{model.get('avg_return', 0)*100:+.2f}%" if model.get("avg_return") else "N/A"
        total_pnl = f"${model.get('total_pnl', 0):,.0f}" if model.get("total_pnl") else "N/A"
        
        active_mark = "✓" if model.get("is_active") else " "
        print(f"{active_mark} {version:<19} {created:<12} {trades:<8} {win_rate:<10} {avg_return:<12} {total_pnl:<12}")


def print_accuracy_analysis(analysis: dict[str, Any]) -> None:
    """Print formatted accuracy analysis."""
    if "error" in analysis:
        print(f"✗ {analysis['error']}")
        return
    
    print("\n" + "=" * 80)
    print("PREDICTION ACCURACY ANALYSIS")
    print("=" * 80)
    print(f"Model: {analysis['model_version']}")
    print(f"Period: {analysis['period']['start']} to {analysis['period']['end']}")
    print(f"\nOverall Accuracy: {analysis['overall_accuracy']*100:.1f}%")
    print(f"Total Trades: {analysis['total_trades']}")
    print(f"Correct Predictions: {analysis['correct_predictions']}")
    print(f"False Positives: {analysis['false_positives']}")
    print(f"False Negatives: {analysis['false_negatives']}")
    
    if "score_range_analysis" in analysis:
        print(f"\n📊 Performance by Score Range:")
        print(f"{'Range':<12} {'Trades':<8} {'Wins':<8} {'Win Rate':<10} {'Avg Return':<12}")
        print("-" * 60)
        # Format score range analysis
        for range_name, data in analysis["score_range_analysis"].items():
            if isinstance(data, dict) and "is_winner" in data:
                count = data["is_winner"].get("count", 0)
                wins = data["is_winner"].get("sum", 0)
                win_rate = data["is_winner"].get("mean", 0) * 100
                avg_return = data.get("pnl_pct", {}).get("mean", 0) * 100
                print(f"{range_name:<12} {count:<8} {wins:<8} {win_rate:<10.1f}% {avg_return:<12.2f}%")


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Analyze model performance and generate learning insights"
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Compare all model versions",
    )
    parser.add_argument(
        "--accuracy",
        action="store_true",
        help="Analyze prediction accuracy",
    )
    parser.add_argument(
        "--learn",
        action="store_true",
        help="Learn from mistakes (analyze losing trades)",
    )
    parser.add_argument(
        "--suggestions",
        action="store_true",
        help="Generate model improvement suggestions",
    )
    parser.add_argument(
        "--model",
        type=str,
        help="Specific model version to analyze",
    )
    parser.add_argument(
        "--weeks",
        type=int,
        default=8,
        help="Number of weeks to analyze (default: 8)",
    )
    
    args = parser.parse_args()
    
    configure_logging()
    
    # Default: run all analyses
    if not any([args.compare, args.accuracy, args.learn, args.suggestions]):
        args.compare = True
        args.accuracy = True
        args.learn = True
        args.suggestions = True
    
    if args.compare:
        print("\n" + "=" * 80)
        print("COMPARING MODEL VERSIONS")
        print("=" * 80)
        comparison = compare_models()
        print_model_comparison(comparison)
    
    if args.accuracy:
        analysis = analyze_prediction_accuracy(args.model, weeks_back=args.weeks)
        print_accuracy_analysis(analysis)
    
    if args.learn:
        print("\n" + "=" * 80)
        print("LEARNING FROM MISTAKES")
        print("=" * 80)
        mistakes = learn_from_mistakes(args.model, weeks_back=args.weeks)
        
        if "error" not in mistakes:
            print(f"\nModel: {mistakes['model_version']}")
            print(f"Total Losing Trades: {mistakes['total_losing_trades']}")
            print(f"Average Loss: {mistakes['avg_loss']*100:.2f}%")
            
            if "insights" in mistakes:
                insights = mistakes["insights"]
                print(f"\n🔍 Key Insights:")
                for insight_type, data in insights.items():
                    if isinstance(data, dict) and "pct" in data:
                        print(f"  {insight_type}: {data['pct']:.1f}% of losers ({data['count']} trades)")
    
    if args.suggestions:
        print("\n" + "=" * 80)
        print("MODEL IMPROVEMENT SUGGESTIONS")
        print("=" * 80)
        suggestions = generate_model_improvements(args.model)
        
        if not suggestions:
            print("\n✓ No major improvements needed at this time")
        else:
            for i, sug in enumerate(suggestions, 1):
                priority_icon = "🔴" if sug["priority"] >= 8 else "🟡"
                print(f"\n{i}. {priority_icon} {sug['title']} (Priority: {sug['priority']}/10)")
                print(f"   {sug['description']}")
                print(f"   Current: {sug['current_value']}")
                print(f"   Suggested: {sug['suggested_value']}")
                if sug.get("rationale"):
                    print(f"   Rationale: {sug['rationale']}")


if __name__ == "__main__":
    main()
