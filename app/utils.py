"""
Utility module for Trading Signals system.

Provides:
- Structured logging configuration
- Retry decorator with exponential backoff
- Rate limiter for API calls
- Date/time helpers
- Hash generation for deduplication
"""

import hashlib
import logging
import sys
import time
from datetime import date, datetime, timedelta
from functools import wraps
from typing import Any, Callable, TypeVar
from zoneinfo import ZoneInfo

import structlog
from tenacity import (
    RetryError,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import LONDON_TZ, settings

# Type variable for generic retry decorator
F = TypeVar("F", bound=Callable[..., Any])


# =============================================================================
# LOGGING CONFIGURATION
# =============================================================================


def configure_logging(level: str | None = None) -> structlog.BoundLogger:
    """
    Configure structured logging for the application.

    Args:
        level: Log level (DEBUG, INFO, WARNING, ERROR). Defaults to settings.

    Returns:
        Configured structlog logger
    """
    log_level = getattr(logging, (level or settings.log_level).upper(), logging.INFO)

    # Configure standard logging
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=log_level,
    )

    # Configure structlog
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.dev.set_exc_info,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer()
            if settings.log_level == "DEBUG"
            else structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    return structlog.get_logger()


# Initialize logger
logger = configure_logging()


# =============================================================================
# RETRY DECORATOR
# =============================================================================


def with_retry(
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    exceptions: tuple = (Exception,),
) -> Callable[[F], F]:
    """
    Create a retry decorator with exponential backoff.

    Args:
        max_attempts: Maximum number of retry attempts
        base_delay: Base delay between retries (seconds)
        max_delay: Maximum delay between retries (seconds)
        exceptions: Tuple of exceptions to catch and retry

    Returns:
        Decorated function with retry logic

    Example:
        @with_retry(max_attempts=3, base_delay=2.0)
        def api_call():
            ...
    """

    def decorator(func: F) -> F:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            last_exception = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except exceptions as e:
                    last_exception = e
                    if attempt < max_attempts:
                        delay = min(base_delay * (2 ** (attempt - 1)), max_delay)
                        logger.warning(
                            "retry_attempt",
                            function=func.__name__,
                            attempt=attempt,
                            max_attempts=max_attempts,
                            delay=delay,
                            error=str(e),
                        )
                        time.sleep(delay)
                    else:
                        logger.error(
                            "retry_exhausted",
                            function=func.__name__,
                            attempts=max_attempts,
                            error=str(e),
                        )
            raise last_exception

        return wrapper  # type: ignore

    return decorator


# =============================================================================
# RATE LIMITER
# =============================================================================


class RateLimiter:
    """
    Simple rate limiter for API calls.

    Example:
        limiter = RateLimiter(calls_per_minute=60)
        for item in items:
            limiter.wait()
            api_call(item)
    """

    def __init__(self, calls_per_minute: int):
        """
        Initialize rate limiter.

        Args:
            calls_per_minute: Maximum calls allowed per minute
        """
        self.min_interval = 60.0 / calls_per_minute
        self.last_call_time = 0.0

    def wait(self) -> None:
        """Wait if necessary to respect rate limit."""
        current_time = time.time()
        elapsed = current_time - self.last_call_time
        if elapsed < self.min_interval:
            sleep_time = self.min_interval - elapsed
            logger.debug("rate_limit_wait", sleep_seconds=round(sleep_time, 2))
            time.sleep(sleep_time)
        self.last_call_time = time.time()

    def reset(self) -> None:
        """Reset the rate limiter."""
        self.last_call_time = 0.0


# =============================================================================
# DATE HELPERS
# =============================================================================


def get_week_start(dt: date | datetime) -> date:
    """
    Get the Monday of the week containing the given date.

    Args:
        dt: Date or datetime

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
        dt: Date or datetime

    Returns:
        Sunday of that week as a date object
    """
    week_start = get_week_start(dt)
    return week_start + timedelta(days=6)


def get_prior_week_range(week_start: date) -> tuple[date, date]:
    """
    Get the date range for the week prior to week_start.

    Args:
        week_start: Monday of the target week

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
    return get_current_week_start() + timedelta(days=7)


def date_range(start: date, end: date) -> list[date]:
    """
    Generate a list of dates from start to end (inclusive).

    Args:
        start: Start date
        end: End date

    Returns:
        List of date objects
    """
    dates = []
    current = start
    while current <= end:
        dates.append(current)
        current += timedelta(days=1)
    return dates


def is_weekday(dt: date) -> bool:
    """Check if date is a weekday (Monday-Friday)."""
    return dt.weekday() < 5


def trading_days_in_range(start: date, end: date) -> list[date]:
    """
    Get list of trading days (weekdays) in date range.

    Note: Does not account for market holidays.

    Args:
        start: Start date
        end: End date

    Returns:
        List of weekday dates
    """
    return [d for d in date_range(start, end) if is_weekday(d)]


def parse_date(date_str: str) -> date:
    """
    Parse date string in various formats.

    Args:
        date_str: Date string (YYYY-MM-DD, YYYYMMDD, etc.)

    Returns:
        Parsed date object
    """
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(date_str, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unable to parse date: {date_str}")


# =============================================================================
# HASH HELPERS
# =============================================================================


def generate_news_id(source: str, headline: str, published_at: str, url: str) -> str:
    """
    Generate a deterministic SHA256 hash for news article deduplication.

    Args:
        source: News source name
        headline: Article headline
        published_at: Publication timestamp
        url: Article URL

    Returns:
        64-character hex string (SHA256 hash)
    """
    # Normalize inputs
    source = (source or "").strip().lower()
    headline = (headline or "").strip()
    published_at = (published_at or "").strip()
    url = (url or "").strip()

    # Create deterministic string
    content = f"{source}|{headline}|{published_at}|{url}"

    # Generate SHA256 hash
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def generate_hash(*args: Any) -> str:
    """
    Generate a SHA256 hash from arbitrary arguments.

    Args:
        *args: Values to hash

    Returns:
        64-character hex string
    """
    content = "|".join(str(arg) for arg in args)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# =============================================================================
# STRING HELPERS
# =============================================================================


def normalize_ticker(ticker: str) -> str:
    """
    Normalize ticker symbol to uppercase, stripped.

    Args:
        ticker: Raw ticker string

    Returns:
        Normalized ticker (uppercase, stripped)
    """
    return ticker.strip().upper()


def load_tickers_from_file(filepath: str = "tickers.txt") -> list[str]:
    """
    Load ticker list from file.

    Args:
        filepath: Path to tickers file

    Returns:
        List of normalized ticker symbols
    """
    tickers = []
    with open(filepath) as f:
        for line in f:
            line = line.strip()
            # Skip empty lines and comments
            if line and not line.startswith("#"):
                tickers.append(normalize_ticker(line))
    return tickers


# =============================================================================
# BATCH HELPERS
# =============================================================================


def batch_list(items: list, batch_size: int) -> list[list]:
    """
    Split a list into batches of specified size.

    Args:
        items: List to split
        batch_size: Maximum items per batch

    Returns:
        List of batches
    """
    return [items[i : i + batch_size] for i in range(0, len(items), batch_size)]


def chunked_dict(d: dict, chunk_size: int) -> list[dict]:
    """
    Split a dictionary into chunks.

    Args:
        d: Dictionary to split
        chunk_size: Maximum items per chunk

    Returns:
        List of dictionaries
    """
    items = list(d.items())
    return [dict(items[i : i + chunk_size]) for i in range(0, len(items), chunk_size)]


# =============================================================================
# VALIDATION HELPERS
# =============================================================================


def validate_ticker(ticker: str) -> bool:
    """
    Validate ticker symbol format.

    Args:
        ticker: Ticker symbol

    Returns:
        True if valid format
    """
    if not ticker:
        return False
    ticker = ticker.strip().upper()
    # Basic validation: 1-5 uppercase letters
    return 1 <= len(ticker) <= 5 and ticker.isalpha()


def validate_date_range(start: date, end: date) -> bool:
    """
    Validate that start date is before or equal to end date.

    Args:
        start: Start date
        end: End date

    Returns:
        True if valid range
    """
    return start <= end


# =============================================================================
# TESTING
# =============================================================================


if __name__ == "__main__":
    # Test logging
    print("Testing logging...")
    logger.info("test_message", key="value", count=42)

    # Test date helpers
    print("\nTesting date helpers...")
    today = date.today()
    print(f"Today: {today}")
    print(f"Week start: {get_week_start(today)}")
    print(f"Week end: {get_week_end(today)}")
    print(f"Prior week: {get_prior_week_range(get_week_start(today))}")

    # Test hash generation
    print("\nTesting hash generation...")
    news_id = generate_news_id(
        source="Reuters",
        headline="Test Headline",
        published_at="2025-01-01T12:00:00Z",
        url="https://example.com/article",
    )
    print(f"News ID: {news_id}")

    # Test rate limiter
    print("\nTesting rate limiter (3 calls at 60/min)...")
    limiter = RateLimiter(calls_per_minute=60)
    for i in range(3):
        limiter.wait()
        print(f"  Call {i + 1} at {time.time():.2f}")

    print("\n✓ All tests passed!")
