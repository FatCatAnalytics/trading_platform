# Portfolio Value Configuration

## How to Set Your Portfolio Value

### Option 1: Command Line (Recommended)

**Set portfolio value when running commands:**

```bash
# $1000 portfolio
python -m app.trade --mode weekly --top_n 3 --portfolio_value 1000

# $500 portfolio
python -m app.trade --mode weekly --top_n 2 --portfolio_value 500

# $5000 portfolio
python -m app.trade --mode weekly --top_n 10 --portfolio_value 5000
```

---

### Option 2: Environment Variable (Persistent)

**Set default portfolio value in `.env` file:**

```bash
# Add to your .env file
DEFAULT_PORTFOLIO_VALUE=1000
```

Then you can run without specifying:
```bash
# Uses $1000 from .env
python -m app.trade --mode weekly --top_n 3
```

**Or override when needed:**
```bash
# Override to $2000 for this run
python -m app.trade --mode weekly --top_n 5 --portfolio_value 2000
```

---

## Position Sizing by Portfolio Size

The system automatically adjusts position sizes based on your portfolio value:

### Small Budgets (< $1000)
- **Max position size**: 50% per stock
- **Recommended**: 1-2 stocks
- **Example**: $500 → 50% = $250 per position

### Medium Budgets ($1000-$2000)
- **Max position size**: 30% per stock
- **Recommended**: 2-3 stocks
- **Example**: $1000 → 30% = $300 per position

### Large Budgets ($2000+)
- **Max position size**: 5% per stock (standard)
- **Recommended**: 5-25 stocks
- **Example**: $5000 → 5% = $250 per position

---

## Examples

### $1000 Portfolio

```bash
# Get top 3 stocks
python -m app.trade --mode weekly --top_n 3 --portfolio_value 1000 --min_score 0.6
```

**Expected output:**
```
ticker    score  position_size  shares  position_value
  UTHR    0.809  30.0%          1       $300.00
  VRTX    0.769  28.0%          1       $280.00
  LLY     0.737  26.0%          1       $260.00

Total: $840 invested (84% allocation)
```

### $500 Portfolio

```bash
# Get top 2 stocks
python -m app.trade --mode weekly --top_n 2 --portfolio_value 500 --min_score 0.7
```

**Expected output:**
```
ticker    score  position_size  shares  position_value
  UTHR    0.809  50.0%          1       $250.00
  VRTX    0.769  45.2%          1       $226.00

Total: $476 invested (95% allocation)
```

### $5000 Portfolio

```bash
# Get top 10 stocks
python -m app.trade --mode weekly --top_n 10 --portfolio_value 5000 --min_score 0.6
```

**Expected output:**
```
ticker    score  position_size  shares  position_value
  UTHR    0.809  5.0%           1       $250.00
  VRTX    0.769  4.5%           1       $225.00
  LLY     0.737  4.2%           1       $210.00
  ...

Total: ~$2000 invested (40% allocation)
```

---

## Quick Reference

### Set Default in .env
```bash
DEFAULT_PORTFOLIO_VALUE=1000
```

### Use in Commands
```bash
# Trading signals
python -m app.trade --mode weekly --portfolio_value 1000

# Backtesting
python -m app.backtest_weekly_trading --budget 1000

# Execution script
python execute_trades.py --portfolio_value 1000
```

---

## Summary

✅ **Portfolio value is fully adjustable** via:
- Command line: `--portfolio_value 1000`
- Environment variable: `DEFAULT_PORTFOLIO_VALUE=1000` in `.env`

✅ **Position sizes auto-adjust** based on portfolio size:
- Small budgets: Larger positions (30-50%)
- Large budgets: Standard positions (5%)

✅ **Works with any amount**: $100, $500, $1000, $5000, $10000+

Just specify `--portfolio_value` when running commands!
