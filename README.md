# Trading Signals Platform

A Python-based weekly stock signals system for US equities (NYSE/NASDAQ). Generates LONG signals every Sunday 18:00 Europe/London for the upcoming trading week.

## Features

- **Data Ingestion**: Prices from Yahoo Finance, news/sentiment from Finnhub
- **ML Pipeline**: LogisticRegression baseline with ensemble models
- **PostgreSQL Database**: Neon cloud with SSL
- **Weekly Reports**: CSV + HTML output
- **Trade Execution**: Alpaca API integration
- **Feedback System**: Learn from trade outcomes to improve models
- **Model Learning**: Compare models, analyze accuracy, generate improvements

## Tech Stack

- Python 3.11+
- PostgreSQL (Neon cloud)
- SQLAlchemy 2.0
- pandas, scikit-learn
- structlog for logging
- Alpaca API for trading

## Quick Start

### 1. Clone Repository

```bash
git clone <your-repo-url>
cd Trading-Platform
```

### 2. Setup Environment

```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Setup environment variables
cp .env.example .env
# Edit .env with your API keys and database credentials
```

### 3. Database Setup

```bash
# Initialize database schema
psql $DATABASE_URL -f app/schema.sql

# Run migrations (if any)
psql $DATABASE_URL -f app/migrations/add_trade_feedback.sql
```

### 4. Verify Setup

```bash
# Check configuration
python -m app.config

# Test database connection
python -m app.db
```

## Usage

### Data Ingestion

```bash
# Ingest prices (1 year of data)
python -m app.ingest_prices --lookback_days 365

# Ingest news
python -m app.ingest_news --lookback_days 8

# Enrich news with sentiment
python -m app.enrich_news --lookback_days 8
```

### Feature Engineering

```bash
# Build features for training
python -m app.build_features --weeks_back 12

# Build features for next week (no labels)
python -m app.build_features --single_week 2026-01-12 --no_labels
```

### Model Training

```bash
# Train model
python -m app.train --min_weeks 12

# Train with specific parameters
python -m app.train --min_weeks 12 --use_ensemble
```

### Weekly Scoring

```bash
# Score next week
python -m app.score_week --top_n 25

# Score with sentiment filter
python -m app.score_week --top_n 25 --min_sentiment -0.2

# Score specific week
python -m app.score_week --week_start 2026-01-12 --top_n 25
```

### Trade Execution

```bash
# Dry run (preview trades)
python execute_trades.py --dry_run --top_n 25

# Execute trades
python execute_trades.py --top_n 25 --strategy concentrated
```

### Weekly Review & Learning

```bash
# Run complete weekly review
python -m app.weekly_review --week 2026-01-05

# Analyze model performance
python -m app.model_learning --compare --accuracy --learn --suggestions

# Update trade exits
python -m app.update_trade_exits --week 2026-01-05
```

## Project Structure

```
Trading-Platform/
├── app/
│   ├── __init__.py
│   ├── config.py              # Configuration and constants
│   ├── db.py                  # Database helpers
│   ├── models.py              # SQLAlchemy ORM models
│   ├── schema.sql             # Database DDL
│   ├── utils.py               # Shared utilities
│   ├── clients/
│   │   ├── marketstack.py     # Marketstack API client
│   │   └── finnhub.py         # Finnhub API client
│   ├── ingest_prices.py        # Price ingestion
│   ├── ingest_news.py          # News ingestion
│   ├── enrich_news.py          # News enrichment
│   ├── build_features.py       # Feature engineering
│   ├── train.py                # Model training
│   ├── score_week.py           # Weekly scoring
│   ├── render_report.py        # Report generation
│   ├── update_trade_exits.py   # Update trade exits
│   ├── analyze_week_performance.py  # Performance analysis
│   ├── weekly_review.py        # Automated weekly review
│   ├── model_learning.py       # Model comparison & learning
│   └── feedback_system.py      # Trade feedback system
├── artifacts/                  # Model artifacts (gitignored)
├── reports/                    # Generated reports (gitignored)
├── .env.example               # Environment template
├── requirements.txt           # Python dependencies
├── tickers.txt                # Universe of tickers
├── sector_map.csv             # Sector/industry mapping
├── execute_trades.py          # Trade execution script
└── README.md                  # This file
```

## Configuration

Key environment variables (see `.env.example`):

- `DATABASE_URL`: PostgreSQL connection string
- `FINNHUB_API_KEY`: Finnhub API key
- `ALPACA_API_KEY`: Alpaca API key
- `ALPACA_SECRET_KEY`: Alpaca secret key
- `ALPACA_BASE_URL`: Alpaca base URL (paper/live)

## Documentation

- [AGENTS.md](AGENTS.md) - AI agent instructions
- [COMPREHENSIVE_TRADING_GUIDE.md](COMPREHENSIVE_TRADING_GUIDE.md) - Complete trading guide
- [FEEDBACK_SYSTEM_GUIDE.md](FEEDBACK_SYSTEM_GUIDE.md) - Feedback system usage
- [MODEL_LEARNING_GUIDE.md](MODEL_LEARNING_GUIDE.md) - Model learning & comparison
- [STOP_LOSS_GUIDE.md](STOP_LOSS_GUIDE.md) - Stop loss strategies

## Industry Filtering

The system filters stocks by industry:

**ALLOWED**: Biotechnology, Pharmaceuticals, Software, Cybersecurity, Shipping, Oil & Gas, Banks, Finance

**EXCLUDED**: Retail, China ADRs, Crypto/Blockchain, SPACs, Mining, Meme stocks

## Testing

```bash
# Run all tests
pytest tests/ -v

# Run with coverage
pytest tests/ --cov=app --cov-report=html
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests if applicable
5. Submit a pull request

## License

[Add your license here]

## Disclaimer

This software is for educational purposes only. Trading stocks involves risk. Past performance does not guarantee future results. Always do your own research and never invest more than you can afford to lose.

## Support

For issues and questions, please open an issue on GitHub.
