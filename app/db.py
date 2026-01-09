"""
Database module for Trading Signals system.

Provides:
- SQLAlchemy engine and session management
- Connection pooling with SSL support for Neon Postgres
- Upsert helpers for idempotent data ingestion
- Health check and utility functions
"""

import contextlib
from collections.abc import Generator
from typing import Any

import pandas as pd
import structlog
from sqlalchemy import MetaData, Table, create_engine, inspect, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.config import settings

logger = structlog.get_logger()

# =============================================================================
# ENGINE SETUP
# =============================================================================


def create_db_engine() -> Engine:
    """
    Create SQLAlchemy engine with connection pooling.

    Configured for Neon Postgres with SSL.

    Returns:
        SQLAlchemy Engine instance
    """
    connect_args = {}

    # Add SSL settings if using Neon or remote Postgres
    if "neon.tech" in settings.database_url or "sslmode=require" in settings.database_url:
        connect_args["sslmode"] = "require"

    engine = create_engine(
        settings.database_url,
        poolclass=QueuePool,
        pool_size=5,
        max_overflow=10,
        pool_pre_ping=True,  # Verify connections before use
        pool_recycle=3600,  # Recycle connections after 1 hour
        connect_args=connect_args,
        echo=settings.log_level == "DEBUG",
    )

    logger.info("database_engine_created", url=settings.database_url[:50] + "...")
    return engine


# Global engine instance
engine = create_db_engine()

# Session factory
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


# =============================================================================
# SESSION MANAGEMENT
# =============================================================================


@contextlib.contextmanager
def get_session() -> Generator[Session, None, None]:
    """
    Context manager for database sessions.

    Handles commit on success, rollback on exception.

    Yields:
        SQLAlchemy Session

    Example:
        with get_session() as session:
            session.execute(text("SELECT 1"))
    """
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_raw_connection():
    """Get a raw database connection for direct SQL execution."""
    return engine.connect()


# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================


def test_connection() -> bool:
    """
    Test database connection.

    Returns:
        True if connection successful, False otherwise
    """
    try:
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1"))
            result.fetchone()
        logger.info("database_connection_test", status="success")
        return True
    except Exception as e:
        logger.error("database_connection_test", status="failed", error=str(e))
        return False


def table_exists(table_name: str) -> bool:
    """
    Check if a table exists in the database.

    Args:
        table_name: Name of the table to check

    Returns:
        True if table exists
    """
    inspector = inspect(engine)
    return table_name in inspector.get_table_names()


def execute_sql(sql: str) -> None:
    """
    Execute raw SQL statement (for DDL operations).

    Args:
        sql: SQL statement to execute
    """
    with engine.connect() as conn:
        # Split by semicolons and execute each statement
        statements = [s.strip() for s in sql.split(";") if s.strip()]
        for statement in statements:
            conn.execute(text(statement))
        conn.commit()
    logger.info("sql_executed", statements=len(statements))


def execute_sql_file(filepath: str) -> None:
    """
    Execute SQL from a file.

    Args:
        filepath: Path to SQL file
    """
    with open(filepath) as f:
        sql = f.read()
    execute_sql(sql)
    logger.info("sql_file_executed", filepath=filepath)


# =============================================================================
# UPSERT HELPERS
# =============================================================================


def upsert_dataframe(
    df: pd.DataFrame,
    table_name: str,
    conflict_columns: list[str],
    update_columns: list[str] | None = None,
) -> int:
    """
    Upsert a DataFrame into a table using PostgreSQL ON CONFLICT.

    Args:
        df: DataFrame to upsert
        table_name: Target table name
        conflict_columns: Columns that define uniqueness (for ON CONFLICT)
        update_columns: Columns to update on conflict (default: all non-conflict columns)

    Returns:
        Number of rows affected

    Example:
        upsert_dataframe(
            df=prices_df,
            table_name="fact_price_daily",
            conflict_columns=["ticker", "date"],
            update_columns=["open", "high", "low", "close", "volume"]
        )
    """
    if df.empty:
        logger.debug("upsert_skipped", table=table_name, reason="empty_dataframe")
        return 0

    # Determine columns to update
    if update_columns is None:
        update_columns = [col for col in df.columns if col not in conflict_columns]

    records = df.to_dict(orient="records")

    # Reflect table from database to ensure excluded.* has real columns
    target_table = Table(table_name, MetaData(), autoload_with=engine)

    with get_session() as session:
        # Build the insert statement
        stmt = insert(target_table).values(records)

        # Build the ON CONFLICT DO UPDATE clause
        if update_columns:
            update_dict = {col: getattr(stmt.excluded, col) for col in update_columns}
            stmt = stmt.on_conflict_do_update(
                index_elements=conflict_columns, set_=update_dict
            )
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=conflict_columns)

        result = session.execute(stmt)
        row_count = result.rowcount if hasattr(result, "rowcount") else len(records)

    logger.info(
        "upsert_completed",
        table=table_name,
        records=len(records),
        conflicts_on=conflict_columns,
    )
    return row_count


def bulk_upsert(
    records: list[dict[str, Any]],
    table_name: str,
    conflict_columns: list[str],
    update_columns: list[str] | None = None,
    batch_size: int = 1000,
) -> int:
    """
    Bulk upsert records in batches.

    Args:
        records: List of dicts to upsert
        table_name: Target table name
        conflict_columns: Columns that define uniqueness
        update_columns: Columns to update on conflict
        batch_size: Number of records per batch

    Returns:
        Total rows affected
    """
    if not records:
        return 0

    total_affected = 0

    for i in range(0, len(records), batch_size):
        batch = records[i : i + batch_size]
        df = pd.DataFrame(batch)
        affected = upsert_dataframe(df, table_name, conflict_columns, update_columns)
        total_affected += affected
        logger.debug(
            "bulk_upsert_batch",
            table=table_name,
            batch_start=i,
            batch_size=len(batch),
            affected=affected,
        )

    return total_affected


def insert_ignore(
    df: pd.DataFrame,
    table_name: str,
    conflict_columns: list[str],
) -> int:
    """
    Insert records, ignoring conflicts (for deduplication).

    Args:
        df: DataFrame to insert
        table_name: Target table name
        conflict_columns: Columns that define uniqueness

    Returns:
        Number of new rows inserted
    """
    if df.empty:
        return 0

    records = df.to_dict(orient="records")

    # Reflect table from database to ensure excluded.* has real columns
    target_table = Table(table_name, MetaData(), autoload_with=engine)

    with get_session() as session:
        stmt = insert(target_table).values(records)
        stmt = stmt.on_conflict_do_nothing(index_elements=conflict_columns)
        result = session.execute(stmt)
        row_count = result.rowcount if hasattr(result, "rowcount") else 0

    logger.info(
        "insert_ignore_completed",
        table=table_name,
        attempted=len(records),
        inserted=row_count,
    )
    return row_count


# =============================================================================
# QUERY HELPERS
# =============================================================================


def fetch_dataframe(query: str, params: dict | None = None) -> pd.DataFrame:
    """
    Execute a query and return results as a DataFrame.

    Args:
        query: SQL query string
        params: Optional parameters for the query

    Returns:
        DataFrame with query results
    """
    with engine.connect() as conn:
        df = pd.read_sql(text(query), conn, params=params)
    return df


def fetch_one(query: str, params: dict | None = None) -> dict | None:
    """
    Execute a query and return a single row as a dict.

    Args:
        query: SQL query string
        params: Optional parameters

    Returns:
        Dict with column names as keys, or None if no results
    """
    with engine.connect() as conn:
        result = conn.execute(text(query), params or {})
        row = result.fetchone()
        if row:
            return dict(row._mapping)
    return None


def fetch_scalar(query: str, params: dict | None = None) -> Any:
    """
    Execute a query and return a single scalar value.

    Args:
        query: SQL query string
        params: Optional parameters

    Returns:
        Single value from first column of first row
    """
    with engine.connect() as conn:
        result = conn.execute(text(query), params or {})
        row = result.fetchone()
        if row:
            return row[0]
    return None


# =============================================================================
# SCHEMA MANAGEMENT
# =============================================================================


def get_table_row_count(table_name: str) -> int:
    """Get row count for a table."""
    return fetch_scalar(f"SELECT COUNT(*) FROM {table_name}") or 0


def get_table_info() -> pd.DataFrame:
    """Get information about all tables in the database."""
    query = """
        SELECT 
            table_name,
            (SELECT COUNT(*) FROM information_schema.columns 
             WHERE columns.table_name = tables.table_name) as column_count
        FROM information_schema.tables 
        WHERE table_schema = 'public'
        ORDER BY table_name
    """
    return fetch_dataframe(query)


if __name__ == "__main__":
    # Test database connection
    print("Testing database connection...")
    if test_connection():
        print("✓ Connection successful!")

        # Show tables if any exist
        inspector = inspect(engine)
        tables = inspector.get_table_names()
        if tables:
            print(f"\nExisting tables: {tables}")
            for table in tables:
                count = get_table_row_count(table)
                print(f"  - {table}: {count:,} rows")
        else:
            print("\nNo tables found. Run schema.sql to create tables.")
    else:
        print("✗ Connection failed!")
