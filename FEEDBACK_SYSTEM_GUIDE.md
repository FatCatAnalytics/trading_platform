# Feedback System Guide

## Overview

The feedback system **automatically tracks your trades** and learns from outcomes to continuously improve your trading strategy.

**Key Features:**
- ✅ Automatic trade recording
- ✅ Performance analysis
- ✅ Strategy comparison
- ✅ Improvement suggestions
- ✅ Learning from outcomes

---

## Setup

### Step 1: Run Database Migration

```bash
# Add feedback system tables
python -m app.run_migration feedback

# Or run all migrations
python -m app.run_migration all
```

This creates three tables:
- `fact_trade_executions` - Tracks individual trades
- `fact_weekly_performance` - Weekly performance summaries
- `dim_strategy_suggestions` - Improvement suggestions

### Step 2: Automatic Tracking

**No additional setup needed!** Trades are automatically recorded when you execute via `execute_trades.py`.

---

## How It Works

### Automatic Trade Recording

When you run `execute_trades.py`, the system automatically:
1. Records each trade execution
2. Stores entry price, shares, model score
3. Tracks strategy used (conservative/concentrated)
4. Records stop loss settings

**Example:**
```bash
python execute_trades.py --portfolio_value 1000 --strategy conservative
```

**What gets recorded:**
- Ticker, entry date, entry price
- Shares, position value
- Model score, predicted outcome
- Strategy, stop loss settings
- Alpaca order ID

### Updating Trade Exits

**After each week (Friday evening):**

```bash
# Update last completed week
python -m app.update_trade_exits

# Update specific week
python -m app.update_trade_exits --week 2026-01-05

# Update all completed weeks
python -m app.update_trade_exits --all
```

**What this does:**
- Finds open trades (exit_date IS NULL)
- Checks if Friday has passed
- Gets Friday close price from database
- Calculates P&L
- Updates trade with exit information

---

## Viewing Performance

### Analyze All Trades

```bash
python -m app.feedback_system --analyze
```

**Output:**
```
TRADE PERFORMANCE ANALYSIS
======================================================================
Period: 2025-12-01 to 2026-01-04
Strategy: all

Total Trades: 45
  Completed: 41
  Open: 4

Win Rate: 75.6%
  Wins: 31
  Losses: 10

Total P&L: $39.23
Average P&L: $0.96 (0.19%)
Average Win: $1.68
Average Loss: $-1.30
Win/Loss Ratio: 1.30

Model Performance:
  Avg Score (All): 0.712
  Avg Score (Winners): 0.789
  Avg Score (Losers): 0.623
```

### Get Improvement Suggestions

```bash
python -m app.feedback_system --suggestions
```

**Output:**
```
STRATEGY IMPROVEMENT SUGGESTIONS
======================================================================

1. Increase Minimum Score Threshold (Priority: 7/10)
   Trades with scores > 0.75 have 85.2% win rate. Consider increasing min_score to 0.75.
   Current: 0.6
   Suggested: 0.75
   Rationale: Average winner score: 0.789, Average loser score: 0.623

2. Use Conservative Strategy (Priority: 8/10)
   Conservative has 78.3% win rate vs 65.2% for concentrated.
   Current: mixed
   Suggested: conservative
   Rationale: Conservative: $42.15 P&L, Concentrated: $18.50 P&L
```

### Compare Strategies

```bash
python -m app.feedback_system --compare_strategies
```

**Output:**
```
STRATEGY COMPARISON
======================================================================

Conservative Strategy:
  Win Rate: 78.3%
  Total P&L: $42.15
  Avg P&L: $1.05
  ...

Concentrated Strategy:
  Win Rate: 65.2%
  Total P&L: $18.50
  Avg P&L: $1.85
  ...
```

### Custom Date Range

```bash
python -m app.feedback_system --analyze --start_date 2025-12-01 --end_date 2025-12-31
```

---

## Performance Metrics

### Overall Metrics

- **Total Trades**: All executed trades
- **Completed Trades**: Trades with exit prices
- **Open Trades**: Still holding
- **Win Rate**: Percentage of winning trades
- **Total P&L**: Sum of all profits/losses
- **Average P&L**: Average profit/loss per trade
- **Win/Loss Ratio**: Average win / Average loss

### Model Performance

- **Avg Score (All)**: Average model score across all trades
- **Avg Score (Winners)**: Average score for winning trades
- **Avg Score (Losers)**: Average score for losing trades

**Insight:** If winner scores are much higher than loser scores, your model is working well!

### Strategy Comparison

Compare:
- Conservative vs Concentrated performance
- Win rates by strategy
- P&L by strategy
- Which strategy works better for you

---

## Improvement Suggestions

The system analyzes your trades and provides actionable suggestions:

### 1. Score Threshold Adjustments

**Example:**
- "Trades with score > 0.75 have 85% win rate"
- "Consider increasing min_score to 0.75"

**Action:**
```bash
# Use higher min_score
python execute_trades.py --portfolio_value 1000 --min_score 0.75
```

### 2. Strategy Recommendations

**Example:**
- "Conservative: 78% win rate, +8% return"
- "Concentrated: 65% win rate, +12% return"
- "Recommendation: Use conservative for consistency"

**Action:**
- Switch to recommended strategy
- Or continue with current if you prefer higher returns

### 3. Position Sizing

**Example:**
- "Higher scores (0.8+) perform better with larger positions"
- "Consider increasing position size for top 3 picks"

**Action:**
- Use concentrated strategy for top picks
- Or manually increase position sizes

### 4. Stop Loss Optimization

**Example:**
- "5% stop loss triggered on 12% of trades"
- "Consider 7% stop loss to reduce false exits"

**Action:**
```bash
# Use wider stop loss
python execute_trades.py --portfolio_value 1000 --stop_loss 0.07
```

### 5. Sector/Industry Insights

**Example:**
- "Biotech stocks: 82% win rate"
- "Software stocks: 68% win rate"
- "Consider focusing on biotech"

**Action:**
- Adjust industry filters in `app/config.py`
- Or manually filter tickers

---

## Weekly Workflow

### Sunday Evening

```bash
# 1. Get signals
python execute_trades.py --portfolio_value 1000 --strategy conservative --dry_run

# 2. Review and execute
python execute_trades.py --portfolio_value 1000 --strategy conservative
```

**Trades are automatically recorded!**

### Friday Evening

```bash
# Update trade exits (after market closes)
python -m app.update_trade_exits
```

**This updates:**
- Exit prices (Friday close)
- P&L calculations
- Win/loss status

### Saturday

```bash
# Analyze performance
python -m app.feedback_system --analyze

# Get suggestions
python -m app.feedback_system --suggestions
```

**Use feedback to adjust strategy for next week!**

---

## Database Tables

### fact_trade_executions

Tracks individual trades:
- Entry/exit details
- P&L
- Model score vs outcome
- Strategy used
- Stop loss info

### fact_weekly_performance

Weekly summaries:
- Total return
- Win rate
- Average win/loss
- Sharpe ratio

### dim_strategy_suggestions

Improvement suggestions:
- Suggestion type
- Priority
- Current vs suggested values
- Rationale

---

## Example Workflow

### Week 1: Execute Trades

```bash
# Sunday
python execute_trades.py --portfolio_value 1000 --strategy conservative
# → Trades automatically recorded

# Friday evening
python -m app.update_trade_exits
# → Exit prices updated, P&L calculated

# Saturday
python -m app.feedback_system --analyze
# → View performance
```

### Week 2: Use Feedback

```bash
# Saturday (after Week 1)
python -m app.feedback_system --suggestions
# → "Consider increasing min_score to 0.75"

# Sunday (Week 2)
python execute_trades.py --portfolio_value 1000 --strategy conservative --min_score 0.75
# → Using improved threshold
```

### Week 3: Compare Strategies

```bash
# Saturday (after Week 2)
python -m app.feedback_system --compare_strategies
# → "Conservative: 78% win rate, Concentrated: 65% win rate"

# Sunday (Week 3)
# → Decide which strategy to use based on comparison
```

---

## Advanced Usage

### Analyze Specific Week

```bash
python -m app.feedback_system --week 2026-01-05
```

### Custom Date Range

```bash
python -m app.feedback_system --analyze --start_date 2025-12-01 --end_date 2025-12-31
```

### Filter by Strategy

The analysis automatically breaks down by strategy, but you can also query directly:

```sql
-- View all trades
SELECT * FROM fact_trade_executions ORDER BY entry_date DESC;

-- View performance by strategy
SELECT 
    strategy,
    COUNT(*) as total_trades,
    AVG(pnl_pct) as avg_return,
    SUM(CASE WHEN is_winner THEN 1 ELSE 0 END)::float / COUNT(*) as win_rate
FROM fact_trade_executions
WHERE exit_date IS NOT NULL
GROUP BY strategy;
```

---

## Troubleshooting

### "No completed trades found"

**Cause:** No trades have been updated with exit prices yet.

**Solution:**
```bash
# Update trade exits
python -m app.update_trade_exits
```

### "Migration failed"

**Cause:** Tables might already exist or database connection issue.

**Solution:**
```bash
# Check if tables exist
psql $DATABASE_URL -c "\dt fact_trade_executions"

# If they don't exist, run migration
python -m app.run_migration feedback
```

### "Friday close not found"

**Cause:** Price data not ingested for that date.

**Solution:**
```bash
# Ingest prices for that week
python -m app.ingest_prices --lookback_days 7
```

---

## Summary

**Feedback System Benefits:**
- ✅ Automatic trade tracking
- ✅ Performance analysis
- ✅ Strategy comparison
- ✅ Improvement suggestions
- ✅ Continuous learning

**Weekly Workflow:**
1. **Sunday**: Execute trades (auto-recorded)
2. **Friday**: Update exits (`update_trade_exits`)
3. **Saturday**: Analyze performance (`feedback_system --analyze`)
4. **Sunday**: Use feedback to improve strategy

**Key Commands:**
```bash
# Update exits (Friday evening)
python -m app.update_trade_exits

# Analyze performance (Saturday)
python -m app.feedback_system --analyze

# Get suggestions (Saturday)
python -m app.feedback_system --suggestions

# Compare strategies (Saturday)
python -m app.feedback_system --compare_strategies
```

**Your system now learns from every trade! 🎓**
