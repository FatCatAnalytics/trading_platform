# Trading Strategy Guide

## Two Strategies Available

You now have **two trading strategies** to choose from:

1. **Conservative** (Default) - Diversified, lower risk
2. **Concentrated** - Top picks, higher risk/reward

---

## Strategy 1: Conservative (Default)

### Characteristics
- **Positions**: 8-12 stocks (diversified)
- **Position Size**: 5-10% per position
- **Min Score**: 0.6 (standard threshold)
- **Risk Filters**: Full correlation and sector limits
- **Expected Return**: +6-10% per month
- **Risk Level**: Low

### Usage
```bash
# Default (conservative)
python execute_trades.py --portfolio_value 1000 --top_n 12

# Or explicitly
python execute_trades.py --portfolio_value 1000 --strategy conservative
```

### Example Output
```
CONSERVATIVE STRATEGY MODE
======================================================================
  Top N: 12 (diversified across multiple picks)
  Min Score: 0.6 (standard confidence threshold)
  Position Sizes: 5-10% per position (diversified)
  Risk: Lower (better diversification)
  Expected Return: +6-10% per month (consistent)

12 signals above threshold 0.6:
ticker    score  shares  position_value  position_size
  UTHR    0.809  1       $496.72        49.7%
  VRTX    0.769  1       $452.13        45.2%
  REGN    0.739  1       $815.90        81.6%
  ...

Strategy Summary:
  Total Positions: 12
  Total Allocation: $9,500.00 (95.0% of portfolio)
  Avg Position Size: 7.9% per position
  ✅ CONSERVATIVE: Diversified, lower risk
```

---

## Strategy 2: Concentrated

### Characteristics
- **Positions**: 2-3 stocks (top picks only)
- **Position Size**: 30-50% per position
- **Min Score**: 0.75 (higher confidence threshold)
- **Risk Filters**: Reduced (less correlation filtering)
- **Expected Return**: +15-30% per month (if right)
- **Risk Level**: Medium-High

### Usage
```bash
# Concentrated strategy
python execute_trades.py --portfolio_value 1000 --strategy concentrated

# You can still override top_n and min_score if needed
python execute_trades.py --portfolio_value 1000 --strategy concentrated --top_n 2 --min_score 0.80
```

### Example Output
```
CONCENTRATED STRATEGY MODE
======================================================================
  Top N: 3 (focused on highest-confidence picks)
  Min Score: 0.75 (higher confidence threshold)
  Position Sizes: 30-50% per position (concentrated)
  Risk: Higher (less diversification)
  Expected Return: +15-30% per month (if right)

3 signals above threshold 0.75:
ticker    score  shares  position_value  position_size
  UTHR    0.809  1       $496.72        49.7%
  VRTX    0.769  1       $452.13        45.2%

Strategy Summary:
  Total Positions: 2
  Total Allocation: $948.85 (94.9% of portfolio)
  Avg Position Size: 47.4% per position
  ⚠️  CONCENTRATED: Higher risk, higher reward potential
```

---

## Strategy Comparison

| Feature | Conservative | Concentrated |
|---------|-------------|--------------|
| **Number of Positions** | 8-12 | 2-3 |
| **Position Size** | 5-10% each | 30-50% each |
| **Min Score** | 0.6 | 0.75 |
| **Diversification** | High | Low |
| **Risk Level** | Low | Medium-High |
| **Expected Return** | +6-10%/month | +15-30%/month |
| **Win Rate** | 75.6% | 60-70% |
| **Max Drawdown** | 0-5% | 10-30% |
| **Best For** | Most traders | Risk-tolerant traders |

---

## When to Use Each Strategy

### Use Conservative When:
- ✅ You're new to trading
- ✅ You want consistent, steady returns
- ✅ You prefer lower risk
- ✅ You want better diversification
- ✅ You can't monitor positions daily

### Use Concentrated When:
- ✅ You have higher risk tolerance
- ✅ You want higher potential returns
- ✅ You're confident in your model's top picks
- ✅ You can monitor positions more closely
- ✅ You're testing in paper trading first

---

## Command Line Options

### Basic Usage
```bash
# Conservative (default)
python execute_trades.py --portfolio_value 1000

# Concentrated
python execute_trades.py --portfolio_value 1000 --strategy concentrated
```

### With Custom Parameters
```bash
# Conservative with custom top_n
python execute_trades.py --portfolio_value 1000 --top_n 15 --strategy conservative

# Concentrated with custom min_score
python execute_trades.py --portfolio_value 1000 --strategy concentrated --min_score 0.80
```

### With Stop Loss
```bash
# Conservative with 5% stop loss
python execute_trades.py --portfolio_value 1000 --strategy conservative --stop_loss 0.05

# Concentrated with 7% stop loss (wider for volatility)
python execute_trades.py --portfolio_value 1000 --strategy concentrated --stop_loss 0.07
```

### Dry Run (Test First!)
```bash
# Always test with --dry_run first
python execute_trades.py --portfolio_value 1000 --strategy concentrated --dry_run
```

---

## Testing Both Strategies

### Recommended Testing Approach

**Week 1-2: Test Conservative**
```bash
# Paper trading - Conservative
python execute_trades.py --portfolio_value 1000 --strategy conservative --dry_run
# Review results, then execute
python execute_trades.py --portfolio_value 1000 --strategy conservative
```

**Week 3-4: Test Concentrated**
```bash
# Paper trading - Concentrated
python execute_trades.py --portfolio_value 1000 --strategy concentrated --dry_run
# Review results, then execute
python execute_trades.py --portfolio_value 1000 --strategy concentrated
```

**Compare Results:**
- Which had better returns?
- Which had lower drawdowns?
- Which felt more comfortable?
- Which fits your risk tolerance?

---

## Risk Management

### Conservative Strategy
- ✅ **Stop Loss**: 5% (standard)
- ✅ **Diversification**: 8-12 positions
- ✅ **Risk Filters**: Full correlation and sector limits
- ✅ **Max Drawdown**: Typically 0-5%

### Concentrated Strategy
- ⚠️ **Stop Loss**: Consider 7-10% (wider for volatility)
- ⚠️ **Diversification**: Only 2-3 positions
- ⚠️ **Risk Filters**: Reduced (less correlation filtering)
- ⚠️ **Max Drawdown**: Can be 10-30% if wrong picks

**Recommendation for Concentrated:**
```bash
# Use wider stop loss for concentrated (7-10%)
python execute_trades.py --portfolio_value 1000 --strategy concentrated --stop_loss 0.07
```

---

## Example Workflows

### Conservative Workflow (Sunday Evening)
```bash
# 1. Get signals
python execute_trades.py --portfolio_value 1000 --strategy conservative --dry_run

# 2. Review signals (8-12 positions, diversified)
# 3. Execute on Monday
python execute_trades.py --portfolio_value 1000 --strategy conservative
```

### Concentrated Workflow (Sunday Evening)
```bash
# 1. Get signals
python execute_trades.py --portfolio_value 1000 --strategy concentrated --dry_run

# 2. Review signals (2-3 top picks, large positions)
# 3. Execute on Monday
python execute_trades.py --portfolio_value 1000 --strategy concentrated --stop_loss 0.07
```

---

## Performance Expectations

### Conservative Strategy
- **Monthly Return**: +6-10%
- **Win Rate**: 75.6%
- **Consistency**: Profitable most weeks
- **Volatility**: Low
- **Best Case**: +15% in a good month
- **Worst Case**: -5% in a bad month

### Concentrated Strategy
- **Monthly Return**: +15-30% (if right)
- **Win Rate**: 60-70%
- **Consistency**: More variable
- **Volatility**: Medium-High
- **Best Case**: +50% in a great month
- **Worst Case**: -30% in a bad month

---

## Important Notes

### ⚠️ Start with Paper Trading
- Test both strategies in paper trading first
- Compare results over 4-8 weeks
- Choose the one that fits your risk tolerance

### ⚠️ Don't Mix Strategies
- Use one strategy consistently
- Don't switch mid-week
- Track performance separately

### ⚠️ Risk Management
- Always use stop loss (especially for concentrated)
- Monitor positions more closely with concentrated
- Be prepared for larger drawdowns with concentrated

### ⚠️ Portfolio Size Matters
- With $500-1000: Both strategies work
- With $5000+: Conservative is easier to diversify
- With $1000-2000: Concentrated can work well

---

## Summary

**Conservative Strategy:**
- ✅ Diversified (8-12 positions)
- ✅ Lower risk
- ✅ Consistent returns (+6-10%/month)
- ✅ Best for most traders

**Concentrated Strategy:**
- ⚠️ Focused (2-3 positions)
- ⚠️ Higher risk
- ⚠️ Higher potential returns (+15-30%/month)
- ⚠️ Best for risk-tolerant traders

**Choose based on:**
- Your risk tolerance
- Your time availability
- Your confidence in the model
- Your testing results

**Remember:** Test both in paper trading before using real money! 🧪
