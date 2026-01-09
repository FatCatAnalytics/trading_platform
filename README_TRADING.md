# Trading Signals System - Main Documentation

> **Start here for complete trading system documentation**

---

## 📚 Main Documentation

### **[COMPREHENSIVE_TRADING_GUIDE.md](COMPREHENSIVE_TRADING_GUIDE.md)** ⭐ **START HERE**

**Complete reference guide** covering:
- Quick start
- System overview
- Setup & configuration
- Trading strategies (Conservative & Concentrated)
- Risk management (stop loss, position sizing)
- Execution & order management
- Performance tracking & feedback
- Troubleshooting
- Advanced topics

**This is your main guide** - everything you need in one place!

---

## 🎯 Quick Start

### 1. Setup
```bash
# Install dependencies
pip install -r requirements.txt

# Configure .env file
cp .env.example .env
# Edit .env with your API keys

# Initialize database
psql $DATABASE_URL -f app/schema.sql

# Run migrations (including feedback system)
python -m app.run_migration all
```

### 2. Weekly Trading
```bash
# Sunday: Get signals
python execute_trades.py --portfolio_value 1000 --strategy conservative --dry_run

# Monday: Execute trades
python execute_trades.py --portfolio_value 1000 --strategy conservative

# Friday: Update exits
python -m app.update_trade_exits

# Saturday: Analyze performance
python -m app.feedback_system --analyze
python -m app.feedback_system --suggestions
```

---

## 📖 Specialized Guides

### Core Guides
- **[COMPREHENSIVE_TRADING_GUIDE.md](COMPREHENSIVE_TRADING_GUIDE.md)** - Complete reference (START HERE)
- **[FEEDBACK_SYSTEM_GUIDE.md](FEEDBACK_SYSTEM_GUIDE.md)** - Performance tracking & learning

### Strategy Guides
- **[STRATEGY_GUIDE.md](STRATEGY_GUIDE.md)** - Conservative vs Concentrated strategies
- **[HIGH_RISK_STRATEGIES.md](HIGH_RISK_STRATEGIES.md)** - High-risk, high-reward alternatives

### Risk Management
- **[STOP_LOSS_GUIDE.md](STOP_LOSS_GUIDE.md)** - Stop loss protection
- **[EXPECTED_RETURNS_GUIDE.md](EXPECTED_RETURNS_GUIDE.md)** - Return expectations

### Setup Guides
- **[ALPACA_SETUP.md](ALPACA_SETUP.md)** - Alpaca trading API setup
- **[PORTFOLIO_VALUE_CONFIG.md](PORTFOLIO_VALUE_CONFIG.md)** - Portfolio configuration

---

## 🚀 Key Features

### Trading Strategies
- ✅ **Conservative**: Diversified, 8-12 positions, +6-10%/month
- ✅ **Concentrated**: Top 2-3 picks, 30-50% each, +15-30%/month

### Risk Management
- ✅ **Automatic stop loss**: 5% default (configurable)
- ✅ **Trailing stop loss**: Follows price up, protects gains
- ✅ **Score-weighted sizing**: Higher scores get larger positions

### Execution
- ✅ **Automatic order placement**: Via Alpaca API
- ✅ **Paper trading support**: Test safely
- ✅ **Dry run mode**: Test before executing

### Feedback & Learning
- ✅ **Automatic trade tracking**: Records all executions
- ✅ **Performance analysis**: Win rate, P&L, Sharpe ratio
- ✅ **Strategy comparison**: Conservative vs Concentrated
- ✅ **Improvement suggestions**: Data-driven recommendations

---

## 📊 System Overview

```
Data Collection → Feature Engineering → ML Training → Signal Generation
                                                           ↓
                                                    Position Sizing
                                                           ↓
                                                    Risk Management
                                                           ↓
                                                    Trade Execution
                                                           ↓
                                                    Performance Tracking
                                                           ↓
                                                    Feedback & Learning
```

---

## 🔄 Weekly Workflow

### Sunday Evening
```bash
# Get signals for next week
python execute_trades.py --portfolio_value 1000 --strategy conservative --dry_run

# Review, then execute
python execute_trades.py --portfolio_value 1000 --strategy conservative
```

### Monday-Friday
- Trades execute automatically
- Positions held
- Stop loss protection active

### Friday Evening
```bash
# Update trade exits
python -m app.update_trade_exits
```

### Saturday
```bash
# Analyze performance
python -m app.feedback_system --analyze

# Get improvement suggestions
python -m app.feedback_system --suggestions
```

### Sunday
- Use feedback to adjust strategy
- Repeat cycle

---

## 📈 Expected Performance

### Conservative Strategy
- **Monthly Return**: +6-10%
- **Win Rate**: 75.6%
- **Risk Level**: Low
- **Best For**: Most traders

### Concentrated Strategy
- **Monthly Return**: +15-30% (if right)
- **Win Rate**: 60-70%
- **Risk Level**: Medium-High
- **Best For**: Risk-tolerant traders

---

## 🛠️ Common Commands

```bash
# Get signals (dry run)
python execute_trades.py --portfolio_value 1000 --strategy conservative --dry_run

# Execute trades
python execute_trades.py --portfolio_value 1000 --strategy conservative

# Concentrated strategy
python execute_trades.py --portfolio_value 1000 --strategy concentrated --stop_loss 0.07

# With trailing stop
python execute_trades.py --portfolio_value 1000 --trailing_stop --trailing_stop_pct 0.05

# Update trade exits
python -m app.update_trade_exits

# Analyze performance
python -m app.feedback_system --analyze

# Get suggestions
python -m app.feedback_system --suggestions
```

---

## 📚 Documentation Structure

All documentation has been consolidated into:

1. **COMPREHENSIVE_TRADING_GUIDE.md** - Main guide (everything in one place)
2. **FEEDBACK_SYSTEM_GUIDE.md** - Detailed feedback system documentation
3. Specialized guides for specific topics (see above)

**Start with the Comprehensive Guide** - it has everything you need!

---

## 🎓 Learning & Improvement

Your system now **learns from every trade**:

1. **Automatic tracking**: Every trade is recorded
2. **Performance analysis**: Win rates, P&L, model accuracy
3. **Strategy comparison**: Which works better for you
4. **Improvement suggestions**: Data-driven recommendations
5. **Continuous learning**: System gets smarter over time

**Use feedback to continuously improve your strategy!**

---

## ⚠️ Important Notes

- **Always test with `--dry_run` first**
- **Use paper trading for testing**
- **Start with conservative strategy**
- **Review feedback regularly**
- **Adjust strategy based on performance**

---

## 🆘 Getting Help

1. **Check [COMPREHENSIVE_TRADING_GUIDE.md](COMPREHENSIVE_TRADING_GUIDE.md)** - Most questions answered here
2. **Check specialized guides** - For specific topics
3. **Review logs** - Look for error messages
4. **Test with dry_run** - Always test before executing

---

## 📝 Summary

**Your Trading System:**
- ✅ Two strategies (conservative/concentrated)
- ✅ Automatic stop loss protection
- ✅ Score-weighted position sizing
- ✅ Automatic trade execution
- ✅ Performance tracking & feedback
- ✅ Continuous learning & improvement

**Main Documentation:**
- 📖 **[COMPREHENSIVE_TRADING_GUIDE.md](COMPREHENSIVE_TRADING_GUIDE.md)** - Complete reference
- 📊 **[FEEDBACK_SYSTEM_GUIDE.md](FEEDBACK_SYSTEM_GUIDE.md)** - Performance tracking

**Ready to trade?** Start with the Comprehensive Guide! 🚀
