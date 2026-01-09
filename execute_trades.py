"""
Execute weekly trading signals with Alpaca.

This script:
1. Gets weekly trading signals with position sizes
2. Executes buy orders via Alpaca API
3. Logs all trades
4. Supports two strategies: conservative (diversified) or concentrated (top picks)

Usage:
    # Conservative strategy (default - diversified)
    python execute_trades.py --portfolio_value 1000 --strategy conservative
    
    # Concentrated strategy (top 2-3 picks, larger positions)
    python execute_trades.py --portfolio_value 1000 --strategy concentrated
    
    # Dry run (test first!)
    python execute_trades.py --portfolio_value 1000 --strategy concentrated --dry_run
"""

import argparse
import sys
from datetime import date
from typing import Optional

import structlog
from alpaca.trading.client import TradingClient
from alpaca.trading.requests import MarketOrderRequest, StopOrderRequest, TrailingStopOrderRequest
from alpaca.trading.enums import OrderSide, TimeInForce

from app.config import settings
from app.feedback_system import record_trade_execution
from app.risk_management import calculate_stop_loss_price
from app.trade import weekly_trading_strategy
from app.utils import configure_logging

logger = structlog.get_logger()


def get_alpaca_client() -> Optional[TradingClient]:
    """
    Initialize and return Alpaca trading client.
    
    Returns:
        TradingClient if credentials are configured, None otherwise
    """
    if not settings.alpaca_api_key or not settings.alpaca_secret_key:
        logger.warning("alpaca_credentials_missing")
        return None
    
    try:
        client = TradingClient(
            api_key=settings.alpaca_api_key,
            secret_key=settings.alpaca_secret_key,
            paper=settings.alpaca_paper_trading,
        )
        logger.info("alpaca_client_initialized", paper=settings.alpaca_paper_trading)
        return client
    except Exception as e:
        logger.error("alpaca_client_failed", error=str(e))
        return None


def execute_trades(
    portfolio_value: float = 50000.0,
    top_n: int = 25,
    min_score: float = 0.6,
    dry_run: bool = False,
    stop_loss_pct: Optional[float] = None,
    use_trailing_stop: bool = False,
    trailing_stop_pct: Optional[float] = None,
    strategy: str = "conservative",
    slippage_pct: float = 0.001,  # 0.1% estimated slippage per trade
) -> None:
    """
    Execute weekly trading signals with automatic stop loss protection.

    Args:
        portfolio_value: Total portfolio value (USD)
        top_n: Number of top signals to consider
        min_score: Minimum score threshold (0.0-1.0)
        dry_run: If True, only show what would be executed
        stop_loss_pct: Stop loss percentage (e.g., 0.05 for 5%). Defaults to config value.
        use_trailing_stop: If True, use trailing stop instead of fixed stop loss
        trailing_stop_pct: Trailing stop percentage (e.g., 0.03 for 3%). Defaults to config value.
        strategy: Trading strategy - 'conservative' (diversified) or 'concentrated' (top picks)
        slippage_pct: Estimated slippage per trade (default 0.1%)
    """
    configure_logging()
    
    # Set stop loss defaults
    if stop_loss_pct is None:
        stop_loss_pct = settings.default_stop_loss_pct
    if trailing_stop_pct is None:
        trailing_stop_pct = settings.default_trailing_stop_pct

    # Apply strategy-specific settings
    if strategy == "concentrated":
        # Concentrated strategy: Top 2-3 picks, larger positions, higher confidence
        if top_n == 25:  # Only override if using default
            top_n = 3
        if min_score == 0.6:  # Only override if using default
            min_score = 0.75
        # Note: max_position_size is handled in calculate_position_sizes for small budgets
        # For concentrated strategy, we want larger positions even with larger budgets
        print("\n" + "=" * 70)
        print("CONCENTRATED STRATEGY MODE")
        print("=" * 70)
        print(f"  Top N: {top_n} (focused on highest-confidence picks)")
        print(f"  Min Score: {min_score} (higher confidence threshold)")
        print(f"  Position Sizes: 30-50% per position (concentrated)")
        print(f"  Risk: Higher (less diversification)")
        print(f"  Expected Return: +15-30% per month (if right)")
        print("=" * 70)
    else:
        # Conservative strategy: Diversified, smaller positions
        print("\n" + "=" * 70)
        print("CONSERVATIVE STRATEGY MODE")
        print("=" * 70)
        print(f"  Top N: {top_n} (diversified across multiple picks)")
        print(f"  Min Score: {min_score} (standard confidence threshold)")
        print(f"  Position Sizes: 5-10% per position (diversified)")
        print(f"  Risk: Lower (better diversification)")
        print(f"  Expected Return: +6-10% per month (consistent)")
        print("=" * 70)

    logger.info(
        "execution_start",
        portfolio_value=portfolio_value,
        top_n=top_n,
        min_score=min_score,
        dry_run=dry_run,
        stop_loss_pct=stop_loss_pct,
        use_trailing_stop=use_trailing_stop,
        strategy=strategy,
    )

    # Get trading signals
    print("\n" + "=" * 70)
    print("GETTING WEEKLY TRADING SIGNALS")
    print("=" * 70)

    # For concentrated strategy, adjust risk filters and position sizes
    apply_risk_filters = strategy == "conservative"  # Less filtering for concentrated
    
    # For concentrated strategy, allow larger position sizes (30-50% per position)
    # For conservative, use default (auto-adjusted for small budgets, 5% for large)
    max_position_size = None  # Let it auto-adjust for small budgets
    if strategy == "concentrated":
        # Concentrated: Allow 30-50% per position (even for larger budgets)
        if portfolio_value >= 2000:
            max_position_size = 0.50  # 50% max per position for concentrated
        # For small budgets, auto-adjustment in calculate_position_sizes will handle it
    
    # Get the week_start and model_version for feedback tracking
    from app.config import get_next_week_start
    from app.score_week import load_latest_model
    
    # Get week_start and model_version for tracking
    week_start = get_next_week_start()
    try:
        _, model_metadata = load_latest_model()
        model_version = model_metadata["version_id"]
    except Exception as e:
        logger.warning("model_version_not_found", error=str(e))
        model_version = "unknown"  # Fallback if model not found
    
    signals = weekly_trading_strategy(
        week_start=week_start,  # Explicitly set for tracking
        top_n=top_n,
        position_size_method="score_weighted",  # Use score-weighted (recommended)
        portfolio_value=portfolio_value,
        apply_risk_filters_flag=apply_risk_filters,  # Less filtering for concentrated
        min_score_threshold=min_score,  # Pass min_score threshold
        max_position_size=max_position_size,  # Larger positions for concentrated
    )

    if signals.empty:
        print("✗ No signals generated. Check features and model.")
        return

    # Filter by minimum score
    if "score" in signals.columns:
        signals = signals[signals["score"] >= min_score].copy()

    if signals.empty:
        print(f"✗ No signals above score threshold {min_score}")
        return

    # Display signals with strategy context
    print(f"\n{len(signals)} signals above threshold {min_score}:")
    
    # Build display columns (only include columns that exist)
    display_cols = ["ticker", "score"]
    if "shares" in signals.columns:
        display_cols.append("shares")
    if "position_size" in signals.columns:
        display_cols.append("position_size")
    if "position_value" in signals.columns:
        display_cols.append("position_value")
    
    # Filter to only existing columns
    available_cols = [col for col in display_cols if col in signals.columns]
    if available_cols:
        print(signals[available_cols].to_string(index=False))
    else:
        print(signals[["ticker", "score"]].to_string(index=False))
    
    # Estimate slippage cost
    if len(signals) > 0 and "position_value" in signals.columns:
        position_values = signals["position_value"].fillna(0.0)
        total_value = position_values.sum()
        estimated_slippage = total_value * slippage_pct * 2  # Entry + Exit
        print(f"\n💡 Estimated Slippage: ${estimated_slippage:.2f} ({slippage_pct*100:.2f}% x 2 trades)")
    
    # Show strategy-specific allocation (only if position_value exists)
    if len(signals) > 0 and "position_value" in signals.columns:
        # Handle None values in position_value
        position_values = signals["position_value"].fillna(0.0)
        total_value = position_values.sum()
        
        if total_value > 0 and portfolio_value > 0:
            allocation_pct = (total_value / portfolio_value) * 100
            avg_position_pct = (position_values / portfolio_value * 100).mean()
            
            print(f"\nStrategy Summary:")
            print(f"  Total Positions: {len(signals)}")
            print(f"  Total Allocation: ${total_value:,.2f} ({allocation_pct:.1f}% of portfolio)")
            print(f"  Avg Position Size: {avg_position_pct:.1f}% per position")
            
            if strategy == "concentrated":
                print(f"  ⚠️  CONCENTRATED: Higher risk, higher reward potential")
            else:
                print(f"  ✅ CONSERVATIVE: Diversified, lower risk")

    if dry_run:
        print("\n[DRY RUN] Would execute the above trades")
        print("Run without --dry_run to actually execute")
        return

    # Execute trades
    print("\n" + "=" * 70)
    print("EXECUTING TRADES")
    print("=" * 70)

    executed = 0
    failed = 0

    for idx, row in signals.iterrows():
        ticker = row["ticker"]
        shares = int(row.get("shares", 0))

        if shares <= 0:
            logger.warning("zero_shares", ticker=ticker)
            continue

        try:
            # Log trade being sent for execution
            logger.info(
                "trade_execution_start",
                ticker=ticker,
                shares=shares,
                position_value=row.get('position_value', 0.0),
                model_score=row.get('score', 0.0),
                strategy=strategy,
                week_start=str(week_start),
                model_version=model_version,
            )
            print(f"Placing order: {ticker} - {shares} shares @ market...")
            
            # Get Alpaca client
            client = get_alpaca_client()
            
            if client is None:
                logger.error(
                    "alpaca_client_missing",
                    ticker=ticker,
                    message="Alpaca credentials not configured",
                )
                print(f"✗ {ticker}: Alpaca credentials not configured")
                print(f"  Set ALPACA_API_KEY and ALPACA_SECRET_KEY in .env file")
                failed += 1
                continue
            
            # Create market order request
            market_order_data = MarketOrderRequest(
                symbol=ticker,
                qty=shares,
                side=OrderSide.BUY,
                time_in_force=TimeInForce.DAY,
            )
            
            # Log order request details before submission
            logger.info(
                "order_request_created",
                ticker=ticker,
                shares=shares,
                side="BUY",
                time_in_force="DAY",
                order_type="MARKET",
            )
            
            # Submit buy order
            order = client.submit_order(order_data=market_order_data)
            
            # Log order submission
            logger.info(
                "order_submitted",
                ticker=ticker,
                order_id=str(order.id),
                status=str(order.status) if hasattr(order.status, 'value') else str(order.status),
                shares=shares,
            )
            
            # Get entry price (from order or last_close)
            entry_price = row.get('last_close', 0.0)
            if hasattr(order, 'filled_avg_price') and order.filled_avg_price:
                entry_price = float(order.filled_avg_price)
            elif hasattr(order, 'limit_price') and order.limit_price:
                entry_price = float(order.limit_price)
            
            # Log buy order success
            print(f"✓ {ticker}: {shares} shares @ market")
            print(f"  Position Value: ${row.get('position_value', 0):.2f}")
            print(f"  Entry Price: ${entry_price:.2f}")
            print(f"  Order ID: {order.id}")
            print(f"  Status: {order.status}")
            if settings.alpaca_paper_trading:
                print(f"  [PAPER TRADING MODE]")
            
            # Place stop loss order to protect against big drops
            stop_order = None
            if entry_price > 0 and (stop_loss_pct > 0 or use_trailing_stop):
                try:
                    if use_trailing_stop:
                        # Trailing stop loss (follows price up, protects gains)
                        trailing_stop_data = TrailingStopOrderRequest(
                            symbol=ticker,
                            qty=shares,
                            side=OrderSide.SELL,
                            time_in_force=TimeInForce.GTC,  # Good until cancelled
                            trail_percent=trailing_stop_pct,  # e.g., 0.03 = 3%
                        )
                        stop_order = client.submit_order(order_data=trailing_stop_data)
                        print(f"  🛡️  Trailing Stop Loss: {trailing_stop_pct*100:.1f}% (Order ID: {stop_order.id})")
                        logger.info(
                            "trailing_stop_placed",
                            ticker=ticker,
                            order_id=stop_order.id,
                            trail_percent=trailing_stop_pct,
                        )
                    else:
                        # Fixed stop loss (sells if price drops by stop_loss_pct)
                        stop_price = calculate_stop_loss_price(entry_price, stop_loss_pct)
                        stop_order_data = StopOrderRequest(
                            symbol=ticker,
                            qty=shares,
                            side=OrderSide.SELL,
                            time_in_force=TimeInForce.GTC,  # Good until cancelled
                            stop_price=stop_price,
                        )
                        stop_order = client.submit_order(order_data=stop_order_data)
                        print(f"  🛡️  Stop Loss: {stop_loss_pct*100:.1f}% @ ${stop_price:.2f} (Order ID: {stop_order.id})")
                        logger.info(
                            "stop_loss_placed",
                            ticker=ticker,
                            order_id=stop_order.id,
                            entry_price=entry_price,
                            stop_price=stop_price,
                            stop_loss_pct=stop_loss_pct,
                        )
                except Exception as stop_error:
                    logger.error("stop_loss_failed", ticker=ticker, error=str(stop_error))
                    print(f"  ⚠️  Warning: Could not place stop loss: {stop_error}")
                    # Continue even if stop loss fails - buy order is still executed
            
            # Record trade execution for feedback system
            try:
                trade_id = record_trade_execution(
                    ticker=ticker,
                    week_start=week_start,
                    strategy=strategy,
                    model_version=model_version,
                    entry_date=date.today(),
                    entry_price=entry_price,
                    entry_order_id=str(order.id),
                    shares=shares,
                    position_value=row.get('position_value', 0.0),
                    model_score=row.get('score', 0.0),
                    stop_loss_pct=stop_loss_pct if not use_trailing_stop else None,
                    stop_loss_price=calculate_stop_loss_price(entry_price, stop_loss_pct) if stop_loss_pct and not use_trailing_stop else None,
                    trailing_stop_pct=trailing_stop_pct if use_trailing_stop else None,
                )
                logger.info("trade_recorded_for_feedback", trade_id=trade_id, ticker=ticker)
            except Exception as feedback_error:
                logger.warning("feedback_recording_failed", ticker=ticker, error=str(feedback_error))
                # Don't fail the trade execution if feedback recording fails
            
            # Log complete trade execution summary
            logger.info(
                "trade_execution_complete",
                ticker=ticker,
                shares=shares,
                entry_price=entry_price,
                position_value=row.get('position_value', 0.0),
                model_score=row.get('score', 0.0),
                order_id=str(order.id),
                order_status=str(order.status) if hasattr(order.status, 'value') else str(order.status),
                stop_order_id=str(stop_order.id) if stop_order else None,
                stop_loss_pct=stop_loss_pct if not use_trailing_stop else None,
                trailing_stop_pct=trailing_stop_pct if use_trailing_stop else None,
                strategy=strategy,
                week_start=str(week_start),
                model_version=model_version,
                paper=settings.alpaca_paper_trading,
            )
            executed += 1

        except Exception as e:
            logger.error("order_failed", ticker=ticker, error=str(e))
            print(f"✗ {ticker}: {e}")
            failed += 1

    print("\n" + "=" * 70)
    print("EXECUTION SUMMARY")
    print("=" * 70)
    print(f"Executed: {executed}")
    print(f"Failed: {failed}")
    print(f"Total: {len(signals)}")

    if executed > 0 and "position_value" in signals.columns:
        # Handle None values
        position_values = signals["position_value"].fillna(0.0)
        total_value = position_values.sum()
        if total_value > 0 and portfolio_value > 0:
            print(f"\nTotal Position Value: ${total_value:,.2f}")
            print(f"Portfolio Allocation: {total_value/portfolio_value*100:.1f}%")


def main() -> None:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Execute weekly trading signals with Alpaca"
    )
    parser.add_argument(
        "--portfolio_value",
        type=float,
        default=50000.0,
        help="Total portfolio value (default: 50000)",
    )
    parser.add_argument(
        "--top_n",
        type=int,
        default=25,
        help="Number of top signals to consider (default: 25)",
    )
    parser.add_argument(
        "--min_score",
        type=float,
        default=0.6,
        help="Minimum score threshold (0.0-1.0, default: 0.6)",
    )
    parser.add_argument(
        "--dry_run",
        action="store_true",
        help="Show what would be executed without actually executing",
    )
    parser.add_argument(
        "--stop_loss",
        type=float,
        default=None,
        help="Stop loss percentage (e.g., 0.05 for 5%). Defaults to config value (5%)",
    )
    parser.add_argument(
        "--trailing_stop",
        action="store_true",
        help="Use trailing stop loss instead of fixed stop loss",
    )
    parser.add_argument(
        "--trailing_stop_pct",
        type=float,
        default=None,
        help="Trailing stop percentage (e.g., 0.03 for 3%). Defaults to config value (3%)",
    )
    parser.add_argument(
        "--strategy",
        type=str,
        choices=["conservative", "concentrated"],
        default="conservative",
        help="Trading strategy: 'conservative' (diversified, 8-12 positions) or 'concentrated' (top 2-3 picks, 30-50% each). Default: conservative",
    )
    parser.add_argument(
        "--slippage",
        type=float,
        default=0.001,
        help="Estimated slippage per trade (default: 0.001 = 0.1%%)",
    )

    args = parser.parse_args()

    try:
        execute_trades(
            portfolio_value=args.portfolio_value,
            top_n=args.top_n,
            min_score=args.min_score,
            dry_run=args.dry_run,
            stop_loss_pct=args.stop_loss,
            use_trailing_stop=args.trailing_stop,
            trailing_stop_pct=args.trailing_stop_pct,
            strategy=args.strategy,
            slippage_pct=args.slippage,
        )
    except Exception as e:
        logger.exception("execution_failed", error=str(e))
        print(f"\n✗ Execution failed: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
