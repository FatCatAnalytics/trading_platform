"""
Automated weekly review script.

Runs after week completion to:
1. Update trade exits
2. Analyze performance
3. Compare recommendations
4. Record trades in feedback system
5. Generate improvement suggestions
"""

import argparse
from datetime import date, timedelta

import structlog

from app.config import get_week_start
from app.analyze_week_performance import (
    compare_recommendations,
    generate_improvement_suggestions,
    print_comparison_report,
    record_historical_trades,
    score_recommendations,
)
from app.db import fetch_dataframe
from app.update_trade_exits import update_weekly_trade_exits
from app.utils import configure_logging

logger = structlog.get_logger()


def get_recommendations_for_week(week_start: date) -> tuple[list[str], list[str]]:
    """
    Get new and old model recommendations for a week.
    
    Args:
        week_start: Monday of the week
        
    Returns:
        Tuple of (new_tickers, old_tickers)
    """
    # Get active model version
    active_model_query = """
        SELECT version_id
        FROM dim_model_version
        WHERE is_active = TRUE
        LIMIT 1
    """
    active_model_row = fetch_dataframe(active_model_query)
    
    if active_model_row.empty:
        return [], []
    
    active_model = str(active_model_row.iloc[0]["version_id"])
    
    # Get new model recommendations (active model)
    new_scores = fetch_dataframe(
        """
        SELECT ticker, score, rank
        FROM fact_weekly_scores
        WHERE week_start_monday = :week_start
          AND model_version = :active_model
        ORDER BY rank ASC
        LIMIT 10
        """,
        {"week_start": week_start, "active_model": active_model},
    )
    
    # Get old model recommendations (previous model)
    old_scores = fetch_dataframe(
        """
        SELECT DISTINCT ON (ticker) ticker, score, rank, model_version
        FROM fact_weekly_scores
        WHERE week_start_monday = :week_start
          AND model_version != :active_model
        ORDER BY ticker, model_version DESC, rank ASC
        LIMIT 10
        """,
        {"week_start": week_start, "active_model": active_model},
    )
    
    new_tickers = new_scores["ticker"].tolist() if not new_scores.empty else []
    old_tickers = old_scores["ticker"].tolist() if not old_scores.empty else []
    
    return new_tickers, old_tickers


def run_weekly_review(
    week_start: date | None = None,
    record_trades: bool = True,
    strategy: str = "concentrated",
) -> dict:
    """
    Run complete weekly review.
    
    Args:
        week_start: Week to review (default: last completed week)
        record_trades: Whether to record trades in feedback system
        strategy: Strategy used ('conservative' or 'concentrated')
        
    Returns:
        Dict with review results
    """
    # Default to last completed week
    if week_start is None:
        today = date.today()
        current_week = get_week_start(today)
        week_start = current_week - timedelta(days=7)
    
    if week_start.weekday() != 0:
        return {"error": f"{week_start} is not a Monday"}
    
    friday = week_start + timedelta(days=4)
    
    # Check if week is complete
    if friday > date.today():
        return {"error": f"Week {week_start} not completed yet (Friday: {friday})"}
    
    logger.info("weekly_review_start", week_start=str(week_start))
    
    results = {
        "week_start": str(week_start),
        "friday": str(friday),
    }
    
    # Step 1: Update trade exits
    print("\n" + "=" * 80)
    print("STEP 1: Updating Trade Exits")
    print("=" * 80)
    exit_update = update_weekly_trade_exits(week_start)
    results["exit_update"] = exit_update
    
    if "error" in exit_update:
        print(f"✗ {exit_update['error']}")
    else:
        print(f"✓ Updated {exit_update.get('updated', 0)} trades")
        print(f"  Failed: {exit_update.get('failed', 0)}")
    
    # Step 2: Get recommendations
    print(f"\n" + "=" * 80)
    print("STEP 2: Getting Recommendations")
    print("=" * 80)
    new_tickers, old_tickers = get_recommendations_for_week(week_start)
    
    if not new_tickers:
        return {"error": "No new model recommendations found for this week"}
    
    print(f"New model: {', '.join(new_tickers)}")
    if old_tickers:
        print(f"Old model: {', '.join(old_tickers)}")
    else:
        print("Old model: No previous recommendations found")
    
    results["new_tickers"] = new_tickers
    results["old_tickers"] = old_tickers
    
    # Step 3: Compare performance
    print(f"\n" + "=" * 80)
    print("STEP 3: Comparing Performance")
    print("=" * 80)
    comparison = compare_recommendations(week_start, new_tickers, old_tickers)
    results["comparison"] = comparison
    
    if "error" in comparison:
        print(f"✗ {comparison['error']}")
        return results
    
    # Step 4: Score recommendations
    scoring = score_recommendations(comparison)
    results["scoring"] = scoring
    
    # Print comparison report
    print_comparison_report(comparison, scoring)
    
    # Step 5: Record trades
    if record_trades:
        print(f"\n" + "=" * 80)
        print("STEP 4: Recording Trades in Feedback System")
        print("=" * 80)
        record_result = record_historical_trades(
            week_start=week_start,
            recommendations=new_tickers,
            comparison=comparison,
            strategy=strategy,
        )
        results["trade_recording"] = record_result
        
        if "error" in record_result:
            print(f"✗ Error: {record_result['error']}")
        else:
            print(f"✓ Recorded: {record_result['recorded']} trades")
            print(f"  Skipped: {record_result['skipped']} (already exist)")
            if record_result.get("errors"):
                print(f"  Errors: {len(record_result['errors'])}")
    
    # Step 6: Generate suggestions
    print(f"\n" + "=" * 80)
    print("STEP 5: Generating Improvement Suggestions")
    print("=" * 80)
    suggestions = generate_improvement_suggestions(comparison, scoring)
    results["suggestions"] = suggestions
    
    if suggestions:
        for i, sug in enumerate(suggestions, 1):
            priority_icon = "🔴" if sug["priority"] == "high" else "🟡"
            print(f"\n{i}. {priority_icon} {sug['type'].upper()}: {sug['issue']}")
            print(f"   → {sug['suggestion']}")
            if "examples" in sug:
                print(f"   Examples: {', '.join([e['ticker'] for e in sug['examples']])}")
    else:
        print("✓ No major issues found - model performed well!")
    
    # Summary
    print(f"\n" + "=" * 80)
    print("WEEKLY REVIEW SUMMARY")
    print("=" * 80)
    print(f"Week: {week_start}")
    if "error" not in scoring:
        print(f"Score: {scoring.get('overall_score', 0):.1f}/100 (Grade: {scoring.get('grade', 'N/A')})")
        improvement = scoring.get("improvement", {})
        print(f"Return vs Old: {improvement.get('return_diff', 0):+.2f}%")
        print(f"Win Rate vs Old: {improvement.get('win_rate_diff', 0):+.1f}%")
    print(f"Trades Recorded: {record_result.get('recorded', 0) if record_trades else 'N/A'}")
    print(f"Suggestions: {len(suggestions)}")
    
    logger.info("weekly_review_complete", **{k: v for k, v in results.items() if k != "week_start"})
    
    return results


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Run automated weekly review and analysis"
    )
    parser.add_argument(
        "--week",
        type=str,
        help="Week to review (YYYY-MM-DD, Monday, default: last completed week)",
    )
    parser.add_argument(
        "--no_record",
        action="store_true",
        help="Don't record trades in feedback system",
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
    week_start = None
    if args.week:
        week_start = date.fromisoformat(args.week)
        if week_start.weekday() != 0:
            print(f"Error: {week_start} is not a Monday")
            return
    
    # Run review
    results = run_weekly_review(
        week_start=week_start,
        record_trades=not args.no_record,
        strategy=args.strategy,
    )
    
    if "error" in results:
        print(f"\n✗ Error: {results['error']}")


if __name__ == "__main__":
    main()
