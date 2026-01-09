"""
Marketstack API client for fetching end-of-day stock prices.

Provides rate-limited, retry-enabled access to Marketstack's EOD endpoint
with automatic conversion to pandas DataFrame.
"""

import time
from datetime import date

import pandas as pd
import requests
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import settings

logger = structlog.get_logger()

# Marketstack API configuration
BASE_URL = "http://api.marketstack.com/v1"
MAX_SYMBOLS_PER_REQUEST = 100  # Marketstack limit


class MarketstackError(Exception):
    """Custom exception for Marketstack API errors."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class RateLimiter:
    """Simple rate limiter to enforce requests per second limit."""

    def __init__(self, requests_per_second: float = 1.0):
        """
        Initialize rate limiter.

        Args:
            requests_per_second: Maximum requests allowed per second
        """
        self.min_interval = 1.0 / requests_per_second
        self.last_call_time: float = 0.0

    def wait(self) -> None:
        """Wait if necessary to respect rate limit."""
        elapsed = time.time() - self.last_call_time
        if elapsed < self.min_interval:
            sleep_time = self.min_interval - elapsed
            time.sleep(sleep_time)
        self.last_call_time = time.time()


class MarketstackClient:
    """
    Client for interacting with the Marketstack API.

    Provides rate-limited access to end-of-day stock price data
    with automatic retry logic for transient failures.

    Example:
        >>> client = MarketstackClient()
        >>> df = client.get_eod(["AAPL", "MSFT"], date(2024, 1, 1), date(2024, 1, 31))
        >>> print(df.columns)
        Index(['symbol', 'date', 'open', 'high', 'low', 'close', 'volume', 'adj_close'])
    """

    def __init__(self, api_key: str | None = None):
        """
        Initialize MarketstackClient.

        Args:
            api_key: Marketstack API key. Defaults to settings.marketstack_api_key
        """
        self.api_key = api_key or settings.marketstack_api_key
        if not self.api_key:
            raise ValueError("Marketstack API key not configured")

        self.base_url = BASE_URL
        self.rate_limiter = RateLimiter(settings.marketstack_requests_per_second)
        logger.info("marketstack_client_initialized")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((requests.RequestException, TimeoutError)),
    )
    def _make_request(self, endpoint: str, params: dict) -> dict:
        """
        Make a rate-limited, retried request to the Marketstack API.

        Args:
            endpoint: API endpoint (e.g., "eod")
            params: Query parameters

        Returns:
            JSON response as dict

        Raises:
            MarketstackError: On API error responses
            requests.RequestException: On network errors (will retry)
        """
        self.rate_limiter.wait()

        url = f"{self.base_url}/{endpoint}"
        params["access_key"] = self.api_key

        logger.debug("marketstack_request", endpoint=endpoint, params={k: v for k, v in params.items() if k != "access_key"})

        response = requests.get(url, params=params, timeout=30)

        # Check for API errors in response body
        if response.status_code != 200:
            error_msg = f"HTTP {response.status_code}"
            try:
                error_data = response.json()
                if "error" in error_data:
                    error_msg = error_data["error"].get("message", error_msg)
            except (ValueError, KeyError):
                pass
            logger.error("marketstack_http_error", status_code=response.status_code, error=error_msg)
            raise MarketstackError(error_msg, status_code=response.status_code)

        data = response.json()

        # Check for error in successful response (Marketstack sometimes returns 200 with error)
        if "error" in data:
            error_info = data["error"]
            error_msg = error_info.get("message", "Unknown API error")
            logger.error("marketstack_api_error", error=error_msg, code=error_info.get("code"))
            raise MarketstackError(error_msg)

        return data

    def get_eod(
        self,
        symbols: list[str],
        date_from: date,
        date_to: date,
    ) -> pd.DataFrame:
        """
        Fetch end-of-day prices for multiple symbols.

        Args:
            symbols: List of ticker symbols (e.g., ["AAPL", "MSFT"])
            date_from: Start date (inclusive)
            date_to: End date (inclusive)

        Returns:
            DataFrame with columns: symbol, date, open, high, low, close, volume, adj_close
            Returns empty DataFrame if no data found or on error.
        """
        if not symbols:
            logger.warning("get_eod_called_with_empty_symbols")
            return pd.DataFrame()

        logger.info(
            "get_eod_start",
            symbols_count=len(symbols),
            date_from=str(date_from),
            date_to=str(date_to),
        )

        all_records: list[dict] = []

        # Batch symbols to respect API limits
        for i in range(0, len(symbols), MAX_SYMBOLS_PER_REQUEST):
            batch = symbols[i : i + MAX_SYMBOLS_PER_REQUEST]
            batch_records = self._fetch_eod_batch(batch, date_from, date_to)
            all_records.extend(batch_records)

        if not all_records:
            logger.warning("get_eod_no_data", symbols_count=len(symbols))
            return pd.DataFrame()

        df = pd.DataFrame(all_records)

        # Normalize column names
        df = self._normalize_dataframe(df)

        logger.info(
            "get_eod_success",
            symbols_count=len(symbols),
            records=len(df),
            date_range=f"{date_from} to {date_to}",
        )

        return df

    def _fetch_eod_batch(
        self,
        symbols: list[str],
        date_from: date,
        date_to: date,
    ) -> list[dict]:
        """
        Fetch EOD data for a batch of symbols.

        Args:
            symbols: Batch of ticker symbols
            date_from: Start date
            date_to: End date

        Returns:
            List of price records
        """
        params = {
            "symbols": ",".join(symbols),
            "date_from": date_from.isoformat(),
            "date_to": date_to.isoformat(),
            "limit": 1000,  # Max results per request
        }

        try:
            data = self._make_request("eod", params)
            records = data.get("data", [])
            logger.debug(
                "eod_batch_fetched",
                symbols=symbols[:5],
                records=len(records),
            )
            return records

        except MarketstackError as e:
            logger.error(
                "eod_batch_failed",
                symbols=symbols[:5],
                error=str(e),
            )
            return []

        except Exception as e:
            logger.exception(
                "eod_batch_unexpected_error",
                symbols=symbols[:5],
                error=str(e),
            )
            return []

    def _normalize_dataframe(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Normalize DataFrame column names and types.

        Args:
            df: Raw DataFrame from API response

        Returns:
            Normalized DataFrame with consistent column names
        """
        # Expected columns from Marketstack
        column_mapping = {
            "symbol": "symbol",
            "date": "date",
            "open": "open",
            "high": "high",
            "low": "low",
            "close": "close",
            "volume": "volume",
            "adj_close": "adj_close",
            "adj_high": "adj_high",
            "adj_low": "adj_low",
            "adj_open": "adj_open",
            "adj_volume": "adj_volume",
            "split_factor": "split_factor",
            "dividend": "dividend",
            "exchange": "exchange",
        }

        # Rename columns that exist
        rename_dict = {k: v for k, v in column_mapping.items() if k in df.columns}
        df = df.rename(columns=rename_dict)

        # Convert date column
        if "date" in df.columns:
            df["date"] = pd.to_datetime(df["date"]).dt.date

        # Ensure numeric columns
        numeric_cols = ["open", "high", "low", "close", "volume", "adj_close"]
        for col in numeric_cols:
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce")

        # Select standard columns
        standard_cols = ["symbol", "date", "open", "high", "low", "close", "volume", "adj_close"]
        available_cols = [c for c in standard_cols if c in df.columns]
        df = df[available_cols]

        return df


if __name__ == "__main__":
    # Manual testing
    from datetime import timedelta

    print("Testing MarketstackClient...")

    try:
        client = MarketstackClient()
        end_date = date.today()
        start_date = end_date - timedelta(days=7)

        df = client.get_eod(["AAPL", "MSFT"], start_date, end_date)
        print(f"\nFetched {len(df)} records")
        if not df.empty:
            print(f"Columns: {list(df.columns)}")
            print(f"Symbols: {df['symbol'].unique().tolist()}")
            print(f"\nSample data:")
            print(df.head())
    except Exception as e:
        print(f"Error: {e}")
