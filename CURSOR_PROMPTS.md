# Cursor AI Prompts for Trading Signals Project

Use these prompts in Cursor's **Agent Mode** (Composer with Agent enabled) for best results.
Execute them in order.

---

## Understanding Cursor's Current System (2025)

### Rule Files Location
Rules are now stored in `.cursor/rules/` as `.mdc` files (Markdown with YAML frontmatter):
```
.cursor/rules/
├── project-overview.mdc    # alwaysApply: true - always included
├── python-style.mdc        # globs: app/**/*.py - auto-attached
├── database.mdc            # globs: app/db.py,... - auto-attached
├── api-clients.mdc         # globs: app/clients/*.py
├── feature-engineering.mdc # globs: app/build_features.py,...
├── industry-filtering.mdc  # Agent-requested (no globs)
└── create-rules.mdc        # Meta-rule for creating rules
```

### Rule Types
1. **Always Apply** (`alwaysApply: true`) - Included in every request
2. **Auto-Attached** (`globs: pattern`) - Included when matching files referenced
3. **Agent-Requested** (description only) - Agent chooses based on relevance

### AGENTS.md Standard
The project also includes `AGENTS.md` - a cross-platform standard supported by:
- Cursor
- OpenAI Codex
- Google Jules
- Amp
- Other AI coding assistants

This ensures consistent behavior across different AI tools.

### Key Commands
- `Cmd+Shift+P > New Cursor Rule` - Create new rule
- `/Generate Cursor Rules` - Auto-generate rules from chat
- `@rulename` - Manually include a specific rule

---

## Phase 1: Foundation Layer

### Prompt 1.1: Configuration Module
```
Create app/config.py with:

1. Load environment variables from .env using python-dotenv
2. Pydantic Settings class for type-safe configuration:
   - Database: DATABASE_URL
   - APIs: MARKETSTACK_API_KEY, FINNHUB_API_KEY
   - Settings: LOG_LEVEL, TIMEZONE, DEFAULT_LOOKBACK_DAYS, etc.
3. Constants:
   - ALLOWED_INDUSTRIES list (Biotechnology, Pharmaceuticals, etc.)
   - EXCLUDED_KEYWORDS list (SPAC, Acquisition, Crypto, etc.)
   - EVENT_TYPES dict mapping keywords to event types
   - LONDON_TZ = ZoneInfo("Europe/London")
4. Helper function get_week_start(dt: datetime) -> date that returns Monday
5. Validation that required env vars are set

Use Pydantic v2 syntax. Include docstrings.
```

### Prompt 1.2: Database Module
```
Create app/db.py with:

1. SQLAlchemy 2.0 engine creation from DATABASE_URL
   - Include SSL settings for Neon Postgres
   - Connection pool settings (pool_size=5, max_overflow=10)
2. Session factory using sessionmaker
3. Context manager for sessions: get_session()
4. Helper functions:
   - execute_sql(sql: str) -> None for DDL
   - upsert_dataframe(df: pd.DataFrame, table: str, conflict_cols: list) 
   - table_exists(table_name: str) -> bool
5. Health check function: test_connection() -> bool

Use SQLAlchemy 2.0 style with type hints. Handle SSL properly for Neon.
Reference config.py for DATABASE_URL.
```

### Prompt 1.3: SQLAlchemy Models
```
Create app/models.py with SQLAlchemy 2.0 ORM models:

1. DimTicker:
   - ticker (PK), name, sector, industry, exchange, country
   - market_cap, is_active, created_at, updated_at

2. FactPriceDaily:
   - id (PK), ticker (FK), date
   - open, high, low, close, volume, dollar_volume
   - Composite unique constraint on (ticker, date)

3. FactNewsRaw:
   - news_id (PK, SHA256 hash)
   - ticker, headline, summary, source, url
   - published_at, ingested_at

4. FactNewsEnriched:
   - news_id (PK, FK to raw)
   - sentiment_score, sentiment_source (finnhub/rule)
   - relevance, event_type, direction, certainty
   - enriched_at

5. FeatTickerWeek:
   - id (PK), ticker (FK), week_start_monday
   - All feature columns from spec
   - Composite unique on (ticker, week_start_monday)

6. DimModelVersion:
   - version_id (PK), created_at
   - model_path, feature_columns (JSON)
   - training_weeks, accuracy, f1_score

Use mapped_column() syntax. Include relationships. Add __repr__ methods.
```

### Prompt 1.4: Database Schema SQL
```
Create app/schema.sql with PostgreSQL DDL:

1. All tables matching the SQLAlchemy models
2. Proper data types:
   - NUMERIC(18,6) for prices
   - BIGINT for volume
   - TIMESTAMPTZ for timestamps
   - TEXT for variable strings
3. Indexes:
   - fact_price_daily: (ticker, date), (date)
   - fact_news_raw: (ticker, published_at), (published_at)
   - feat_ticker_week: (ticker, week_start_monday)
4. Foreign key constraints with ON DELETE CASCADE
5. CHECK constraints:
   - close > 0
   - volume >= 0
   - sentiment_score BETWEEN -1 AND 1
6. Comments on tables explaining their purpose

Include DROP TABLE IF EXISTS for idempotent runs.
Format SQL nicely with consistent style.
```

---

## Phase 2: Utilities & API Clients

### Prompt 2.1: Utilities Module
```
Create app/utils.py with:

1. Logging setup:
   - configure_logging(level: str) -> structlog.Logger
   - Use structlog with JSON formatting for production
   
2. Date helpers:
   - get_week_start(dt: date) -> date (Monday of the week)
   - get_week_end(dt: date) -> date (Sunday)
   - get_prior_week_range(week_start: date) -> tuple[date, date]
   - date_range(start: date, end: date) -> list[date]
   - is_trading_day(dt: date) -> bool
   
3. Hash helpers:
   - generate_news_id(source: str, headline: str, published_at: str, url: str) -> str
   
4. Retry decorator factory:
   - with_retry(max_attempts: int = 3, base_delay: float = 1.0)
   
5. Rate limiter class:
   - RateLimiter(calls_per_minute: int)
   - wait_if_needed() method

All functions should have type hints and docstrings.
```

### Prompt 2.2: Marketstack API Client
```
Create app/clients/marketstack.py with:

1. MarketstackClient class:
   - __init__(api_key: str)
   - Uses requests with retry logic via tenacity
   - Base URL: http://api.marketstack.com/v1
   
2. Methods:
   - get_eod(symbols: list[str], date_from: date, date_to: date) -> pd.DataFrame
     Returns: date, symbol, open, high, low, close, volume, adj_close
   - get_eod_latest(symbols: list[str]) -> pd.DataFrame
   
3. Error handling:
   - Custom MarketstackError exception
   - Handle rate limits (HTTP 429)
   - Handle invalid symbols gracefully
   - Log all API calls with timing
   
4. Rate limiting:
   - Free tier: respect limits
   - Add configurable delay between requests
   
5. Response parsing:
   - Convert to pandas DataFrame
   - Parse dates properly
   - Handle missing data

Include docstrings with example usage. Use structlog for logging.
```

### Prompt 2.3: Finnhub API Client
```
Create app/clients/finnhub.py with:

1. FinnhubClient class:
   - __init__(api_key: str)
   - Base URL: https://finnhub.io/api/v1
   - Rate limit: 60 calls/minute
   
2. Methods:
   - get_company_profile(symbol: str) -> dict | None
     Returns: name, exchange, sector, industry, country, marketCap
   - get_company_news(symbol: str, from_date: date, to_date: date) -> list[dict]
     Returns: list of {datetime, headline, summary, source, url, id}
   - get_news_sentiment(symbol: str) -> dict | None
     Returns: {sentiment, sentimentScore, articleCount}
   
3. Error handling:
   - Custom FinnhubError exception
   - Handle 429 rate limits with backoff
   - Handle 403 (premium endpoint) gracefully
   - Return None for missing data instead of raising
   
4. Rate limiting:
   - Built-in RateLimiter (60/min)
   - Configurable via constructor
   
5. Response caching:
   - Optional simple dict cache for profiles (don't re-fetch same day)

Include type hints, docstrings, and logging.
```

---

## Phase 3: Data Ingestion Scripts

### Prompt 3.1: Price Ingestion
```
Create app/ingest_prices.py:

1. Main function: ingest_prices(lookback_days: int = 90, tickers: list[str] | None = None)

2. Logic:
   - Load tickers from tickers.txt if not provided
   - For each ticker batch (batch_size=100 for API efficiency):
     - Fetch EOD data from Marketstack
     - Calculate dollar_volume = close * volume
     - Upsert to fact_price_daily
   - Log progress: tickers processed, records inserted/updated
   
3. Idempotency:
   - Use ON CONFLICT (ticker, date) DO UPDATE
   - Safe to re-run without duplicates
   
4. Error handling:
   - Continue on individual ticker failures
   - Log failures with ticker name
   - Return summary: {success: int, failed: int, records: int}
   
5. CLI:
   - argparse with --lookback_days (default 90)
   - --tickers optional comma-separated override
   - --dry_run flag to show what would be done
   
6. Also update dim_ticker with basic info if not exists

Include if __name__ == "__main__" block with main().
```

### Prompt 3.2: News Ingestion
```
Create app/ingest_news.py:

1. Main function: ingest_news(lookback_days: int = 8, tickers: list[str] | None = None)

2. Logic:
   - Load tickers from tickers.txt if not provided
   - For each ticker:
     - Fetch news from Finnhub for date range
     - Generate news_id = sha256(source + headline + published_at + url)
     - Deduplicate: skip if news_id exists in DB
     - Insert to fact_news_raw
   - Respect rate limits (60/min)
   
3. Idempotency:
   - news_id is deterministic hash
   - INSERT ... ON CONFLICT DO NOTHING
   
4. Error handling:
   - Continue on individual ticker failures
   - Log rate limit waits
   - Return summary: {tickers: int, articles: int, duplicates_skipped: int}
   
5. CLI:
   - argparse with --lookback_days (default 8)
   - --tickers optional override
   - --dry_run flag
   
6. Update dim_ticker with company profile if missing:
   - Fetch Finnhub profile
   - Store sector, industry, country, market_cap

Include progress logging every 10 tickers.
```

### Prompt 3.3: News Enrichment
```
Create app/enrich_news.py:

1. Main function: enrich_news(lookback_days: int = 8)

2. Logic:
   - Query fact_news_raw where not exists in fact_news_enriched
   - For each news article:
     - Try Finnhub news-sentiment endpoint
     - If available: sentiment_score, relevance from API
     - If not available: apply rule-based sentiment
     - Classify event_type from headline/summary keywords
     - Determine direction (pos/neg/neutral) and certainty
     - Insert to fact_news_enriched
   
3. Rule-based sentiment fallback:
   - Positive keywords: beat, exceed, approve, breakthrough, partnership, growth
   - Negative keywords: miss, fail, decline, lawsuit, recall, downgrade
   - Score: +1 for positive, -1 for negative, 0 for neutral
   - Average if multiple keywords
   
4. Event type classification:
   - earnings: earnings, EPS, revenue, quarterly, Q1/Q2/Q3/Q4
   - m&a: merger, acquisition, acquire, buyout, takeover
   - guidance: guidance, outlook, forecast, raise, lower
   - fda: FDA, approval, trial, phase, drug
   - financing: offering, raise, debt, equity, IPO
   - contract: contract, deal, agreement, partnership
   - litigation: lawsuit, sue, settlement, investigation
   - macro: fed, rates, inflation, economy
   - other: default
   
5. CLI:
   - argparse with --lookback_days
   - --force to re-enrich existing
   - --dry_run

Log sentiment distribution summary at end.
```

---

## Phase 4: Feature Engineering & ML

### Prompt 4.1: Feature Builder
```
Create app/build_features.py:

1. Main function: build_features(weeks_back: int = 8)

2. For each week in range (going back weeks_back weeks from current):
   - week_start = Monday of that week
   - prior_week = the completed week before week_start
   
3. News-derived features (from prior_week only):
   - news_count: total articles
   - pos_news_count: articles with sentiment > 0.2
   - neg_news_count: articles with sentiment < -0.2
   - avg_sentiment: mean sentiment_score
   - sentiment_volatility: std of sentiment_score
   - freshness_weighted_sentiment: weighted avg (more recent = higher weight)
   - Event type counts: earnings_count, ma_count, guidance_count, etc.
   
4. Price-derived features (strictly point-in-time):
   - prior_week_return: (Fri close - Mon close) / Mon close
   - prior_4w_momentum: return over prior 4 weeks
   - realized_vol_1w: std of daily returns in prior week
   - volume_zscore_20d: (last week avg volume - 20d avg) / 20d std
   - avg_dollar_vol_20d: mean dollar volume over 20 trading days
   
5. Filtering (at feature time):
   - Skip if last_close < 2
   - Skip if avg_dollar_vol_20d < 2,000,000
   - Skip if industry not in ALLOWED_INDUSTRIES
   - Skip if insufficient price history (< 20 days)
   
6. Store in feat_ticker_week with upsert on (ticker, week_start_monday)

7. CLI:
   - argparse with --weeks_back (default 8)
   - --week_start to build for specific week
   - --dry_run

CRITICAL: No lookahead bias. Document all calculations.
```

### Prompt 4.2: Model Training
```
Create app/train.py:

1. Main function: train_model(min_weeks: int = 12) -> str (model version)

2. Data preparation:
   - Load feat_ticker_week for all available weeks
   - Create label: y = 1 if next_week_return > 0 else 0
   - next_week_return = calculated from fact_price_daily
     (Mon open of next week -> Fri close of next week)
   - Drop rows with NaN features or labels
   
3. Feature selection:
   - All numeric columns from feat_ticker_week except identifiers
   - Store feature_columns list for inference
   
4. Train/test split:
   - Use last 52 weeks if available, else all available (min 12)
   - Time-series split: train on older, validate on newer 20%
   
5. Pipeline:
   - StandardScaler for numeric features
   - LogisticRegression(class_weight='balanced', max_iter=1000)
   
6. Metrics:
   - Accuracy, precision, recall, F1
   - Log all metrics
   
7. Save artifacts:
   - Model pickle to ./artifacts/model_{version}.pkl
   - Feature columns to ./artifacts/features_{version}.json
   - version = YYYYMMDD_HHMMSS format
   
8. Update dim_model_version table with metadata

9. CLI:
   - argparse with --min_weeks
   - --force to retrain even if recent model exists

Return model version string.
```

### Prompt 4.3: Weekly Scoring
```
Create app/score_week.py:

1. Main function: score_week(top_n: int = 25) -> pd.DataFrame

2. Logic:
   - Determine next week's week_start (upcoming Monday)
   - Load latest model from dim_model_version
   - Build features for current week (as of Sunday)
   - Apply filters:
     - last_close > 2
     - avg_dollar_vol_20d > 2,000,000
     - industry in ALLOWED_INDUSTRIES
     - not excluded by keywords
   - Score all passing tickers
   - Rank by score descending
   - Return top_n
   
3. Output DataFrame columns:
   - ticker, name, sector, industry
   - score (probability)
   - rank (1 = best)
   - key_drivers (top 3 features contributing to score)
   - risk_flags (high volatility, low liquidity, etc.)
   
4. Key drivers calculation:
   - Use model coefficients * feature values
   - Report top 3 positive contributors
   
5. Risk flags:
   - HIGH_VOL if realized_vol_1w > 0.05
   - LOW_LIQ if avg_dollar_vol_20d < 5,000,000
   - NEG_SENTIMENT if avg_sentiment < -0.3
   - EARNINGS_WEEK if earnings_count > 0 in prior week
   
6. CLI:
   - argparse with --top_n (default 25)
   - --week_start to score specific week
   - --output_path optional

Store results for report generation.
```

---

## Phase 5: Reporting

### Prompt 5.1: Report Renderer
```
Create app/render_report.py:

1. Main function: render_report(top_n: int = 25, week_start: date | None = None)

2. Generate CSV report:
   Columns:
   - ticker, name, sector, industry
   - score, rank
   - key_drivers, risk_flags
   - news_last_week, avg_sentiment, top_event_types
   - prior_week_return, realized_vol_1w, avg_dollar_vol_20d
   
   Save to: ./reports/{week_start}_signals.csv
   
3. Generate HTML report using Jinja2:
   - Header with report date, model version
   - Summary stats: total scored, avg score, sector breakdown
   - Table of top_n tickers with color coding:
     - Green for score > 0.7
     - Yellow for 0.5-0.7
     - Red for risk_flags
   - For each ticker in top 10:
     - Expandable section with top 3 recent headlines
     - Show: published_at, source, event_type, sentiment_score
   - Footer with disclaimers
   
   Save to: ./reports/{week_start}_signals.html
   
4. CLI:
   - argparse with --top_n
   - --week_start
   - --csv_only or --html_only flags

Return paths to generated files.
```

### Prompt 5.2: HTML Template
```
Create templates/report.html.j2:

A professional Jinja2 template for the HTML report:

1. Header:
   - Title: "Weekly Stock Signals - {week_start}"
   - Generated: timestamp
   - Model version

2. Executive Summary box:
   - Total tickers analyzed
   - Tickers passing filters
   - Top pick highlight

3. Main signals table:
   - Sortable columns (use simple JS or CSS)
   - Columns: Rank, Ticker, Name, Industry, Score, Sentiment, Return, Risk Flags
   - Color-coded cells:
     - Score: gradient green
     - Sentiment: green/red scale
     - Risk flags: red background
   - Hover for key drivers tooltip

4. Detail sections (for top 10):
   - Ticker header with score badge
   - Recent news table: Date, Headline, Source, Type, Sentiment
   - Sentiment sparkline (simple CSS bars)

5. Styling:
   - Clean, professional CSS (embedded in template)
   - Print-friendly
   - Responsive for mobile
   - Dark/light mode support

6. Footer:
   - Disclaimer text
   - Data sources attribution
   - Report generation timestamp

Use Bootstrap 5 CDN for styling convenience.
```

---

## Phase 6: Orchestration

### Prompt 6.1: n8n Workflow
```
Create n8n/workflow.json:

An importable n8n workflow that:

1. Cron Trigger node:
   - Name: "Weekly Sunday Trigger"
   - Schedule: Sunday 18:00 Europe/London
   - Timezone: Europe/London

2. Execute Command nodes (in sequence):
   
   Node 1: "Ingest Prices"
   - Command: cd /path/to/trading-signals && python -m app.ingest_prices --lookback_days 90
   - Continue on fail: false
   
   Node 2: "Ingest News"
   - Command: cd /path/to/trading-signals && python -m app.ingest_news --lookback_days 8
   - Continue on fail: false
   
   Node 3: "Enrich News"
   - Command: cd /path/to/trading-signals && python -m app.enrich_news --lookback_days 8
   - Continue on fail: false
   
   Node 4: "Build Features"
   - Command: cd /path/to/trading-signals && python -m app.build_features --weeks_back 8
   - Continue on fail: false
   
   Node 5: "Train Model"
   - Command: cd /path/to/trading-signals && python -m app.train --min_weeks 12
   - Continue on fail: false
   
   Node 6: "Score Week"
   - Command: cd /path/to/trading-signals && python -m app.score_week --top_n 25
   - Continue on fail: false
   
   Node 7: "Render Report"
   - Command: cd /path/to/trading-signals && python -m app.render_report --top_n 25
   - Continue on fail: false

3. Set node at end:
   - Name: "Report Paths"
   - Set variables for CSV and HTML paths
   - Ready for email/Slack node to be added later

4. Error handling:
   - Stop Workflow on Error node after any failure
   - Log error details

Output valid n8n JSON format that can be imported directly.
Replace /path/to/trading-signals with {{$env.PROJECT_PATH}} variable.
```

---

## Phase 7: Documentation & Supporting Files

### Prompt 7.1: README
```
Create README.md with comprehensive documentation:

1. Project Overview
   - What it does
   - Signal methodology summary
   - Industries covered

2. Prerequisites
   - Python 3.11+
   - PostgreSQL (or Neon account)
   - API keys: Marketstack, Finnhub

3. Quick Start
   - Clone repo
   - Create virtual environment
   - pip install -r requirements.txt
   - Copy .env.example to .env and fill in values
   - Initialize database: psql < app/schema.sql
   - Run manual test: python -m app.ingest_prices --lookback_days 30

4. Database Setup
   - Using Neon (recommended): just set DATABASE_URL
   - Using local Docker: docker-compose up -d

5. Running Each Component
   - Detailed command for each script with all options
   - Example outputs

6. n8n Workflow Setup
   - How to install n8n locally
   - How to import workflow.json
   - Setting environment variables in n8n

7. API Notes
   - Marketstack: rate limits, free tier limitations
   - Finnhub: rate limits, premium endpoints

8. Project Structure
   - Directory tree with descriptions

9. Customization
   - How to modify industry filters
   - How to add tickers
   - How to adjust model parameters

10. Troubleshooting
    - Common errors and solutions

11. Disclaimer
    - Not financial advice
    - Paper trading recommended
```

### Prompt 7.2: Sample Data Files
```
Create two files:

1. tickers.txt - Sample universe of 100 tickers across allowed industries:
   Format: one ticker per line
   Include mix of:
   - Biotech: GILD, BIIB, VRTX, REGN, MRNA, BNTX, etc.
   - Pharma: PFE, MRK, LLY, ABBV, BMY, etc.
   - Healthcare Tech: VEEV, HIMS, TDOC, etc.
   - Software: CRM, ADBE, NOW, WDAY, SNOW, etc.
   - Cybersecurity: CRWD, ZS, PANW, FTNT, etc.
   - Shipping/Logistics: ZIM, MATX, DAC, XPO, etc.
   - Oil & Gas Services: SLB, HAL, BKR, etc.
   - Regional Banks: WAL, EWBC, FHN, etc.
   - Specialty Finance: PYPL, SQ, AFRM, etc.

2. sector_map.csv - Fallback sector/industry mapping:
   Columns: ticker,sector,industry,exclude
   For tickers where Finnhub might not have data
   Include exclude=true for any known problematic tickers
```

---

## Execution Order Checklist

Run prompts in this order for best results:

```
[ ] 1.1 Configuration
[ ] 1.2 Database Module
[ ] 1.3 SQLAlchemy Models
[ ] 1.4 Database Schema
[ ] 2.1 Utilities
[ ] 2.2 Marketstack Client
[ ] 2.3 Finnhub Client
[ ] 3.1 Price Ingestion
[ ] 3.2 News Ingestion
[ ] 3.3 News Enrichment
[ ] 4.1 Feature Builder
[ ] 4.2 Model Training
[ ] 4.3 Weekly Scoring
[ ] 5.1 Report Renderer
[ ] 5.2 HTML Template
[ ] 6.1 n8n Workflow
[ ] 7.1 README
[ ] 7.2 Sample Data Files
```

## Tips for Each Prompt

1. **Open relevant files** before running the prompt so Cursor has context
2. **Use @file references** if a prompt depends on another file
3. **Review generated code** before moving to next prompt
4. **Test each component** with the `if __name__ == "__main__"` block
5. **Fix issues incrementally** - use Chat mode for debugging
