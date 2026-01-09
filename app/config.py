"""
Configuration module for Trading Signals system.

Loads environment variables and defines constants for:
- Database connection
- API keys and endpoints
- Industry filters
- Feature engineering parameters
"""

import os
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

# Load environment variables from .env file FIRST
load_dotenv()

# Project paths
PROJECT_ROOT = Path(__file__).parent.parent
APP_DIR = PROJECT_ROOT / "app"
REPORTS_DIR = PROJECT_ROOT / "reports"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
TEMPLATES_DIR = PROJECT_ROOT / "templates"

# Ensure directories exist
REPORTS_DIR.mkdir(exist_ok=True)
ARTIFACTS_DIR.mkdir(exist_ok=True)

# Timezone
LONDON_TZ = ZoneInfo("Europe/London")


# =============================================================================
# SIMPLE SETTINGS (no Pydantic complexity)
# =============================================================================

class Settings:
    """Application settings loaded from environment variables."""

    def __init__(self):
        # Database - try DATABASE_URL first, then construct from PG* vars
        self.database_url = os.getenv("DATABASE_URL")
        
        if not self.database_url:
            # Construct from individual PG* variables
            host = os.getenv("PGHOST")
            database = os.getenv("PGDATABASE")
            user = os.getenv("PGUSER")
            password = os.getenv("PGPASSWORD")
            sslmode = os.getenv("PGSSLMODE", "require")
            
            if all([host, database, user, password]):
                self.database_url = (
                    f"postgresql+psycopg2://{user}:{password}@{host}/{database}"
                    f"?sslmode={sslmode}"
                )
            else:
                self.database_url = "postgresql+psycopg2://localhost/trading_signals"

        # API Keys
        self.marketstack_api_key = os.getenv("MARKETSTACK_API_KEY", "")
        self.finnhub_api_key = os.getenv("FINNHUB_API_KEY", "")
        self.groq_api_key = os.getenv("GROQ_API_KEY", "")
        
        # Alpaca Trading API
        self.alpaca_api_key = os.getenv("ALPACA_API_KEY", "")
        self.alpaca_secret_key = os.getenv("ALPACA_SECRET_KEY", "")
        self.alpaca_base_url = os.getenv(
            "ALPACA_BASE_URL", 
            "https://paper-api.alpaca.markets"  # Default to paper trading
        )
        self.alpaca_paper_trading = os.getenv("ALPACA_PAPER_TRADING", "true").lower() == "true"

        # Application settings
        self.log_level = os.getenv("LOG_LEVEL", "INFO")
        self.timezone = os.getenv("TIMEZONE", "Europe/London")
        self.groq_model = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")

        # Feature engineering defaults
        self.default_lookback_days = int(os.getenv("DEFAULT_LOOKBACK_DAYS", "90"))
        self.default_news_lookback_days = int(os.getenv("DEFAULT_NEWS_LOOKBACK_DAYS", "8"))
        self.default_top_n = int(os.getenv("DEFAULT_TOP_N", "25"))
        self.min_training_weeks = int(os.getenv("MIN_TRAINING_WEEKS", "12"))
        
        # Trading defaults
        self.default_portfolio_value = float(os.getenv("DEFAULT_PORTFOLIO_VALUE", "1000.0"))
        self.default_stop_loss_pct = float(os.getenv("DEFAULT_STOP_LOSS_PCT", "0.05"))  # 5% stop loss
        self.default_trailing_stop_pct = float(os.getenv("DEFAULT_TRAILING_STOP_PCT", "0.03"))  # 3% trailing stop

        # API rate limits
        self.marketstack_requests_per_second = 1.0
        self.finnhub_requests_per_minute = 60


# Global settings instance
settings = Settings()


# =============================================================================
# INDUSTRY FILTERS
# =============================================================================

ALLOWED_INDUSTRIES: set[str] = {
    # Healthcare
    "biotechnology",
    "pharmaceuticals",
    "health care technology",
    "healthcare technology",
    # Software
    "application software",
    "software - application",
    "infrastructure software",
    "software - infrastructure",
    "systems software",
    "networking software",
    # Security
    "cybersecurity",
    "security software",
    "information technology services",
    # Transportation
    "marine shipping",
    "shipping",
    "trucking",
    "logistics",
    "integrated freight & logistics",
    "air freight & logistics",
    # Energy Services
    "oil & gas equipment & services",
    "oil & gas drilling",
    "oilfield services",
    # Financial
    "regional banks",
    "banks - regional",
    "specialty finance",
    "consumer finance",
    "payment services",
    "credit services",
}

ALLOWED_SECTORS: set[str] = {
    "health care",
    "healthcare",
    "technology",
    "information technology",
    "industrials",
    "energy",
    "financials",
    "financial services",
}

# Keywords that trigger exclusion
EXCLUDED_KEYWORDS: set[str] = {
    "acquisition",
    "spac",
    "blank check",
    "crypto",
    "blockchain",
    "bitcoin",
    "mining",
    "exploration",
    "cannabis",
    "marijuana",
}

# Countries to exclude (China ADRs)
EXCLUDED_COUNTRIES: set[str] = {
    "cn",
    "china",
    "hk",
    "hong kong",
}


# =============================================================================
# EVENT TYPE CLASSIFICATION
# =============================================================================

EVENT_KEYWORDS: dict[str, list[str]] = {
    "earnings": [
        "earnings",
        "eps",
        "revenue",
        "quarterly",
        "q1",
        "q2",
        "q3",
        "q4",
        "profit",
        "loss",
        "beat",
        "miss",
        "guidance",
    ],
    "m&a": [
        "merger",
        "acquisition",
        "acquire",
        "buyout",
        "takeover",
        "bid",
        "deal",
    ],
    "guidance": [
        "guidance",
        "outlook",
        "forecast",
        "raise",
        "lower",
        "cut",
        "boost",
        "expect",
    ],
    "fda": [
        "fda",
        "approval",
        "approve",
        "trial",
        "phase",
        "drug",
        "clinical",
        "efficacy",
        "safety",
    ],
    "financing": [
        "offering",
        "raise",
        "debt",
        "equity",
        "ipo",
        "secondary",
        "dilution",
        "shares",
    ],
    "contract": [
        "contract",
        "deal",
        "agreement",
        "partnership",
        "collaboration",
        "license",
        "award",
    ],
    "litigation": [
        "lawsuit",
        "sue",
        "settlement",
        "investigation",
        "probe",
        "fine",
        "penalty",
        "sec",
        "doj",
    ],
    "macro": [
        "fed",
        "rates",
        "inflation",
        "economy",
        "gdp",
        "jobs",
        "unemployment",
        "tariff",
    ],
}

# Sentiment keywords for rule-based fallback
POSITIVE_KEYWORDS: set[str] = {
    "beat",
    "exceed",
    "approve",
    "breakthrough",
    "partnership",
    "growth",
    "upgrade",
    "bullish",
    "positive",
    "strong",
    "surge",
    "rally",
    "gain",
    "boost",
    "raise",
    "win",
    "award",
    "record",
}

NEGATIVE_KEYWORDS: set[str] = {
    "miss",
    "fail",
    "decline",
    "lawsuit",
    "recall",
    "downgrade",
    "bearish",
    "negative",
    "weak",
    "fall",
    "drop",
    "cut",
    "layoff",
    "investigation",
    "probe",
    "warning",
    "concern",
    "risk",
    "loss",
}


# =============================================================================
# FEATURE ENGINEERING CONSTANTS
# =============================================================================

# Minimum thresholds for stock inclusion
MIN_CLOSE_PRICE: float = 2.0
MIN_AVG_DOLLAR_VOLUME: float = 500_000.0  # Lowered for better coverage
MIN_PRICE_HISTORY_DAYS: int = 15  # Lowered to handle holiday periods

# Risk flag thresholds
HIGH_VOLATILITY_THRESHOLD: float = 0.05  # 5% weekly volatility
LOW_LIQUIDITY_THRESHOLD: float = 5_000_000.0
NEGATIVE_SENTIMENT_THRESHOLD: float = -0.3


# =============================================================================
# DATE HELPERS
# =============================================================================


def get_week_start(dt: date | datetime) -> date:
    """
    Get the Monday of the week containing the given date.

    Args:
        dt: Date or datetime to find week start for

    Returns:
        Monday of that week as a date object
    """
    if isinstance(dt, datetime):
        dt = dt.date()
    return dt - timedelta(days=dt.weekday())


def get_week_end(dt: date | datetime) -> date:
    """
    Get the Sunday of the week containing the given date.

    Args:
        dt: Date or datetime to find week end for

    Returns:
        Sunday of that week as a date object
    """
    week_start = get_week_start(dt)
    return week_start + timedelta(days=6)


def get_prior_week_range(week_start: date) -> tuple[date, date]:
    """
    Get the date range for the week prior to week_start.

    Args:
        week_start: Monday of the current week

    Returns:
        Tuple of (prior_monday, prior_friday)
    """
    prior_monday = week_start - timedelta(days=7)
    prior_friday = prior_monday + timedelta(days=4)
    return prior_monday, prior_friday


def get_current_week_start() -> date:
    """Get the Monday of the current week in London timezone."""
    now = datetime.now(LONDON_TZ)
    return get_week_start(now)


def get_next_week_start() -> date:
    """Get the Monday of next week in London timezone."""
    current = get_current_week_start()
    return current + timedelta(days=7)


# =============================================================================
# VALIDATION
# =============================================================================


def validate_config() -> dict[str, Any]:
    """
    Validate that required configuration is present.

    Returns:
        Dict with validation status and any issues found
    """
    issues = []

    if not settings.marketstack_api_key or settings.marketstack_api_key.startswith(
        "your_"
    ):
        issues.append("MARKETSTACK_API_KEY not configured")

    if not settings.finnhub_api_key or settings.finnhub_api_key.startswith("your_"):
        issues.append("FINNHUB_API_KEY not configured")

    if "localhost" in settings.database_url:
        issues.append("DATABASE_URL pointing to localhost - check .env file")

    return {"valid": len(issues) == 0, "issues": issues}


if __name__ == "__main__":
    # Test configuration loading
    print("Configuration loaded:")
    print(f"  Database URL: {settings.database_url[:80]}...")
    print(f"  Marketstack API Key: {'SET' if settings.marketstack_api_key and not settings.marketstack_api_key.startswith('your_') else 'NOT SET'}")
    print(f"  Finnhub API Key: {'SET' if settings.finnhub_api_key and not settings.finnhub_api_key.startswith('your_') else 'NOT SET'}")
    print(f"  Log Level: {settings.log_level}")
    print(f"  Timezone: {settings.timezone}")
    print(f"\nValidation: {validate_config()}")
    print(f"\nCurrent week start: {get_current_week_start()}")
    print(f"Next week start: {get_next_week_start()}")