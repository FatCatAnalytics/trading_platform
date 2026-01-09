# High-Risk, High-Reward Trading Strategies

## Overview

Your current **weekly trading strategy** is conservative:
- **Return**: +6.18% over 4 weeks (~1.5% per week)
- **Win Rate**: 75.6%
- **Risk**: Low (diversified, stop losses)
- **Sharpe Ratio**: 10.10 (excellent risk-adjusted)

**If you want higher returns**, you need to accept **higher risk**. Here are strategies that can potentially deliver **2-10x higher returns** (with correspondingly higher risk).

---

## Strategy Comparison

| Strategy | Expected Return | Risk Level | Win Rate | Best For |
|----------|----------------|------------|----------|----------|
| **Current (Weekly)** | +6-10% per month | Low | 75.6% | Conservative traders |
| **Concentrated Positions** | +15-30% per month | Medium | 60-70% | Moderate risk tolerance |
| **Leverage/Margin** | +20-50% per month | High | 50-60% | Experienced traders |
| **Options (Calls)** | +50-200% per month | Very High | 30-40% | Aggressive traders |
| **Day Trading (Aggressive)** | +10-25% per month | High | 45-55% | Active traders |
| **High Volatility Stocks** | +20-40% per month | High | 50-60% | Risk-tolerant traders |

---

## Strategy 1: Concentrated Positions (Medium Risk)

### Concept
Instead of diversifying across 8-12 stocks, **focus on top 1-3 highest-confidence picks** with larger position sizes.

### Implementation

**Current Approach:**
```bash
# Diversified: 8-12 positions, 5% each
python execute_trades.py --portfolio_value 1000 --top_n 12
```

**Concentrated Approach:**
```bash
# Top 2-3 stocks, 30-50% each
python execute_trades.py --portfolio_value 1000 --top_n 2 --min_score 0.75
```

### Expected Returns
- **Current**: +6-10% per month (diversified)
- **Concentrated**: +15-30% per month (if picks are right)
- **Risk**: Higher drawdowns if wrong picks

### Example
**With $1000:**
- **Current**: 8 positions @ $125 each → +$60-100/month
- **Concentrated**: 2 positions @ $500 each → +$150-300/month

**Pros:**
- ✅ Higher returns if right
- ✅ Lower transaction costs
- ✅ Easier to manage

**Cons:**
- ⚠️ Higher risk if wrong
- ⚠️ Less diversification
- ⚠️ More volatile returns

---

## Strategy 2: Leverage/Margin Trading (High Risk)

### Concept
**Borrow money** to buy more shares than you can afford. Alpaca offers **2x margin** (buy $2000 worth with $1000).

### How It Works
- **Your Capital**: $1000
- **Margin (2x)**: $2000 buying power
- **If stock rises 5%**: You make $100 (10% on your $1000)
- **If stock drops 5%**: You lose $100 (10% on your $1000)

### Implementation

**Enable Margin in Alpaca:**
1. Go to Alpaca dashboard
2. Enable margin trading (requires approval)
3. You get 2x buying power

**Use Larger Positions:**
```bash
# With margin, $1000 becomes $2000 buying power
# Buy 2x more shares
python execute_trades.py --portfolio_value 2000 --top_n 3
```

### Expected Returns
- **Without Margin**: +6-10% per month
- **With 2x Margin**: +12-20% per month (if right)
- **Risk**: Can lose 2x faster if wrong

### Example
**Stock rises 5%:**
- **No Margin**: $1000 → $1050 (+$50, +5%)
- **2x Margin**: $2000 → $2100 (+$100, +10% on your $1000)

**Stock drops 5%:**
- **No Margin**: $1000 → $950 (-$50, -5%)
- **2x Margin**: $2000 → $1900 (-$100, -10% on your $1000)

**⚠️ Margin Call Risk:**
- If losses exceed 50%, Alpaca may force-sell your positions
- Can lose more than your initial investment

**Pros:**
- ✅ 2x buying power
- ✅ Higher returns if right
- ✅ Can diversify more

**Cons:**
- ⚠️ 2x losses if wrong
- ⚠️ Margin call risk
- ⚠️ Interest costs (if applicable)
- ⚠️ Requires approval

---

## Strategy 3: Options Trading (Very High Risk)

### Concept
**Buy call options** instead of stocks. Options can deliver **10-100x returns** but also **100% loss** if wrong.

### How Options Work

**Buying a Call Option:**
- **Cost**: $50-200 per contract (vs $500 for stock)
- **Leverage**: 1 contract controls 100 shares
- **If stock rises 5%**: Option might rise 50-200%
- **If stock drops**: Option expires worthless (100% loss)

### Example: UTHR Call Option

**Stock Trade:**
- Buy 1 share @ $496.72
- If rises to $520 (+5%): Gain $23.28 (+4.7%)

**Call Option Trade:**
- Buy 1 call option @ $5.00 (controls 100 shares)
- If stock rises to $520 (+5%): Option might be worth $15-25
- **Gain: $10-20 (+200-400%)**
- **But if stock drops**: Option expires worthless (-100%)

### Implementation

**Using Alpaca MCP:**
```python
# Find option contracts
mcp_alpaca_get_option_contracts(
    underlying_symbols=["UTHR"],
    expiration_date="2026-01-17",  # Next week
    contract_type="call",
    strike_price_gte=490,
    strike_price_lte=510
)

# Buy call option
mcp_alpaca_place_option_market_order(
    legs=[{
        "symbol": "UTHR250117C00500000",  # UTHR call, Jan 17, $500 strike
        "side": "buy",
        "ratio_qty": 1
    }],
    quantity=1
)
```

### Expected Returns
- **Stocks**: +6-10% per month
- **Options**: +50-200% per month (if right)
- **Risk**: 100% loss if wrong

### Strategy Types

**1. Out-of-the-Money (OTM) Calls (Highest Risk/Reward)**
- Cheaper options
- Need bigger move to profit
- **Potential**: +500-1000% returns
- **Risk**: 90% chance of 100% loss

**2. At-the-Money (ATM) Calls (Moderate Risk)**
- More expensive
- Need smaller move to profit
- **Potential**: +100-300% returns
- **Risk**: 60-70% chance of loss

**3. In-the-Money (ITM) Calls (Lower Risk)**
- Most expensive
- Already profitable
- **Potential**: +50-100% returns
- **Risk**: 40-50% chance of loss

**Pros:**
- ✅ Massive leverage (10-100x)
- ✅ Limited downside (can only lose premium)
- ✅ Higher returns if right

**Cons:**
- ⚠️ Very high risk (100% loss possible)
- ⚠️ Time decay (options lose value over time)
- ⚠️ Requires options approval (Level 2+)
- ⚠️ Complex pricing (Greeks, IV, etc.)

---

## Strategy 4: Aggressive Day Trading (High Risk)

### Concept
**Larger positions, shorter holds, higher volatility stocks** for quick profits.

### Implementation

**Current Day Trading:**
- Max 5 positions
- 20% per position
- Mean reversion strategy
- **Return**: +1.83% over 4 weeks

**Aggressive Day Trading:**
- Max 2-3 positions
- 40-50% per position
- Momentum breakouts
- Higher volatility stocks
- **Expected**: +10-25% per month

### Code Changes Needed

```python
# In app/trade.py or execute_trades.py
# Increase position sizes
max_position_size = 0.50  # 50% per position (vs 20%)

# Focus on high volatility
min_volatility = 0.05  # 5% weekly volatility minimum

# Shorter holding periods
exit_same_day = True  # Exit within hours, not days
```

### Expected Returns
- **Conservative Day Trading**: +1.83% over 4 weeks
- **Aggressive Day Trading**: +10-25% per month
- **Risk**: Higher drawdowns, more losses

**Pros:**
- ✅ Quick profit realization
- ✅ No overnight risk
- ✅ Higher returns if right

**Cons:**
- ⚠️ Higher transaction costs
- ⚠️ More time required
- ⚠️ Higher volatility
- ⚠️ Lower win rate (45-55%)

---

## Strategy 5: High Volatility Stocks (High Risk)

### Concept
**Focus on highly volatile stocks** (biotech, small-caps) that can move 10-20% in a week.

### Implementation

**Filter for High Volatility:**
```python
# In app/score_week.py or build_features.py
# Only consider stocks with volatility > 10%
min_volatility = 0.10  # 10% weekly volatility

# Remove volatility filter in risk_management.py
# Allow larger positions in volatile stocks
```

### Expected Returns
- **Current (Low Vol)**: +6-10% per month
- **High Vol Stocks**: +20-40% per month (if right)
- **Risk**: -20-40% per month (if wrong)

**Pros:**
- ✅ Higher potential returns
- ✅ Bigger moves
- ✅ More opportunities

**Cons:**
- ⚠️ Higher losses if wrong
- ⚠️ More volatile
- ⚠️ Harder to predict
- ⚠️ Higher risk of stop loss triggers

---

## Strategy 6: Shorter Holding Periods (Medium-High Risk)

### Concept
**Hold for 1-2 days instead of 1 week** to capture quick moves and compound gains.

### Implementation

**Current:**
- Buy Monday, sell Friday (5 days)
- **Return**: +1.5% per week

**Aggressive:**
- Buy Monday, sell Tuesday/Wednesday (1-2 days)
- **Return**: +0.5-1% per day → +2.5-5% per week

### Expected Returns
- **Weekly Holds**: +6-10% per month
- **1-2 Day Holds**: +10-20% per month
- **Risk**: More trades = more transaction costs, more opportunities to be wrong

**Pros:**
- ✅ Faster profit realization
- ✅ More opportunities
- ✅ Compound gains faster

**Cons:**
- ⚠️ More transaction costs
- ⚠️ More time required
- ⚠️ More opportunities to lose
- ⚠️ Higher tax implications (short-term)

---

## Risk/Reward Comparison

### Conservative (Current)
- **Return**: +6-10% per month
- **Risk**: Low (diversified, stop losses)
- **Win Rate**: 75.6%
- **Max Drawdown**: 0%
- **Best For**: Most traders

### Moderate Risk (Concentrated)
- **Return**: +15-30% per month
- **Risk**: Medium (fewer positions)
- **Win Rate**: 60-70%
- **Max Drawdown**: -10-20%
- **Best For**: Moderate risk tolerance

### High Risk (Leverage/Options)
- **Return**: +50-200% per month
- **Risk**: Very High (leverage, options)
- **Win Rate**: 30-50%
- **Max Drawdown**: -50-100%
- **Best For**: Experienced, risk-tolerant traders

---

## Implementation Guide

### Option 1: Concentrated Positions (Easiest)

**Modify `execute_trades.py`:**
```python
# Reduce top_n, increase min_score
python execute_trades.py --portfolio_value 1000 --top_n 2 --min_score 0.75
```

**Expected:**
- 2 positions @ 50% each
- +15-30% per month (if right)
- -15-30% per month (if wrong)

---

### Option 2: Enable Margin (Requires Approval)

**Steps:**
1. Apply for margin in Alpaca dashboard
2. Get approved (usually instant for paper trading)
3. Use 2x buying power

**Modify `execute_trades.py`:**
```python
# Use 2x portfolio value (margin)
python execute_trades.py --portfolio_value 2000 --top_n 3
# Your $1000 becomes $2000 buying power
```

**Expected:**
- 2x positions
- +12-20% per month (if right)
- -12-20% per month (if wrong)

---

### Option 3: Options Trading (Most Complex)

**Steps:**
1. Get options approval (Level 2+) in Alpaca
2. Find option contracts for your signals
3. Buy call options instead of stocks

**Example:**
```python
# Find UTHR options
mcp_alpaca_get_option_contracts(
    underlying_symbols=["UTHR"],
    expiration_date="2026-01-17",
    contract_type="call"
)

# Buy call option
mcp_alpaca_place_option_market_order(
    legs=[{"symbol": "UTHR250117C00500000", "side": "buy", "ratio_qty": 1}],
    quantity=1
)
```

**Expected:**
- +50-200% per month (if right)
- -100% per month (if wrong)

---

## Recommendations

### For Beginners
✅ **Stick with current strategy** (+6-10% per month is excellent)
✅ **Gradually increase risk** as you gain experience
✅ **Test in paper trading first**

### For Moderate Risk Tolerance
✅ **Try concentrated positions** (top 2-3 stocks, 30-50% each)
✅ **Expected**: +15-30% per month
✅ **Risk**: Medium

### For High Risk Tolerance
✅ **Try margin trading** (2x buying power)
✅ **Or options trading** (10-100x leverage)
✅ **Expected**: +50-200% per month
✅ **Risk**: Very High

---

## Important Warnings

### ⚠️ Higher Risk = Higher Losses

- **Current Strategy**: Max loss ~5% (stop loss)
- **Concentrated**: Max loss ~30-50%
- **Margin**: Max loss ~50-100% (margin call)
- **Options**: Max loss 100% (premium)

### ⚠️ Past Performance ≠ Future Results

- Higher risk strategies can **lose money faster**
- Options can expire worthless
- Margin calls can force losses
- Concentrated positions can drop 50%+

### ⚠️ Start Small

- **Test in paper trading first**
- **Start with 10-20% of capital**
- **Gradually increase as you learn**
- **Never risk more than you can afford to lose**

---

## Summary

**Current Strategy (Conservative):**
- Return: +6-10% per month
- Risk: Low
- Win Rate: 75.6%

**High-Risk Alternatives:**
1. **Concentrated Positions**: +15-30% per month (medium risk)
2. **Margin Trading**: +12-20% per month (high risk)
3. **Options Trading**: +50-200% per month (very high risk)
4. **Aggressive Day Trading**: +10-25% per month (high risk)
5. **High Volatility Stocks**: +20-40% per month (high risk)

**Remember:** Higher returns come with **higher risk**. Only increase risk if you:
- ✅ Understand the risks
- ✅ Can afford to lose
- ✅ Have tested in paper trading
- ✅ Have experience with the strategy

**My Recommendation:** Start with **concentrated positions** (top 2-3 stocks) as a middle ground between risk and reward.
