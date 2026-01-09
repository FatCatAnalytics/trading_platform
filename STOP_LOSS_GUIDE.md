# Stop Loss Protection Guide

## Overview

Your trading system now **automatically places stop loss orders** to protect you from big drops! 🛡️

When you buy a stock, the system automatically places a protective stop loss order that will:
- **Sell automatically** if the price drops by your specified percentage
- **Limit your losses** to a maximum amount per trade
- **Protect your portfolio** from catastrophic drops

---

## How It Works

### Fixed Stop Loss (Default)

**What it does:**
- Sets a fixed price where you'll sell if the stock drops
- Example: Buy at $100, 5% stop loss = sell at $95
- Protects you from losses beyond your threshold

**Example:**
```
Buy: UTHR @ $496.72
Stop Loss: 5% @ $471.88
→ If price drops to $471.88, automatically sell to limit loss to ~$25
```

### Trailing Stop Loss (Optional)

**What it does:**
- Follows the price UP as it rises
- Protects your gains while letting profits run
- Example: 3% trailing stop on a $100 stock
  - If price goes to $110, stop moves to $106.70
  - If price goes to $120, stop moves to $116.40
  - If price drops back, you're protected at the highest point

**Example:**
```
Buy: UTHR @ $496.72
Trailing Stop: 3%
→ If price goes to $550, stop moves to $533.50
→ If price drops to $533.50, sell and lock in ~$37 profit
```

---

## Configuration

### Default Settings

In your `.env` file:
```bash
# Stop Loss Protection (defaults)
DEFAULT_STOP_LOSS_PCT=0.05          # 5% fixed stop loss
DEFAULT_TRAILING_STOP_PCT=0.03     # 3% trailing stop
```

### Command Line Options

**Fixed Stop Loss (5%):**
```bash
python execute_trades.py --portfolio_value 1000 --stop_loss 0.05
```

**Custom Stop Loss (10%):**
```bash
python execute_trades.py --portfolio_value 1000 --stop_loss 0.10
```

**Trailing Stop Loss (3%):**
```bash
python execute_trades.py --portfolio_value 1000 --trailing_stop --trailing_stop_pct 0.03
```

**No Stop Loss (Not Recommended!):**
```bash
python execute_trades.py --portfolio_value 1000 --stop_loss 0
```

---

## Example Output

When you execute trades with stop loss:

```
EXECUTING TRADES
======================================================================
Placing order: UTHR - 1 shares @ market...
✓ UTHR: 1 shares @ market
  Position Value: $496.72
  Entry Price: $496.72
  Order ID: e31949c8-ac46-43ce-ab64-2c160d1f20df
  Status: ACCEPTED
  🛡️  Stop Loss: 5.0% @ $471.88 (Order ID: 8a760f16-d8e1-4267-b4e8-47214ac1341e)
  [PAPER TRADING MODE]

Placing order: VRTX - 1 shares @ market...
✓ VRTX: 1 shares @ market
  Position Value: $452.13
  Entry Price: $452.13
  Order ID: 9b871c27-e9f2-5378-c5d9-58325bd245f0
  Status: ACCEPTED
  🛡️  Trailing Stop Loss: 3.0% (Order ID: 1c982d38-f0a3-6489-d6ea-69436ce356g1)
  [PAPER TRADING MODE]
```

---

## Stop Loss Strategies

### Conservative (Recommended for Beginners)
- **Fixed Stop Loss: 5%**
- Protects against major drops
- Good for volatile stocks
- Limits losses to manageable amounts

```bash
python execute_trades.py --portfolio_value 1000 --stop_loss 0.05
```

### Moderate Risk
- **Fixed Stop Loss: 7-8%**
- Gives stocks more room to move
- Better for less volatile stocks
- Still protects against big drops

```bash
python execute_trades.py --portfolio_value 1000 --stop_loss 0.08
```

### Aggressive (Let Profits Run)
- **Trailing Stop: 3-5%**
- Protects gains while letting winners run
- Best for trending markets
- Requires more active monitoring

```bash
python execute_trades.py --portfolio_value 1000 --trailing_stop --trailing_stop_pct 0.03
```

### Very Conservative
- **Fixed Stop Loss: 3%**
- Tight stop loss
- Quick exit on small drops
- May get stopped out on normal volatility

```bash
python execute_trades.py --portfolio_value 1000 --stop_loss 0.03
```

---

## How Stop Loss Orders Work

### Fixed Stop Loss Order

1. **You buy** UTHR at $496.72
2. **System places** a stop loss order at $471.88 (5% below)
3. **If price drops** to $471.88, order becomes a market order
4. **Stock is sold** automatically at market price
5. **Your loss is limited** to ~5% (plus slippage)

**Important:** Stop loss orders are **GTC (Good Until Cancelled)**, so they stay active until:
- The stop price is hit (order executes)
- You manually cancel it
- The position is closed

### Trailing Stop Loss Order

1. **You buy** UTHR at $496.72
2. **System places** a trailing stop order (3% trailing)
3. **If price goes to $550**, stop moves to $533.50
4. **If price goes to $600**, stop moves to $582.00
5. **If price drops** to $533.50, order executes
6. **You lock in** the profit from the highest point

---

## Important Notes

### ⚠️ Stop Loss Limitations

1. **Gap Risk**: If a stock gaps down overnight, your stop loss may execute at a much lower price than expected
   - Example: Stop at $471.88, but stock opens at $450 → you sell at $450

2. **Volatility**: Very volatile stocks may hit stop losses on normal price swings
   - Consider wider stops (7-10%) for volatile stocks

3. **Market Hours**: Stop loss orders are active during market hours
   - After-hours gaps can bypass stops

4. **Slippage**: Stop orders become market orders when triggered
   - You may sell slightly below your stop price

### ✅ Best Practices

1. **Always use stop loss** - Don't trade without protection
2. **Adjust for volatility** - More volatile stocks need wider stops
3. **Monitor positions** - Check if stops are still appropriate
4. **Paper trade first** - Test your stop loss strategy in paper trading
5. **Review regularly** - Adjust stops as positions move in your favor

---

## Managing Stop Loss Orders

### View Your Stop Loss Orders

In Alpaca dashboard:
- Go to **Orders** → **Open Orders**
- Look for orders with type "STOP" or "TRAILING_STOP"
- These are your protective stop loss orders

### Cancel a Stop Loss

If you want to remove stop loss protection:
1. Go to Alpaca dashboard
2. Find the stop loss order
3. Click "Cancel"

**⚠️ Warning:** Cancelling stop loss removes protection. Only do this if you have a good reason.

### Adjust Stop Loss

To adjust your stop loss:
1. Cancel the existing stop loss order
2. Place a new stop loss order with updated price/percentage

Or use Alpaca's bracket orders to set take profit + stop loss together.

---

## Example Scenarios

### Scenario 1: Stock Drops Immediately

```
Day 1: Buy UTHR @ $496.72, Stop Loss @ $471.88 (5%)
Day 2: Stock drops to $470 → Stop loss triggers → Sell @ ~$470
Result: Loss of ~$26.72 (5.4%) - Limited loss, protected!
```

### Scenario 2: Stock Rises Then Drops (Trailing Stop)

```
Day 1: Buy UTHR @ $496.72, Trailing Stop 3%
Day 2: Stock rises to $550 → Stop moves to $533.50
Day 3: Stock drops to $533 → Stop loss triggers → Sell @ ~$533
Result: Profit of ~$36.28 (7.3%) - Locked in gains!
```

### Scenario 3: Stock Rises Continuously (Trailing Stop)

```
Day 1: Buy UTHR @ $496.72, Trailing Stop 3%
Day 2: Stock rises to $550 → Stop @ $533.50
Day 3: Stock rises to $600 → Stop @ $582.00
Day 4: Stock rises to $650 → Stop @ $630.50
Day 5: Stock drops to $630 → Stop triggers → Sell @ ~$630
Result: Profit of ~$133.28 (26.8%) - Maximum profit captured!
```

---

## Summary

✅ **Stop loss is now automatic** - Every buy order gets a protective stop loss

✅ **Configurable** - Set your own stop loss percentage

✅ **Two types** - Fixed stop loss or trailing stop loss

✅ **Protects your portfolio** - Limits losses to your specified percentage

✅ **GTC orders** - Stop losses stay active until triggered or cancelled

**Recommended:** Start with 5% fixed stop loss, then experiment with trailing stops as you gain experience.

---

## Quick Reference

```bash
# Default (5% fixed stop loss)
python execute_trades.py --portfolio_value 1000

# Custom stop loss (10%)
python execute_trades.py --portfolio_value 1000 --stop_loss 0.10

# Trailing stop (3%)
python execute_trades.py --portfolio_value 1000 --trailing_stop --trailing_stop_pct 0.03

# No stop loss (NOT RECOMMENDED)
python execute_trades.py --portfolio_value 1000 --stop_loss 0
```

**Remember:** Stop loss protection is your safety net. Always use it! 🛡️
