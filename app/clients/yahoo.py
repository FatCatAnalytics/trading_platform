"""
Yahoo Finance client for fetching historical stock price data.

Uses yfinance library to fetch OHLCV data from Yahoo Finance.
No API key required - completely free.
"""

from datetime import date, timedelta

import pandas as pd
import structlog
import yfinance as yf

logger = structlog.get_logger()


class YahooFinanceClient:
    """
    Client for fetching stock data from Yahoo Finance via yfinance.

    Example:
        >>> client = YahooFinanceClient()
        >>> df = client.get_historical_prices("AAPL", date(2024, 1, 1), date(2024, 1, 31))
        >>> print(df.head())
    """

    def __init__(self):
        """Initialize YahooFinanceClient."""
        logger.info("yahoo_finance_client_initialized")

    def get_historical_prices(
        self,
        symbol: str,
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        """
        Fetch historical OHLCV data for a symbol.

        Args:
            symbol: Ticker symbol (e.g., "AAPL")
            start_date: Start date (inclusive)
            end_date: End date (inclusive)

        Returns:
            DataFrame with columns: ticker, date, open, high, low, close, volume, adj_close
            Returns empty DataFrame if no data or on error.
        """
        logger.debug(
            "get_historical_prices_start",
            symbol=symbol,
            start_date=str(start_date),
            end_date=str(end_date),
        )

        try:
            # yfinance end_date is exclusive, so add 1 day
            end_date_adj = end_date + timedelta(days=1)

            # Create ticker object
            ticker = yf.Ticker(symbol)

            # Fetch historical data
            df = ticker.history(
                start=start_date.isoformat(),
                end=end_date_adj.isoformat(),
                interval="1d",
                auto_adjust=False,  # Get raw OHLC + separate Adj Close
            )

            if df.empty:
                logger.warning("get_historical_prices_empty", symbol=symbol)
                return pd.DataFrame()

            # Reset index to get Date as a column
            df = df.reset_index()

            # Rename columns to match our schema
            df = df.rename(columns={
                "Date": "date",
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Volume": "volume",
                "Adj Close": "adj_close",
            })

            # Add ticker column
            df["ticker"] = symbol

            # Convert date to date type (remove time component)
            df["date"] = pd.to_datetime(df["date"]).dt.date

            # Select and order columns
            columns = ["ticker", "date", "open", "high", "low", "close", "volume", "adj_close"]
            df = df[[col for col in columns if col in df.columns]]

            # Drop any rows with NaN in critical columns
            df = df.dropna(subset=["open", "high", "low", "close", "volume"])

            logger.debug(
                "get_historical_prices_success",
                symbol=symbol,
                rows=len(df),
                date_range=f"{df['date'].min()} to {df['date'].max()}" if len(df) > 0 else "N/A",
            )
            return df

        except Exception as e:
            logger.error(
                "get_historical_prices_failed",
                symbol=symbol,
                error=str(e),
            )
            return pd.DataFrame()

    def get_multiple_prices(
        self,
        symbols: list[str],
        start_date: date,
        end_date: date,
    ) -> pd.DataFrame:
        """
        Fetch historical prices for multiple symbols efficiently.

        Args:
            symbols: List of ticker symbols
            start_date: Start date (inclusive)
            end_date: End date (inclusive)

        Returns:
            DataFrame with all tickers combined
        """
        logger.info(
            "get_multiple_prices_start",
            symbols_count=len(symbols),
            start_date=str(start_date),
            end_date=str(end_date),
        )

        try:
            # yfinance end_date is exclusive, so add 1 day
            end_date_adj = end_date + timedelta(days=1)

            # Download all at once (more efficient)
            df = yf.download(
                tickers=symbols,
                start=start_date.isoformat(),
                end=end_date_adj.isoformat(),
                interval="1d",
                auto_adjust=False,
                group_by="ticker",
                threads=True,
                progress=False,
            )

            if df.empty:
                logger.warning("get_multiple_prices_empty")
                return pd.DataFrame()

            # Process multi-level columns if multiple symbols
            all_data = []

            if len(symbols) == 1:
                # Single ticker - simpler structure
                symbol = symbols[0]
                df = df.reset_index()
                df["ticker"] = symbol
                df = df.rename(columns={
                    "Date": "date",
                    "Open": "open",
                    "High": "high",
                    "Low": "low",
                    "Close": "close",
                    "Volume": "volume",
                    "Adj Close": "adj_close",
                })
                all_data.append(df)
            else:
                # Multiple tickers - multi-level columns
                for symbol in symbols:
                    try:
                        if symbol not in df.columns.get_level_values(0):
                            continue
                        ticker_df = df[symbol].copy()
                        ticker_df = ticker_df.reset_index()
                        ticker_df["ticker"] = symbol
                        ticker_df = ticker_df.rename(columns={
                            "Date": "date",
                            "Open": "open",
                            "High": "high",
                            "Low": "low",
                            "Close": "close",
                            "Volume": "volume",
                            "Adj Close": "adj_close",
                        })
                        # Drop rows with all NaN
                        ticker_df = ticker_df.dropna(subset=["open", "high", "low", "close"])
                        if not ticker_df.empty:
                            all_data.append(ticker_df)
                    except Exception as e:
                        logger.warning(
                            "get_multiple_prices_ticker_failed",
                            symbol=symbol,
                            error=str(e),
                        )

            if not all_data:
                return pd.DataFrame()

            # Combine all DataFrames
            result = pd.concat(all_data, ignore_index=True)

            # Convert date to date type
            result["date"] = pd.to_datetime(result["date"]).dt.date

            # Select columns
            columns = ["ticker", "date", "open", "high", "low", "close", "volume", "adj_close"]
            result = result[[col for col in columns if col in result.columns]]

            logger.info(
                "get_multiple_prices_success",
                symbols_requested=len(symbols),
                symbols_with_data=result["ticker"].nunique(),
                total_rows=len(result),
            )
            return result

        except Exception as e:
            logger.error(
                "get_multiple_prices_failed",
                error=str(e),
            )
            return pd.DataFrame()

    def get_quote(self, symbol: str) -> dict | None:
        """
        Fetch current quote/info for a symbol.

        Args:
            symbol: Ticker symbol

        Returns:
            Dict with quote info or None on error
        """
        try:
            ticker = yf.Ticker(symbol)
            info = ticker.info

            if not info or "regularMarketPrice" not in info:
                return None

            return {
                "symbol": symbol,
                "price": info.get("regularMarketPrice"),
                "change": info.get("regularMarketChange"),
                "change_percent": info.get("regularMarketChangePercent"),
                "volume": info.get("regularMarketVolume"),
                "market_cap": info.get("marketCap"),
                "name": info.get("shortName"),
            }
        except Exception as e:
            logger.error("get_quote_failed", symbol=symbol, error=str(e))
            return None


if __name__ == "__main__":
    from datetime import timedelta

    print("Testing YahooFinanceClient...")

    client = YahooFinanceClient()

    # Test single ticker
    print("\n--- Single Ticker (AAPL) ---")
    end_date = date.today()
    start_date = end_date - timedelta(days=30)
    df = client.get_historical_prices("AAPL", start_date, end_date)
    print(f"Rows: {len(df)}")
    if not df.empty:
        print(f"Date range: {df['date'].min()} to {df['date'].max()}")
        print(df.tail(5).to_string(index=False))

    # Test multiple tickers
    print("\n--- Multiple Tickers ---")
    symbols = ["AAPL", "MSFT", "GOOG", "INVALID_TICKER"]
    df_multi = client.get_multiple_prices(symbols, start_date, end_date)
    print(f"Total rows: {len(df_multi)}")
    print(f"Tickers with data: {df_multi['ticker'].unique().tolist() if not df_multi.empty else []}")

    # Test quote
    print("\n--- Quote ---")
    quote = client.get_quote("AAPL")
    if quote:
        print(f"Price: ${quote['price']:.2f}")
        print(f"Change: {quote['change_percent']:.2f}%")
