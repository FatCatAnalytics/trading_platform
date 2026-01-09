# AGENTS.md - Trading Signals Project

> This file provides context and instructions for AI coding agents working on this project.
> Supported by: Cursor, OpenAI Codex, Google Jules, Amp, and other AI coding assistants.

## Project Overview

A Python-based weekly stock signals system for US equities (NYSE/NASDAQ). Generates LONG signals every Sunday 18:00 Europe/London for the upcoming trading week.

**Key Components:**
- Data ingestion from Marketstack (prices) and Finnhub (news/sentiment)
- PostgreSQL database (Neon cloud)
- ML pipeline with LogisticRegression baseline
- Weekly reports (CSV + HTML)
- n8n workflow orchestration

## Dev Environment Setup

```bash
# Create virtual environment
python -m venv venv
source venv/bin/activate  # or `venv\Scripts\activate` on Windows

# Install dependencies
pip install -r requirements.txt

# Set up environment
cp .env.example .env
# Edit .env with your API keys and database credentials

# Initialize database
psql $DATABASE_URL -f app/schema.sql

# Verify setup
python -m app.config  # Should show "Configuration loaded"
python -m app.db      # Should show "Connection successful"
```

## Build & Run Commands

```bash
# Run individual pipeline steps
python -m app.ingest_prices --lookback_days 90
python -m app.ingest_news --lookback_days 8
python -m app.enrich_news --lookback_days 8
python -m app.build_features --weeks_back 8
python -m app.train --min_weeks 12
python -m app.score_week --top_n 25
python -m app.render_report --top_n 25

# Run full pipeline
python -m app.run_all

# Run tests
pytest tests/ -v
pytest tests/ -v --cov=app
```

## Code Style & Conventions

### Python Standards
- Python 3.11+ required
- Use type hints for ALL function signatures
- Follow PEP 8 with max line length 100
- Use `ruff` for linting, `black` for formatting
- Docstrings required for all public functions (Google style)

### Naming Conventions
```python
# Functions and variables: snake_case
def calculate_sentiment_score(text: str) -> float:
    avg_score = 0.0
    
# Classes: PascalCase
class MarketstackClient:
    
# Constants: UPPER_SNAKE_CASE
MAX_RETRIES = 3
DEFAULT_LOOKBACK_DAYS = 90

# Private/internal: prefix with underscore
def _internal_helper():
```

### Datetime Handling (CRITICAL)
```python
from datetime import date, datetime
from zoneinfo import ZoneInfo

LONDON_TZ = ZoneInfo("Europe/London")

# ALL datetimes must be timezone-aware
now = datetime.now(LONDON_TZ)

# Week boundaries
def get_week_start(dt: date) -> date:
    """Monday of the week containing dt."""
    return dt - timedelta(days=dt.weekday())
```

### Database Operations
```python
# Always use context managers
with get_session() as session:
    session.execute(stmt)

# Always use upsert for idempotency
stmt = insert(table).values(records)
stmt = stmt.on_conflict_do_update(
    index_elements=['ticker', 'date'],
    set_={col: stmt.excluded[col] for col in update_cols}
)

# Never use raw string interpolation - use parameterized queries
```

### API Calls
```python
from tenacity import retry, stop_after_attempt, wait_exponential

@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def api_call():
    # All external API calls must have retry logic
    pass
```

### Logging
```python
import structlog
logger = structlog.get_logger()

# Include context in log messages
logger.info("prices_ingested", ticker=ticker, count=len(df), date_range=f"{start}-{end}")
logger.error("api_failed", ticker=ticker, error=str(e), attempt=attempt)
```

## Testing

```bash
# Run all tests
pytest tests/ -v

# Run with coverage
pytest tests/ --cov=app --cov-report=html

# Run specific test file
pytest tests/test_ingest_prices.py -v

# Run tests matching pattern
pytest tests/ -k "test_sentiment" -v
```

### Test Structure
```
tests/
├── conftest.py           # Shared fixtures
├── test_config.py        # Configuration tests
├── test_db.py            # Database helper tests
├── test_ingest_prices.py # Price ingestion tests
├── test_ingest_news.py   # News ingestion tests
├── test_build_features.py # Feature engineering tests
└── test_train.py         # Model training tests
```

## Industry Filtering Rules

### ALLOWED Industries
- Biotechnology, Pharmaceuticals, Health Care Technology
- Application Software, Infrastructure Software, Systems Software
- Cybersecurity (small-cap preferred)
- Marine Shipping, Trucking, Logistics
- Oil & Gas Equipment & Services
- Regional Banks, Specialty Finance, Payment Services

### EXCLUDED (Filter Out)
- Retail / Consumer Discretionary
- China-based ADRs (country = 'CN' or 'HK')
- Crypto/Blockchain related
- SPACs (name contains 'Acquisition')
- Mining exploration companies
- Meme stocks (GME, AMC, etc.)

## Feature Engineering - No Lookahead Bias

**CRITICAL**: All features must be computed strictly from data available at prediction time.

```python
# For week starting Monday Jan 6:
# - "prior week" = Mon Dec 30 - Fri Jan 3
# - Only use data through Sunday Jan 5
# - Label = return from Mon Jan 6 open to Fri Jan 10 close

def build_features(week_start_monday: date):
    # prior_week is the COMPLETED week before week_start
    prior_friday = week_start_monday - timedelta(days=3)
    prior_monday = prior_friday - timedelta(days=4)
    
    # Features computed from prior_monday to prior_friday ONLY
```

## Project Structure

```
trading-signals/
├── AGENTS.md                 # This file - AI agent instructions
├── README.md                 # Human documentation
├── .cursor/rules/            # Cursor-specific rules (.mdc files)
├── .env                      # Environment variables (gitignored)
├── .env.example              # Template for .env
├── requirements.txt          # Python dependencies
├── tickers.txt               # Universe of tickers to track
├── sector_map.csv            # Fallback sector/industry mapping
├── app/
│   ├── __init__.py
│   ├── config.py             # Configuration and constants
│   ├── db.py                 # Database engine and helpers
│   ├── models.py             # SQLAlchemy ORM models
│   ├── schema.sql            # Database DDL
│   ├── utils.py              # Shared utilities
│   ├── clients/
│   │   ├── marketstack.py    # Marketstack API client
│   │   └── finnhub.py        # Finnhub API client
│   ├── ingest_prices.py      # Price ingestion
│   ├── ingest_news.py        # News ingestion
│   ├── enrich_news.py        # News enrichment
│   ├── build_features.py     # Feature engineering
│   ├── train.py              # Model training
│   ├── score_week.py         # Weekly scoring
│   └── render_report.py      # Report generation
├── templates/
│   └── report.html.j2        # HTML report template
├── reports/                  # Generated reports (gitignored)
├── artifacts/                # Model artifacts (gitignored)
└── n8n/
    └── workflow.json         # n8n workflow definition
```

## API Rate Limits

### Marketstack (Free Tier)
- 100 requests/month
- 1000 results per request
- Batch multiple symbols in one request
- Cache aggressively

### Finnhub (Free Tier)
- 60 API calls/minute
- Add 1-second delay between calls
- Cache company profiles (don't re-fetch daily)

## Security Notes

- Never commit `.env` file
- API keys must be in environment variables only
- Database credentials use SSL (sslmode=require for Neon)
- No hardcoded credentials anywhere in code

## Common Tasks

### Adding a New Ticker
1. Add to `tickers.txt`
2. Add fallback mapping to `sector_map.csv` if Finnhub lacks data
3. Run `python -m app.ingest_prices --tickers NEW_TICKER`

### Modifying Features
1. Update `feat_ticker_week` table in `schema.sql`
2. Update feature computation in `build_features.py`
3. Update model training in `train.py` to include new features
4. Re-run: `psql $DATABASE_URL -f app/schema.sql` (caution: drops data)

### Debugging Pipeline Issues
```bash
# Check database connection
python -m app.db

# Check configuration
python -m app.config

# Run with debug logging
LOG_LEVEL=DEBUG python -m app.ingest_prices --lookback_days 7
```
