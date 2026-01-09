# Alpaca Trading Setup

## Quick Setup

### Step 1: Install Dependencies

```bash
pip install -r requirements.txt
```

This will install `alpaca-trade-api>=3.1.1`.

---

### Step 2: Get Alpaca API Credentials

1. **Sign up for Alpaca** (if you haven't):
   - Go to https://alpaca.markets/
   - Create a free account
   - Paper trading is free and recommended for testing

2. **Get your API keys**:
   - Log into Alpaca dashboard
   - Go to **Paper Trading** (recommended) or **Live Trading**
   - Navigate to **API Keys** section
   - Generate new API keys or use existing ones
   - You'll get:
     - **API Key ID** (starts with `PK...` for paper, `AK...` for live)
     - **Secret Key** (long random string)

---

### Step 3: Add Credentials to .env

Add these lines to your `.env` file:

```bash
# Alpaca Trading API
ALPACA_API_KEY=your_api_key_here
ALPACA_SECRET_KEY=your_secret_key_here
ALPACA_PAPER_TRADING=true  # Set to false for live trading
ALPACA_BASE_URL=https://paper-api.alpaca.markets  # Only needed if different from default
```

**Example:**
```bash
ALPACA_API_KEY=PK1234567890abcdef
ALPACA_SECRET_KEY=abc123def456ghi789jkl012mno345pqr678stu901vwx234yz
ALPACA_PAPER_TRADING=true
```

---

### Step 4: Test the Connection

```bash
# Test with dry run (no actual orders)
python execute_trades.py --portfolio_value 1000 --top_n 3 --dry_run

# If credentials are set, you'll see:
# ✓ Alpaca client initialized (paper=True)
```

---

## Paper Trading vs Live Trading

### Paper Trading (Recommended for Testing)
- ✅ **Free** - No real money at risk
- ✅ **Real-time data** - Free real-time market data
- ✅ **Full API access** - All features available
- ✅ **Perfect for testing** - Test your strategy safely

**Configuration:**
```bash
ALPACA_PAPER_TRADING=true
ALPACA_BASE_URL=https://paper-api.alpaca.markets
```

### Live Trading (Real Money)
- ⚠️ **Real money** - Actual funds at risk
- ⚠️ **Requires funding** - Need to deposit money
- ⚠️ **Market data fees** - May require subscription for real-time data
- ✅ **Real execution** - Actual trades in the market

**Configuration:**
```bash
ALPACA_PAPER_TRADING=false
ALPACA_BASE_URL=https://api.alpaca.markets
```

---

## Usage

### Dry Run (Test Without Executing)

```bash
python execute_trades.py --portfolio_value 1000 --top_n 3 --dry_run
```

**Output:**
```
GETTING WEEKLY TRADING SIGNALS
======================================================================
2 signals above threshold 0.6:
ticker    score  shares  position_value
  UTHR    0.809  1       $496.72
  VRTX    0.769  1       $452.13

[DRY RUN] Would execute the above trades
Run without --dry_run to actually execute
```

---

### Execute Orders (Real Execution)

```bash
python execute_trades.py --portfolio_value 1000 --top_n 3
```

**Output (with Alpaca configured):**
```
GETTING WEEKLY TRADING SIGNALS
======================================================================
2 signals above threshold 0.6:
ticker    score  shares  position_value
  UTHR    0.809  1       $496.72
  VRTX    0.769  1       $452.13

EXECUTING TRADES
======================================================================
Placing order: UTHR - 1 shares @ market...
✓ UTHR: 1 shares @ market
  Position Value: $496.72
  Order ID: e31949c8-ac46-43ce-ab64-2c160d1f20df
  Status: ACCEPTED
  [PAPER TRADING MODE]

Placing order: VRTX - 1 shares @ market...
✓ VRTX: 1 shares @ market
  Position Value: $452.13
  Order ID: 8a760f16-d8e1-4267-b4e8-47214ac1341e
  Status: ACCEPTED
  [PAPER TRADING MODE]

======================================================================
EXECUTION SUMMARY
======================================================================
Executed: 2
Failed: 0
Total: 2

Total Position Value: $948.85
Portfolio Allocation: 94.9%
```

---

## Troubleshooting

### Error: "Alpaca credentials not configured"

**Solution:**
1. Check that `.env` file exists in project root
2. Verify `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` are set
3. Restart your terminal/IDE after adding credentials

---

### Error: "Invalid API credentials"

**Solution:**
1. Verify your API keys are correct (no extra spaces)
2. Check if you're using paper trading keys with live trading URL (or vice versa)
3. Regenerate API keys in Alpaca dashboard if needed

---

### Error: "alpaca-trade-api not installed"

**Solution:**
```bash
pip install alpaca-trade-api>=3.1.1
# Or
pip install -r requirements.txt
```

---

### Orders Not Executing

**Check:**
1. Is the market open? (Orders queue if market is closed)
2. Do you have sufficient buying power?
3. Are you in paper trading mode? (Check order status in Alpaca dashboard)

---

## Security Best Practices

1. **Never commit `.env` file** - It's already in `.gitignore`
2. **Use paper trading for testing** - Set `ALPACA_PAPER_TRADING=true`
3. **Rotate API keys regularly** - Especially if shared or exposed
4. **Use environment variables** - Never hardcode credentials in code
5. **Limit API key permissions** - Only grant necessary permissions

---

## Next Steps

1. ✅ Set up Alpaca credentials in `.env`
2. ✅ Test with `--dry_run` first
3. ✅ Execute with paper trading
4. ✅ Monitor orders in Alpaca dashboard
5. ✅ When ready, switch to live trading (with caution!)

---

## Example .env File

```bash
# Database
DATABASE_URL=postgresql://user:pass@host/db?sslmode=require

# API Keys
MARKETSTACK_API_KEY=your_marketstack_key
FINNHUB_API_KEY=your_finnhub_key
GROQ_API_KEY=your_groq_key

# Alpaca Trading
ALPACA_API_KEY=PK1234567890abcdef
ALPACA_SECRET_KEY=abc123def456ghi789jkl012mno345pqr678stu901vwx234yz
ALPACA_PAPER_TRADING=true
ALPACA_BASE_URL=https://paper-api.alpaca.markets

# Trading Settings
DEFAULT_PORTFOLIO_VALUE=1000.0
```

---

## Summary

✅ **`execute_trades.py` now automatically executes orders** when:
- Alpaca credentials are configured in `.env`
- `--dry_run` flag is NOT used
- Script runs successfully

**To execute your signals:**
```bash
python execute_trades.py --portfolio_value 1000 --top_n 3
```

The script will:
1. Get weekly trading signals
2. Filter by minimum score
3. Calculate position sizes
4. **Automatically place orders via Alpaca API**
5. Log all executions

No manual intervention needed! 🚀
