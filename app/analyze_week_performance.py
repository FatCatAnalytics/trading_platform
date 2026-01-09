"""
Analyze weekly trading performance and compare recommendations.

Compares:
- New model recommendations vs old model recommendations
- Actual returns for all recommended stocks
- Model accuracy and improvement suggestions
"""

import argparse
from datetime import date, timedelta
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import text

from app.config import LONDON_TZ, get_week_start
from app.db import fetch_dataframe, fetch_one, get_session
from app.feedback_system import (
    analyze_performance,
    generate_suggestions,
    record_trade_execution,
    update_trade_exit,
)
from app.utils import configure_logging

logger = structlog.get_logger()


def get_week_performance(ticker: str, week_start: date) -> dict[str, Any] | None:
    """
    Get actual performance for a ticker during a week.
    
    Args:
        ticker: Stock ticker
        week_start: Monday of the week
        
    Returns:
        Dict with entry/exit prices and returns, or None if data unavailable
    """
    friday = week_start + timedelta(days=4)
    
    query = """
        SELECT date, open, close, high, low, volume
        FROM fact_price_daily
        WHERE ticker = :ticker
          AND date >= :week_start
          AND date <= :friday
        ORDER BY date
    """
    
    df = fetch_dataframe(query, {"ticker": ticker, "week_start": week_start, "friday": friday})
    
    if df.empty or len(df) < 2:
        return None
    
    # Get Monday open and Friday close
    monday_data = df[df["date"] == week_start]
    friday_data = df[df["date"] == friday]
    
    if monday_data.empty or friday_data.empty:
        # Use first and last available
        monday_data = df.iloc[0:1]
        friday_data = df.iloc[-1:]
    
    entry_price = float(monday_data["open"].iloc[0])
    exit_price = float(friday_data["close"].iloc[0])
    high_price = float(df["high"].max())
    low_price = float(df["low"].min())
    
    return_pct = (exit_price - entry_price) / entry_price
    max_gain_pct = (high_price - entry_price) / entry_price
    max_loss_pct = (low_price - entry_price) / entry_price
    
    return {
        "ticker": ticker,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "high_price": high_price,
        "low_price": low_price,
        "return_pct": return_pct,
        "max_gain_pct": max_gain_pct,
        "max_loss_pct": max_loss_pct,
        "is_winner": return_pct > 0,
    }


def compare_recommendations(
    week_start: date,
    new_recommendations: list[str],
    old_recommendations: list[str],
) -> dict[str, Any]:
    """
    Compare new vs old recommendations and calculate performance.
    
    Args:
        week_start: Monday of the week
        new_recommendations: List of tickers from new model
        old_recommendations: List of tickers from old model
        
    Returns:
        Dict with comparison results
    """
    all_tickers = list(set(new_recommendations + old_recommendations))
    
    results = []
    for ticker in all_tickers:
        perf = get_week_performance(ticker, week_start)
        if perf:
            perf["in_new_model"] = ticker in new_recommendations
            perf["in_old_model"] = ticker in old_recommendations
            
            # Get model scores if available
            score_query = """
                SELECT score, rank, model_version
                FROM fact_weekly_scores
                WHERE ticker = :ticker
                  AND week_start_monday = :week_start
                ORDER BY model_version DESC
                LIMIT 1
            """
            score_row = fetch_dataframe(
                score_query, {"ticker": ticker, "week_start": week_start}
            )
            
            if not score_row.empty:
                perf["model_score"] = float(score_row["score"].iloc[0])
                perf["rank"] = int(score_row["rank"].iloc[0])
                perf["model_version"] = score_row["model_version"].iloc[0]
            else:
                perf["model_score"] = None
                perf["rank"] = None
                perf["model_version"] = None
            
            results.append(perf)
    
    if not results:
        return {"error": "No performance data available for this week"}
    
    results_df = pd.DataFrame(results)
    
    # Calculate metrics
    new_only = results_df[results_df["in_new_model"] & ~results_df["in_old_model"]]
    old_only = results_df[results_df["in_old_model"] & ~results_df["in_new_model"]]
    both = results_df[results_df["in_new_model"] & results_df["in_old_model"]]
    
    def calc_metrics(df: pd.DataFrame) -> dict:
        if df.empty:
            return {
                "count": 0,
                "avg_return": 0.0,
                "win_rate": 0.0,
                "winners": 0,
                "losers": 0,
                "best": 0.0,
                "worst": 0.0,
            }
        
        winners = df[df["is_winner"]]
        return {
            "count": len(df),
            "avg_return": float(df["return_pct"].mean() * 100),
            "win_rate": float(len(winners) / len(df) * 100) if len(df) > 0 else 0.0,
            "winners": len(winners),
            "losers": len(df) - len(winners),
            "best": float(df["return_pct"].max() * 100) if len(df) > 0 else 0.0,
            "worst": float(df["return_pct"].min() * 100) if len(df) > 0 else 0.0,
        }
    
    return {
        "week_start": str(week_start),
        "new_only": calc_metrics(new_only),
        "old_only": calc_metrics(old_only),
        "both": calc_metrics(both),
        "all_stocks": results_df.to_dict("records"),
    }


def score_recommendations(comparison: dict[str, Any]) -> dict[str, Any]:
    """
    Score the quality of recommendations.
    
    Args:
        comparison: Output from compare_recommendations
        
    Returns:
        Dict with scores and grades
    """
    if "error" in comparison:
        return {"error": comparison["error"]}
    
    new_metrics = comparison["new_only"]
    old_metrics = comparison["old_only"]
    
    # Score components (0-100 each)
    scores = {}
    
    # 1. Average return score
    new_return = new_metrics["avg_return"]
    old_return = old_metrics["avg_return"]
    if new_return > old_return:
        scores["return"] = min(100, 50 + (new_return - old_return) * 10)
    else:
        scores["return"] = max(0, 50 + (new_return - old_return) * 10)
    
    # 2. Win rate score
    new_wr = new_metrics["win_rate"]
    old_wr = old_metrics["win_rate"]
    if new_wr > old_wr:
        scores["win_rate"] = min(100, 50 + (new_wr - old_wr) * 2)
    else:
        scores["win_rate"] = max(0, 50 + (new_wr - old_wr) * 2)
    
    # 3. Risk management (avoiding big losses)
    new_worst = abs(new_metrics["worst"])
    old_worst = abs(old_metrics["worst"])
    if new_worst < old_worst:
        scores["risk"] = min(100, 50 + (old_worst - new_worst) * 5)
    else:
        scores["risk"] = max(0, 50 - (new_worst - old_worst) * 5)
    
    # Overall score (weighted average)
    overall = (
        scores["return"] * 0.4 +
        scores["win_rate"] * 0.4 +
        scores["risk"] * 0.2
    )
    
    # Grade
    if overall >= 80:
        grade = "A"
    elif overall >= 70:
        grade = "B"
    elif overall >= 60:
        grade = "C"
    elif overall >= 50:
        grade = "D"
    else:
        grade = "F"
    
    return {
        "overall_score": float(overall),
        "grade": grade,
        "component_scores": scores,
        "new_metrics": new_metrics,
        "old_metrics": old_metrics,
        "improvement": {
            "return_diff": new_return - old_return,
            "win_rate_diff": new_wr - old_wr,
        },
    }


def generate_improvement_suggestions(
    comparison: dict[str, Any],
    scoring: dict[str, Any],
) -> list[dict[str, Any]]:
    """
    Generate specific improvement suggestions based on performance.
    
    Args:
        comparison: Output from compare_recommendations
        scoring: Output from score_recommendations
        
    Returns:
        List of improvement suggestions
    """
    suggestions = []
    
    if "error" in comparison or "error" in scoring:
        return suggestions
    
    new_metrics = scoring["new_metrics"]
    old_metrics = scoring["old_metrics"]
    improvement = scoring["improvement"]
    
    # Check if new model underperformed
    if improvement["return_diff"] < -2.0:  # More than 2% worse
        suggestions.append({
            "type": "performance",
            "priority": "high",
            "issue": f"New model underperformed by {improvement['return_diff']:.2f}%",
            "suggestion": "Consider reverting to previous model or adjusting threshold",
        })
    
    if new_metrics["win_rate"] < 40:
        suggestions.append({
            "type": "accuracy",
            "priority": "high",
            "issue": f"Low win rate: {new_metrics['win_rate']:.1f}%",
            "suggestion": "Increase decision threshold or add sentiment filter",
        })
    
    # Check for negative sentiment stocks that performed poorly
    all_stocks = comparison["all_stocks"]
    negative_sentiment_losers = []
    
    for stock in all_stocks:
        if stock.get("in_new_model") and not stock.get("is_winner"):
            # Check if it had negative sentiment
            sentiment_query = """
                SELECT avg_sentiment
                FROM fact_weekly_scores
                WHERE ticker = :ticker
                  AND week_start_monday = :week_start
                LIMIT 1
            """
            sentiment_row = fetch_dataframe(
                sentiment_query,
                {
                    "ticker": stock["ticker"],
                    "week_start": comparison["week_start"],
                },
            )
            
            if not sentiment_row.empty:
                sentiment = sentiment_row["avg_sentiment"].iloc[0]
                if sentiment and sentiment < -0.2:
                    negative_sentiment_losers.append({
                        "ticker": stock["ticker"],
                        "sentiment": float(sentiment),
                        "return": stock["return_pct"] * 100,
                    })
    
    if negative_sentiment_losers:
        suggestions.append({
            "type": "filtering",
            "priority": "medium",
            "issue": f"{len(negative_sentiment_losers)} negative sentiment stocks lost money",
            "suggestion": "Add sentiment filter: exclude stocks with avg_sentiment < -0.2",
            "examples": negative_sentiment_losers[:3],
        })
    
    # Check if high-scoring stocks underperformed
    high_score_losers = [
        s
        for s in all_stocks
        if s.get("in_new_model")
        and s.get("model_score")
        and s["model_score"] > 0.6
        and not s.get("is_winner")
    ]
    
    if high_score_losers:
        suggestions.append({
            "type": "model_quality",
            "priority": "medium",
            "issue": f"{len(high_score_losers)} high-scoring stocks (score > 0.6) lost money",
            "suggestion": "Review feature importance - model may be overfitting to training data",
            "examples": [
                {
                    "ticker": s["ticker"],
                    "score": s["model_score"],
                    "return": s["return_pct"] * 100,
                }
                for s in high_score_losers[:3]
            ],
        })
    
    return suggestions


def record_historical_trades(
    week_start: date,
    recommendations: list[str],
    comparison: dict[str, Any],
    strategy: str = "concentrated",
) -> dict[str, Any]:
    """
    Record historical trades from analysis results.
    
    Args:
        week_start: Monday of the week
        recommendations: List of tickers that were recommended
        comparison: Output from compare_recommendations
        strategy: Strategy used ('conservative' or 'concentrated')
        
    Returns:
        Dict with recording statistics
    """
    if "error" in comparison:
        return {"error": comparison["error"]}
    
    # Get active model version
    model_version_query = """
        SELECT version_id
        FROM dim_model_version
        WHERE is_active = TRUE
        LIMIT 1
    """
    model_version_row = fetch_one(model_version_query)
    if not model_version_row:
        return {"error": "No active model found"}
    
    model_version = str(model_version_row["version_id"])
    
    recorded = 0
    skipped = 0
    errors = []
    
    all_stocks = comparison["all_stocks"]
    monday = week_start
    friday = week_start + timedelta(days=4)
    
    for stock in all_stocks:
        ticker = stock["ticker"]
        
        # Only record if it was in recommendations
        if ticker not in recommendations:
            continue
        
        # Check if trade already exists
        existing_query = """
            SELECT id
            FROM fact_trade_executions
            WHERE ticker = :ticker
              AND week_start_monday = :week_start
        """
        existing = fetch_one(existing_query, {"ticker": ticker, "week_start": week_start})
        
        if existing:
            skipped += 1
            continue
        
        # Get entry price (Monday open)
        entry_price = stock.get("entry_price")
        exit_price = stock.get("exit_price")
        
        if not entry_price or not exit_price:
            errors.append(f"{ticker}: Missing price data")
            continue
        
        # Calculate shares (assume $10,000 position per stock)
        position_value = 10000.0
        shares = int(position_value / entry_price)
        
        # Get model score
        model_score = stock.get("model_score", 0.5)
        
        try:
            # Record entry
            trade_id = record_trade_execution(
                ticker=ticker,
                week_start=week_start,
                strategy=strategy,
                model_version=model_version,
                entry_date=monday,
                entry_price=entry_price,
                entry_order_id=f"HISTORICAL_{ticker}_{week_start}",
                shares=shares,
                position_value=position_value,
                model_score=model_score,
            )
            
            # Record exit
            update_trade_exit(
                trade_id=trade_id,
                exit_date=friday,
                exit_price=exit_price,
                exit_reason="friday_close",
            )
            
            recorded += 1
            logger.info(
                "historical_trade_recorded",
                ticker=ticker,
                week_start=str(week_start),
                trade_id=trade_id,
            )
        except Exception as e:
            errors.append(f"{ticker}: {str(e)}")
            logger.error("historical_trade_recording_failed", ticker=ticker, error=str(e))
    
    return {
        "recorded": recorded,
        "skipped": skipped,
        "errors": errors,
        "total": len([s for s in all_stocks if s["ticker"] in recommendations]),
    }


def print_comparison_report(comparison: dict[str, Any], scoring: dict[str, Any]) -> None:
    """Print formatted comparison report."""
    if "error" in comparison:
        print(f"\n✗ Error: {comparison['error']}")
        return
    
    print("\n" + "=" * 80)
    print("WEEKLY PERFORMANCE COMPARISON")
    print("=" * 80)
    print(f"Week: {comparison['week_start']}")
    
    print(f"\n📊 New Model Recommendations (Only):")
    new = comparison["new_only"]
    print(f"  Count:        {new['count']}")
    print(f"  Avg Return:   {new['avg_return']:+.2f}%")
    print(f"  Win Rate:     {new['win_rate']:.1f}% ({new['winners']}W / {new['losers']}L)")
    print(f"  Best:         {new['best']:+.2f}%")
    print(f"  Worst:        {new['worst']:+.2f}%")
    
    print(f"\n📊 Old Model Recommendations (Only):")
    old = comparison["old_only"]
    print(f"  Count:        {old['count']}")
    print(f"  Avg Return:   {old['avg_return']:+.2f}%")
    print(f"  Win Rate:     {old['win_rate']:.1f}% ({old['winners']}W / {old['losers']}L)")
    print(f"  Best:         {old['best']:+.2f}%")
    print(f"  Worst:        {old['worst']:+.2f}%")
    
    if "error" not in scoring:
        print(f"\n🎯 Recommendation Score: {scoring['overall_score']:.1f}/100 (Grade: {scoring['grade']})")
        print(f"  Return Score:    {scoring['component_scores']['return']:.1f}/100")
        print(f"  Win Rate Score:   {scoring['component_scores']['win_rate']:.1f}/100")
        print(f"  Risk Score:       {scoring['component_scores']['risk']:.1f}/100")
        
        improvement = scoring["improvement"]
        print(f"\n📈 Improvement vs Old Model:")
        print(f"  Return:      {improvement['return_diff']:+.2f}%")
        print(f"  Win Rate:    {improvement['win_rate_diff']:+.1f}%")
    
    print(f"\n📋 Individual Stock Performance:")
    print(f"{'Ticker':<8} {'New':<6} {'Old':<6} {'Score':<8} {'Return':<10} {'Status':<10}")
    print("-" * 80)
    
    for stock in comparison["all_stocks"]:
        new_mark = "✓" if stock["in_new_model"] else " "
        old_mark = "✓" if stock["in_old_model"] else " "
        score = f"{stock['model_score']:.3f}" if stock["model_score"] else "N/A"
        ret = f"{stock['return_pct']*100:+.2f}%"
        status = "WIN" if stock["is_winner"] else "LOSS"
        
        print(
            f"{stock['ticker']:<8} {new_mark:<6} {old_mark:<6} {score:<8} {ret:<10} {status:<10}"
        )


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Analyze weekly trading performance and compare recommendations"
    )
    parser.add_argument(
        "--week",
        type=str,
        help="Week to analyze (YYYY-MM-DD, Monday)",
    )
    parser.add_argument(
        "--new_tickers",
        type=str,
        nargs="+",
        help="Tickers recommended by new model (e.g., REGN NVO ALNY)",
    )
    parser.add_argument(
        "--old_tickers",
        type=str,
        nargs="+",
        help="Tickers recommended by old model (e.g., UTHR VRTX)",
    )
    parser.add_argument(
        "--record_trades",
        action="store_true",
        help="Record historical trades in feedback system",
    )
    parser.add_argument(
        "--strategy",
        type=str,
        default="concentrated",
        choices=["conservative", "concentrated"],
        help="Strategy used for trade recording (default: concentrated)",
    )
    
    args = parser.parse_args()
    
    configure_logging()
    
    # Parse week
    if args.week:
        week_start = date.fromisoformat(args.week)
    else:
        # Default to last completed week
        today = date.today()
        current_week = get_week_start(today)
        week_start = current_week - timedelta(days=7)
    
    if week_start.weekday() != 0:
        print(f"Error: {week_start} is not a Monday")
        return
    
    # Get recommendations if not provided
    if not args.new_tickers or not args.old_tickers:
        # Get from fact_weekly_scores
        new_scores = fetch_dataframe(
            """
            SELECT ticker, score, rank, model_version
            FROM fact_weekly_scores
            WHERE week_start_monday = :week_start
              AND model_version = (SELECT version_id FROM dim_model_version WHERE is_active = TRUE LIMIT 1)
            ORDER BY rank ASC
            LIMIT 10
            """,
            {"week_start": week_start},
        )
        
        old_scores = fetch_dataframe(
            """
            SELECT ticker, score, rank, model_version
            FROM fact_weekly_scores
            WHERE week_start_monday = :week_start
              AND model_version != (SELECT version_id FROM dim_model_version WHERE is_active = TRUE LIMIT 1)
            ORDER BY model_version DESC, rank ASC
            LIMIT 10
            """,
            {"week_start": week_start},
        )
        
        new_tickers = new_scores["ticker"].tolist() if not new_scores.empty else []
        old_tickers = old_scores["ticker"].tolist() if not old_scores.empty else []
    else:
        new_tickers = args.new_tickers
        old_tickers = args.old_tickers
    
    if not new_tickers:
        print("Error: No new model recommendations found")
        return
    if not old_tickers:
        print("Error: No old model recommendations found")
        return
    
    print(f"\nAnalyzing week {week_start}...")
    print(f"New model recommendations: {', '.join(new_tickers)}")
    print(f"Old model recommendations: {', '.join(old_tickers)}")
    
    # Compare recommendations
    comparison = compare_recommendations(week_start, new_tickers, old_tickers)
    
    # Score recommendations
    scoring = score_recommendations(comparison)
    
    # Generate suggestions
    suggestions = generate_improvement_suggestions(comparison, scoring)
    
    # Print report
    print_comparison_report(comparison, scoring)
    
    # Record trades if requested
    if args.record_trades and "error" not in comparison:
        print(f"\n📝 Recording Historical Trades...")
        print("=" * 80)
        record_result = record_historical_trades(
            week_start=week_start,
            recommendations=new_tickers,
            comparison=comparison,
            strategy=args.strategy,
        )
        
        if "error" in record_result:
            print(f"✗ Error: {record_result['error']}")
        else:
            print(f"✓ Recorded: {record_result['recorded']} trades")
            print(f"  Skipped: {record_result['skipped']} (already exist)")
            if record_result['errors']:
                print(f"  Errors: {len(record_result['errors'])}")
                for err in record_result['errors'][:3]:
                    print(f"    - {err}")
    
    # Print suggestions
    if suggestions:
        print(f"\n💡 Improvement Suggestions:")
        print("=" * 80)
        for i, sug in enumerate(suggestions, 1):
            priority_icon = "🔴" if sug["priority"] == "high" else "🟡"
            print(f"\n{i}. {priority_icon} {sug['type'].upper()}: {sug['issue']}")
            print(f"   → {sug['suggestion']}")
            if "examples" in sug:
                print(f"   Examples: {', '.join([e['ticker'] for e in sug['examples']])}")
    else:
        print(f"\n✓ No major issues found - model performed well!")
    
    # Save to feedback system and generate suggestions
    if "error" not in comparison:
        logger.info(
            "week_analysis_complete",
            week_start=str(week_start),
            overall_score=scoring.get("overall_score", 0),
            grade=scoring.get("grade", "N/A"),
        )
        
        # Generate and save improvement suggestions
        try:
            feedback_suggestions = generate_suggestions()
            if feedback_suggestions:
                print(f"\n📝 Feedback System Suggestions:")
                print("=" * 80)
                for sug in feedback_suggestions[:5]:  # Top 5
                    print(f"  • {sug.get('title', 'N/A')}: {sug.get('description', 'N/A')}")
        except Exception as e:
            logger.warning("feedback_suggestions_failed", error=str(e))


if __name__ == "__main__":
    main()
