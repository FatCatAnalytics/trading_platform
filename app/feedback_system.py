"""
Feedback system for tracking trade outcomes and improving trading strategy.

Tracks:
- Executed trades (entry/exit, P&L)
- Performance metrics (win rate, avg win/loss)
- Strategy comparison
- Improvement suggestions
"""

import argparse
from datetime import date, datetime, timedelta
from typing import Any, Optional

import pandas as pd
import structlog
from sqlalchemy import text

from app.config import LONDON_TZ, get_week_start
from app.db import fetch_dataframe, fetch_one, get_session
from app.utils import configure_logging

logger = structlog.get_logger()


def record_trade_execution(
    ticker: str,
    week_start: date,
    strategy: str,
    model_version: str,
    entry_date: date,
    entry_price: float,
    entry_order_id: str,
    shares: int,
    position_value: float,
    model_score: float,
    stop_loss_pct: Optional[float] = None,
    stop_loss_price: Optional[float] = None,
    trailing_stop_pct: Optional[float] = None,
) -> int:
    """
    Record a trade execution in the database.
    
    Args:
        ticker: Stock ticker
        week_start: Week start Monday
        strategy: 'conservative' or 'concentrated'
        model_version: Model version used
        entry_date: Entry date
        entry_price: Entry price
        entry_order_id: Alpaca order ID
        shares: Number of shares
        position_value: Position value in dollars
        model_score: Model score at entry
        stop_loss_pct: Stop loss percentage
        stop_loss_price: Stop loss price
        trailing_stop_pct: Trailing stop percentage
        
    Returns:
        Trade execution ID
    """
    query = """
        INSERT INTO fact_trade_executions (
            ticker, week_start_monday, strategy, model_version,
            entry_date, entry_price, entry_order_id, shares, position_value,
            model_score, predicted_positive,
            stop_loss_pct, stop_loss_price, trailing_stop_pct
        )
        VALUES (
            :ticker, :week_start, :strategy, :model_version,
            :entry_date, :entry_price, :entry_order_id, :shares, :position_value,
            :model_score, :predicted_positive,
            :stop_loss_pct, :stop_loss_price, :trailing_stop_pct
        )
        RETURNING id
    """
    
    predicted_positive = model_score > 0.5
    
    with get_session() as session:
        result = session.execute(
            text(query),
            {
                "ticker": ticker,
                "week_start": week_start,
                "strategy": strategy,
                "model_version": model_version,
                "entry_date": entry_date,
                "entry_price": entry_price,
                "entry_order_id": entry_order_id,
                "shares": shares,
                "position_value": position_value,
                "model_score": model_score,
                "predicted_positive": predicted_positive,
                "stop_loss_pct": stop_loss_pct,
                "stop_loss_price": stop_loss_price,
                "trailing_stop_pct": trailing_stop_pct,
            }
        )
        session.commit()
        trade_id = result.scalar()
        
        logger.info(
            "trade_recorded",
            trade_id=trade_id,
            ticker=ticker,
            week_start=str(week_start),
            strategy=strategy,
        )
        
        return trade_id


def update_trade_exit(
    trade_id: int,
    exit_date: date,
    exit_price: float,
    exit_order_id: Optional[str] = None,
    exit_reason: str = "friday_close",
    stop_loss_triggered: bool = False,
    trailing_stop_triggered: bool = False,
) -> None:
    """
    Update trade with exit information and calculate P&L.
    
    Args:
        trade_id: Trade execution ID
        exit_date: Exit date
        exit_price: Exit price
        exit_order_id: Alpaca order ID (if applicable)
        exit_reason: 'friday_close', 'stop_loss', 'trailing_stop', 'manual'
        stop_loss_triggered: Whether stop loss was triggered
        trailing_stop_triggered: Whether trailing stop was triggered
    """
    # Get entry details
    query_entry = """
        SELECT entry_price, shares, position_value
        FROM fact_trade_executions
        WHERE id = :trade_id
    """
    
    with get_session() as session:
        entry = fetch_one(query_entry, {"trade_id": trade_id})
        
        if not entry:
            logger.error("trade_not_found", trade_id=trade_id)
            return
        
        entry_price = float(entry["entry_price"])
        shares = int(entry["shares"])
        
        # Calculate P&L
        pnl = (exit_price - entry_price) * shares
        pnl_pct = (exit_price - entry_price) / entry_price
        is_winner = pnl > 0
        
        # Calculate holding days
        entry_date_query = """
            SELECT entry_date
            FROM fact_trade_executions
            WHERE id = :trade_id
        """
        entry_date_row = fetch_one(entry_date_query, {"trade_id": trade_id})
        entry_date = entry_date_row["entry_date"] if entry_date_row else exit_date
        holding_days = (exit_date - entry_date).days
        
        # Update trade
        query_update = """
            UPDATE fact_trade_executions
            SET 
                exit_date = :exit_date,
                exit_price = :exit_price,
                exit_order_id = :exit_order_id,
                exit_reason = :exit_reason,
                pnl = :pnl,
                pnl_pct = :pnl_pct,
                holding_days = :holding_days,
                is_winner = :is_winner,
                stop_loss_triggered = :stop_loss_triggered,
                trailing_stop_triggered = :trailing_stop_triggered,
                updated_at = NOW()
            WHERE id = :trade_id
        """
        
        session.execute(
            text(query_update),
            {
                "trade_id": trade_id,
                "exit_date": exit_date,
                "exit_price": exit_price,
                "exit_order_id": exit_order_id,
                "exit_reason": exit_reason,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "holding_days": holding_days,
                "is_winner": is_winner,
                "stop_loss_triggered": stop_loss_triggered,
                "trailing_stop_triggered": trailing_stop_triggered,
            }
        )
        session.commit()
        
        logger.info(
            "trade_exit_updated",
            trade_id=trade_id,
            exit_price=exit_price,
            pnl=pnl,
            pnl_pct=pnl_pct,
            is_winner=is_winner,
        )


def analyze_performance(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    strategy: Optional[str] = None,
) -> dict[str, Any]:
    """
    Analyze trade performance and return metrics.
    
    Args:
        start_date: Start date for analysis (default: 4 weeks ago)
        end_date: End date for analysis (default: today)
        strategy: Filter by strategy ('conservative' or 'concentrated')
        
    Returns:
        Dict with performance metrics
    """
    if end_date is None:
        end_date = date.today()
    if start_date is None:
        start_date = end_date - timedelta(days=28)  # 4 weeks
    
    # Build query
    query = """
        SELECT 
            COUNT(*) as total_trades,
            COUNT(*) FILTER (WHERE exit_date IS NOT NULL) as completed_trades,
            COUNT(*) FILTER (WHERE is_winner = TRUE) as winning_trades,
            COUNT(*) FILTER (WHERE is_winner = FALSE) as losing_trades,
            AVG(pnl) FILTER (WHERE exit_date IS NOT NULL) as avg_pnl,
            AVG(pnl_pct) FILTER (WHERE exit_date IS NOT NULL) as avg_pnl_pct,
            AVG(pnl) FILTER (WHERE is_winner = TRUE) as avg_win,
            AVG(pnl) FILTER (WHERE is_winner = FALSE) as avg_loss,
            SUM(pnl) FILTER (WHERE exit_date IS NOT NULL) as total_pnl,
            AVG(model_score) as avg_model_score,
            AVG(model_score) FILTER (WHERE is_winner = TRUE) as avg_winner_score,
            AVG(model_score) FILTER (WHERE is_winner = FALSE) as avg_loser_score
        FROM fact_trade_executions
        WHERE entry_date >= :start_date
          AND entry_date <= :end_date
    """
    
    params = {"start_date": start_date, "end_date": end_date}
    
    if strategy:
        query += " AND strategy = :strategy"
        params["strategy"] = strategy
    
    row = fetch_one(query, params)
    
    if not row or row["completed_trades"] == 0:
        return {"error": "No completed trades found"}
    
    total_trades = int(row["total_trades"])
    completed_trades = int(row["completed_trades"])
    winning_trades = int(row["winning_trades"] or 0)
    losing_trades = int(row["losing_trades"] or 0)
    
    win_rate = winning_trades / completed_trades if completed_trades > 0 else 0
    avg_win = float(row["avg_win"] or 0)
    avg_loss = float(row["avg_loss"] or 0)
    win_loss_ratio = abs(avg_win / avg_loss) if avg_loss != 0 else 0
    
    return {
        "start_date": str(start_date),
        "end_date": str(end_date),
        "strategy": strategy or "all",
        "total_trades": total_trades,
        "completed_trades": completed_trades,
        "open_trades": total_trades - completed_trades,
        "winning_trades": winning_trades,
        "losing_trades": losing_trades,
        "win_rate": win_rate,
        "total_pnl": float(row["total_pnl"] or 0),
        "avg_pnl": float(row["avg_pnl"] or 0),
        "avg_pnl_pct": float(row["avg_pnl_pct"] or 0),
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "win_loss_ratio": win_loss_ratio,
        "avg_model_score": float(row["avg_model_score"] or 0),
        "avg_winner_score": float(row["avg_winner_score"] or 0),
        "avg_loser_score": float(row["avg_loser_score"] or 0),
    }


def compare_strategies(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
) -> dict[str, Any]:
    """
    Compare performance of conservative vs concentrated strategies.
    
    Args:
        start_date: Start date for comparison
        end_date: End date for comparison
        
    Returns:
        Dict with strategy comparison
    """
    conservative = analyze_performance(start_date, end_date, "conservative")
    concentrated = analyze_performance(start_date, end_date, "concentrated")
    
    return {
        "period": {
            "start": str(start_date) if start_date else "4 weeks ago",
            "end": str(end_date) if end_date else "today",
        },
        "conservative": conservative,
        "concentrated": concentrated,
    }


def generate_suggestions() -> list[dict[str, Any]]:
    """
    Generate strategy improvement suggestions based on trade performance.
    
    Returns:
        List of suggestion dicts
    """
    suggestions = []
    
    # Get recent performance
    perf = analyze_performance()
    
    if "error" in perf:
        return suggestions
    
    # Suggestion 1: Score threshold
    if perf["avg_winner_score"] > 0.75 and perf["win_rate"] > 0.70:
        suggestions.append({
            "type": "score_threshold",
            "priority": 7,
            "title": "Increase Minimum Score Threshold",
            "description": f"Trades with scores > 0.75 have {perf['win_rate']*100:.1f}% win rate. Consider increasing min_score to 0.75.",
            "current_value": "0.6",
            "suggested_value": "0.75",
            "rationale": f"Average winner score: {perf['avg_winner_score']:.3f}, Average loser score: {perf['avg_loser_score']:.3f}",
        })
    
    # Suggestion 2: Strategy recommendation
    comparison = compare_strategies()
    if "conservative" in comparison and "concentrated" in comparison:
        cons = comparison["conservative"]
        conc = comparison["concentrated"]
        
        if "error" not in cons and "error" not in conc:
            if cons.get("win_rate", 0) > conc.get("win_rate", 0) + 0.1:
                suggestions.append({
                    "type": "strategy",
                    "priority": 8,
                    "title": "Use Conservative Strategy",
                    "description": f"Conservative has {cons['win_rate']*100:.1f}% win rate vs {conc['win_rate']*100:.1f}% for concentrated.",
                    "current_value": "mixed",
                    "suggested_value": "conservative",
                    "rationale": f"Conservative: {cons['total_pnl']:.2f} P&L, Concentrated: {conc['total_pnl']:.2f} P&L",
                })
    
    # Suggestion 3: Stop loss optimization
    query_stops = """
        SELECT 
            COUNT(*) FILTER (WHERE stop_loss_triggered = TRUE) as stops_triggered,
            COUNT(*) as total_trades,
            AVG(pnl_pct) FILTER (WHERE stop_loss_triggered = TRUE) as avg_stop_loss_pnl
        FROM fact_trade_executions
        WHERE exit_date IS NOT NULL
          AND entry_date >= CURRENT_DATE - INTERVAL '4 weeks'
    """
    stops = fetch_one(query_stops)
    
    if stops and stops["total_trades"] > 0:
        stop_rate = stops["stops_triggered"] / stops["total_trades"]
        if stop_rate > 0.15:  # More than 15% of trades hit stop loss
            suggestions.append({
                "type": "stop_loss",
                "priority": 6,
                "title": "Widen Stop Loss",
                "description": f"{stop_rate*100:.1f}% of trades hit stop loss. Consider widening to 7% to reduce false exits.",
                "current_value": "5%",
                "suggested_value": "7%",
                "rationale": f"Average stop loss P&L: {stops['avg_stop_loss_pnl']*100:.2f}%",
            })
    
    return suggestions


def print_performance_report(perf: dict[str, Any]) -> None:
    """Print formatted performance report."""
    if "error" in perf:
        print(f"✗ {perf['error']}")
        return
    
    print("\n" + "=" * 70)
    print("TRADE PERFORMANCE ANALYSIS")
    print("=" * 70)
    print(f"Period: {perf['start_date']} to {perf['end_date']}")
    print(f"Strategy: {perf['strategy']}")
    print()
    print(f"Total Trades: {perf['total_trades']}")
    print(f"  Completed: {perf['completed_trades']}")
    print(f"  Open: {perf['open_trades']}")
    print()
    print(f"Win Rate: {perf['win_rate']*100:.1f}%")
    print(f"  Wins: {perf['winning_trades']}")
    print(f"  Losses: {perf['losing_trades']}")
    print()
    print(f"Total P&L: ${perf['total_pnl']:,.2f}")
    print(f"Average P&L: ${perf['avg_pnl']:,.2f} ({perf['avg_pnl_pct']*100:.2f}%)")
    print()
    print(f"Average Win: ${perf['avg_win']:,.2f}")
    print(f"Average Loss: ${perf['avg_loss']:,.2f}")
    print(f"Win/Loss Ratio: {perf['win_loss_ratio']:.2f}")
    print()
    print(f"Model Performance:")
    print(f"  Avg Score (All): {perf['avg_model_score']:.3f}")
    print(f"  Avg Score (Winners): {perf['avg_winner_score']:.3f}")
    print(f"  Avg Score (Losers): {perf['avg_loser_score']:.3f}")
    print("=" * 70)


def print_suggestions(suggestions: list[dict[str, Any]]) -> None:
    """Print formatted suggestions."""
    if not suggestions:
        print("\n✓ No suggestions at this time. Your strategy is performing well!")
        return
    
    print("\n" + "=" * 70)
    print("STRATEGY IMPROVEMENT SUGGESTIONS")
    print("=" * 70)
    
    for i, sug in enumerate(suggestions, 1):
        print(f"\n{i}. {sug['title']} (Priority: {sug['priority']}/10)")
        print(f"   {sug['description']}")
        print(f"   Current: {sug['current_value']}")
        print(f"   Suggested: {sug['suggested_value']}")
        if sug.get('rationale'):
            print(f"   Rationale: {sug['rationale']}")
    
    print("\n" + "=" * 70)


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Trade feedback system - analyze performance and get suggestions"
    )
    parser.add_argument(
        "--analyze",
        action="store_true",
        help="Analyze trade performance",
    )
    parser.add_argument(
        "--suggestions",
        action="store_true",
        help="Get improvement suggestions",
    )
    parser.add_argument(
        "--compare_strategies",
        action="store_true",
        help="Compare conservative vs concentrated strategies",
    )
    parser.add_argument(
        "--week",
        type=str,
        help="Analyze specific week (YYYY-MM-DD format)",
    )
    parser.add_argument(
        "--start_date",
        type=str,
        help="Start date for analysis (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--end_date",
        type=str,
        help="End date for analysis (YYYY-MM-DD)",
    )
    
    args = parser.parse_args()
    
    configure_logging()
    
    # Parse dates
    start_date = None
    end_date = None
    
    if args.week:
        week_start = datetime.strptime(args.week, "%Y-%m-%d").date()
        start_date = week_start
        end_date = week_start + timedelta(days=6)
    elif args.start_date:
        start_date = datetime.strptime(args.start_date, "%Y-%m-%d").date()
    if args.end_date:
        end_date = datetime.strptime(args.end_date, "%Y-%m-%d").date()
    
    # Execute commands
    if args.analyze or (not args.suggestions and not args.compare_strategies):
        perf = analyze_performance(start_date, end_date)
        print_performance_report(perf)
    
    if args.suggestions:
        suggestions = generate_suggestions()
        print_suggestions(suggestions)
    
    if args.compare_strategies:
        comparison = compare_strategies(start_date, end_date)
        print("\n" + "=" * 70)
        print("STRATEGY COMPARISON")
        print("=" * 70)
        
        if "conservative" in comparison and "error" not in comparison["conservative"]:
            print("\nConservative Strategy:")
            print_performance_report(comparison["conservative"])
        
        if "concentrated" in comparison and "error" not in comparison["concentrated"]:
            print("\nConcentrated Strategy:")
            print_performance_report(comparison["concentrated"])


if __name__ == "__main__":
    main()
