"""
Finnhub API client for fetching company profiles, news, and price data.

Provides rate-limited, retry-enabled access to Finnhub's stock data
endpoints with structured logging.
"""

import time
from datetime import date, datetime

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

# Finnhub API configuration
BASE_URL = "https://finnhub.io/api/v1"


class FinnhubError(Exception):
    """Custom exception for Finnhub API errors."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class RateLimiter:
    """Rate limiter to enforce calls per minute limit."""

    def __init__(self, calls_per_minute: int = 60):
        """
        Initialize rate limiter.

        Args:
            calls_per_minute: Maximum calls allowed per minute
        """
        self.min_interval = 60.0 / calls_per_minute
        self.last_call_time: float = 0.0

    def wait(self) -> None:
        """Wait if necessary to respect rate limit."""
        elapsed = time.time() - self.last_call_time
        if elapsed < self.min_interval:
            sleep_time = self.min_interval - elapsed
            time.sleep(sleep_time)
        self.last_call_time = time.time()


class FinnhubClient:
    """
    Client for interacting with the Finnhub API.

    Provides rate-limited access to company profiles and news
    with automatic retry logic for transient failures.

    Example:
        >>> client = FinnhubClient()
        >>> profile = client.get_company_profile("AAPL")
        >>> print(profile["name"])
        Apple Inc

        >>> news = client.get_company_news("AAPL", date(2024, 1, 1), date(2024, 1, 7))
        >>> print(len(news))
        15
    """

    def __init__(self, api_key: str | None = None):
        """
        Initialize FinnhubClient.

        Args:
            api_key: Finnhub API key. Defaults to settings.finnhub_api_key
        """
        self.api_key = api_key or settings.finnhub_api_key
        if not self.api_key:
            raise ValueError("Finnhub API key not configured")

        self.base_url = BASE_URL
        self.rate_limiter = RateLimiter(settings.finnhub_requests_per_minute)
        logger.info("finnhub_client_initialized")

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type((requests.RequestException, TimeoutError)),
    )
    def _make_request(self, endpoint: str, params: dict | None = None) -> dict | list:
        """
        Make a rate-limited, retried request to the Finnhub API.

        Args:
            endpoint: API endpoint (e.g., "stock/profile2")
            params: Query parameters (excluding token)

        Returns:
            JSON response as dict or list

        Raises:
            FinnhubError: On API error responses
            requests.RequestException: On network errors (will retry)
        """
        self.rate_limiter.wait()

        url = f"{self.base_url}/{endpoint}"
        request_params = params.copy() if params else {}
        request_params["token"] = self.api_key

        logger.debug(
            "finnhub_request",
            endpoint=endpoint,
            params={k: v for k, v in request_params.items() if k != "token"},
        )

        response = requests.get(url, params=request_params, timeout=30)

        # Handle rate limiting (429)
        if response.status_code == 429:
            logger.warning("finnhub_rate_limited", endpoint=endpoint)
            raise requests.RequestException("Rate limited")

        # Handle other HTTP errors
        if response.status_code != 200:
            error_msg = f"HTTP {response.status_code}"
            try:
                error_data = response.json()
                if "error" in error_data:
                    error_msg = error_data["error"]
            except (ValueError, KeyError):
                pass
            logger.error(
                "finnhub_http_error",
                status_code=response.status_code,
                error=error_msg,
                endpoint=endpoint,
            )
            raise FinnhubError(error_msg, status_code=response.status_code)

        return response.json()

    def get_company_profile(self, symbol: str) -> dict | None:
        """
        Fetch company profile for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL")

        Returns:
            Dict with company info including:
            - name: Company name
            - ticker: Symbol
            - country: Country code
            - exchange: Exchange name
            - finnhubIndustry: Industry classification
            - ipo: IPO date
            - logo: Logo URL
            - marketCapitalization: Market cap in millions
            - weburl: Company website

            Returns None if profile not found or on error.
        """
        logger.info("get_company_profile_start", symbol=symbol)

        try:
            data = self._make_request("stock/profile2", {"symbol": symbol})

            # Finnhub returns empty dict for unknown symbols
            if not data or not isinstance(data, dict) or not data.get("name"):
                logger.warning("get_company_profile_not_found", symbol=symbol)
                return None

            logger.info(
                "get_company_profile_success",
                symbol=symbol,
                name=data.get("name"),
                industry=data.get("finnhubIndustry"),
            )
            return data

        except FinnhubError as e:
            logger.error(
                "get_company_profile_failed",
                symbol=symbol,
                error=str(e),
            )
            return None

        except Exception as e:
            logger.exception(
                "get_company_profile_unexpected_error",
                symbol=symbol,
                error=str(e),
            )
            return None

    def get_company_news(
        self,
        symbol: str,
        from_date: date,
        to_date: date,
    ) -> list[dict]:
        """
        Fetch company news for a symbol within a date range.

        Args:
            symbol: Ticker symbol (e.g., "AAPL")
            from_date: Start date (inclusive)
            to_date: End date (inclusive)

        Returns:
            List of news articles, each containing:
            - id: Article ID
            - headline: Article headline
            - summary: Article summary
            - source: News source
            - url: Article URL
            - datetime: Unix timestamp
            - category: News category
            - related: Related ticker
            - image: Image URL

            Returns empty list if no news found or on error.
        """
        logger.info(
            "get_company_news_start",
            symbol=symbol,
            from_date=str(from_date),
            to_date=str(to_date),
        )

        try:
            params = {
                "symbol": symbol,
                "from": from_date.isoformat(),
                "to": to_date.isoformat(),
            }

            data = self._make_request("company-news", params)

            if not data or not isinstance(data, list):
                logger.warning("get_company_news_empty", symbol=symbol)
                return []

            logger.info(
                "get_company_news_success",
                symbol=symbol,
                articles=len(data),
                date_range=f"{from_date} to {to_date}",
            )
            return data

        except FinnhubError as e:
            logger.error(
                "get_company_news_failed",
                symbol=symbol,
                error=str(e),
            )
            return []

        except Exception as e:
            logger.exception(
                "get_company_news_unexpected_error",
                symbol=symbol,
                error=str(e),
            )
            return []

    def get_stock_candles(
        self,
        symbol: str,
        from_date: date,
        to_date: date,
        resolution: str = "D",
    ) -> pd.DataFrame:
        """
        Fetch historical OHLCV candlestick data for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL")
            from_date: Start date (inclusive)
            to_date: End date (inclusive)
            resolution: Candle resolution - D (daily), W (weekly), M (monthly),
                        or intraday: 1, 5, 15, 30, 60 minutes

        Returns:
            DataFrame with columns: date, open, high, low, close, volume
            Returns empty DataFrame if no data or on error.
        """
        logger.info(
            "get_stock_candles_start",
            symbol=symbol,
            from_date=str(from_date),
            to_date=str(to_date),
            resolution=resolution,
        )

        try:
            # Convert dates to Unix timestamps
            from_ts = int(datetime.combine(from_date, datetime.min.time()).timestamp())
            to_ts = int(datetime.combine(to_date, datetime.max.time()).timestamp())

            params = {
                "symbol": symbol,
                "resolution": resolution,
                "from": from_ts,
                "to": to_ts,
            }

            data = self._make_request("stock/candle", params)

            # Check for valid response
            if not data or not isinstance(data, dict):
                logger.warning("get_stock_candles_empty", symbol=symbol)
                return pd.DataFrame()

            # Check status - "no_data" means no candles available
            if data.get("s") == "no_data":
                logger.warning("get_stock_candles_no_data", symbol=symbol)
                return pd.DataFrame()

            # Extract OHLCV arrays
            timestamps = data.get("t", [])
            opens = data.get("o", [])
            highs = data.get("h", [])
            lows = data.get("l", [])
            closes = data.get("c", [])
            volumes = data.get("v", [])

            if not timestamps:
                logger.warning("get_stock_candles_empty_response", symbol=symbol)
                return pd.DataFrame()

            # Build DataFrame
            df = pd.DataFrame({
                "ticker": symbol,
                "date": pd.to_datetime(timestamps, unit="s").date,
                "open": opens,
                "high": highs,
                "low": lows,
                "close": closes,
                "volume": volumes,
            })

            # Add adj_close (Finnhub doesn't provide adjusted prices, use close)
            df["adj_close"] = df["close"]

            logger.info(
                "get_stock_candles_success",
                symbol=symbol,
                rows=len(df),
                date_range=f"{df['date'].min()} to {df['date'].max()}" if len(df) > 0 else "N/A",
            )
            return df

        except FinnhubError as e:
            logger.error(
                "get_stock_candles_failed",
                symbol=symbol,
                error=str(e),
            )
            return pd.DataFrame()

        except Exception as e:
            logger.exception(
                "get_stock_candles_unexpected_error",
                symbol=symbol,
                error=str(e),
            )
            return pd.DataFrame()

    def get_quote(self, symbol: str) -> dict | None:
        """
        Fetch real-time quote for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL")

        Returns:
            Dict with quote data:
            - c: Current price
            - d: Change
            - dp: Percent change
            - h: High price of the day
            - l: Low price of the day
            - o: Open price of the day
            - pc: Previous close price
            - t: Timestamp

            Returns None if quote not found or on error.
        """
        logger.info("get_quote_start", symbol=symbol)

        try:
            data = self._make_request("quote", {"symbol": symbol})

            # Check for valid response (c=0 usually means invalid symbol)
            if not data or not isinstance(data, dict) or data.get("c") == 0:
                logger.warning("get_quote_not_found", symbol=symbol)
                return None

            logger.info(
                "get_quote_success",
                symbol=symbol,
                price=data.get("c"),
                change_pct=data.get("dp"),
            )
            return data

        except FinnhubError as e:
            logger.error("get_quote_failed", symbol=symbol, error=str(e))
            return None

        except Exception as e:
            logger.exception("get_quote_unexpected_error", symbol=symbol, error=str(e))
            return None


if __name__ == "__main__":
    # Manual testing
    from datetime import timedelta

    print("Testing FinnhubClient...")

    try:
        client = FinnhubClient()

        # Test company profile
        print("\n--- Company Profile ---")
        profile = client.get_company_profile("AAPL")
        if profile:
            print(f"Name: {profile.get('name')}")
            print(f"Industry: {profile.get('finnhubIndustry')}")
            print(f"Country: {profile.get('country')}")
            print(f"Market Cap: ${profile.get('marketCapitalization', 0):,.0f}M")
        else:
            print("Profile not found")

        # Test company news
        print("\n--- Company News ---")
        end_date = date.today()
        start_date = end_date - timedelta(days=7)
        news = client.get_company_news("AAPL", start_date, end_date)
        print(f"Found {len(news)} articles")
        if news:
            print(f"Latest headline: {news[0].get('headline', 'N/A')[:80]}...")

        # Test stock candles (price data)
        print("\n--- Stock Candles (Price Data) ---")
        candle_end = date.today()
        candle_start = candle_end - timedelta(days=30)
        candles = client.get_stock_candles("AAPL", candle_start, candle_end)
        print(f"Found {len(candles)} daily candles")
        if not candles.empty:
            print(f"Date range: {candles['date'].min()} to {candles['date'].max()}")
            print(f"Latest close: ${candles.iloc[-1]['close']:.2f}")
            print(candles.tail(5).to_string(index=False))

        # Test quote
        print("\n--- Real-time Quote ---")
        quote = client.get_quote("AAPL")
        if quote:
            print(f"Current Price: ${quote.get('c', 0):.2f}")
            print(f"Change: {quote.get('dp', 0):+.2f}%")
            print(f"Day Range: ${quote.get('l', 0):.2f} - ${quote.get('h', 0):.2f}")
        else:
            print("Quote not found")

    except Exception as e:
        print(f"Error: {e}")
