"""
Report rendering module for Trading Signals system.

Generates weekly signals reports in CSV and HTML formats.
Includes top-ranked tickers with scores, metadata, and recent headlines.

Usage:
    python -m app.render_report --top_n 25
    python -m app.render_report --week_start 2025-01-06 --top_n 10
"""

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import structlog
from jinja2 import Environment, FileSystemLoader

from app.config import (
    LONDON_TZ,
    REPORTS_DIR,
    TEMPLATES_DIR,
    get_current_week_start,
    settings,
)
from app.db import fetch_dataframe
from app.utils import configure_logging, parse_date

logger = structlog.get_logger()


def load_weekly_scores(week_start: date, top_n: int) -> pd.DataFrame:
    """
    Load weekly scores with ticker metadata.

    Args:
        week_start: Monday of the target week
        top_n: Number of top tickers to return

    Returns:
        DataFrame with scores and ticker details
    """
    query = """
        SELECT 
            s.rank,
            s.ticker,
            t.name,
            t.sector,
            t.industry,
            s.score,
            s.avg_sentiment,
            s.prior_week_return,
            s.realized_vol_1w,
            s.avg_dollar_vol_20d,
            s.key_drivers,
            s.risk_flags,
            s.model_version,
            s.scored_at,
            t.market_cap,
            t.exchange
        FROM fact_weekly_scores s
        JOIN dim_ticker t ON s.ticker = t.ticker
        WHERE s.week_start_monday = :week_start
        ORDER BY s.rank ASC
        LIMIT :top_n
    """

    df = fetch_dataframe(query, {"week_start": week_start, "top_n": top_n})
    logger.info(
        "scores_loaded",
        week_start=str(week_start),
        count=len(df),
    )
    return df


def load_recent_headlines(
    tickers: list[str],
    lookback_days: int = 7,
    headlines_per_ticker: int = 3,
) -> dict[str, list[dict]]:
    """
    Load recent news headlines for a list of tickers.

    Args:
        tickers: List of ticker symbols
        lookback_days: Days to look back for news
        headlines_per_ticker: Maximum headlines per ticker

    Returns:
        Dict mapping ticker to list of headline dicts
    """
    if not tickers:
        return {}

    # Build query with window function to rank headlines per ticker
    query = """
        WITH ranked_news AS (
            SELECT 
                ticker,
                headline,
                source,
                url,
                published_at,
                ROW_NUMBER() OVER (
                    PARTITION BY ticker 
                    ORDER BY published_at DESC
                ) as rn
            FROM fact_news_raw
            WHERE ticker = ANY(:tickers)
              AND published_at >= NOW() - INTERVAL ':days days'
        )
        SELECT ticker, headline, source, url, published_at
        FROM ranked_news
        WHERE rn <= :limit
        ORDER BY ticker, published_at DESC
    """

    # Use string formatting for interval since params don't work there
    query = query.replace(":days", str(lookback_days))

    df = fetch_dataframe(
        query,
        {"tickers": tickers, "limit": headlines_per_ticker},
    )

    # Group headlines by ticker
    headlines: dict[str, list[dict]] = {t: [] for t in tickers}
    for _, row in df.iterrows():
        ticker = row["ticker"]
        if ticker in headlines:
            headlines[ticker].append({
                "headline": row["headline"],
                "source": row["source"],
                "url": row["url"],
                "published_at": row["published_at"],
            })

    logger.info(
        "headlines_loaded",
        tickers=len(tickers),
        total_headlines=len(df),
    )
    return headlines


def format_number(value: float | None, format_type: str = "default") -> str:
    """
    Format numbers for display.

    Args:
        value: Numeric value
        format_type: 'percent', 'currency', 'millions', or 'default'

    Returns:
        Formatted string
    """
    if value is None:
        return "N/A"

    if format_type == "percent":
        return f"{value * 100:+.2f}%"
    elif format_type == "currency":
        return f"${value:,.2f}"
    elif format_type == "millions":
        if value >= 1_000_000_000:
            return f"${value / 1_000_000_000:.1f}B"
        elif value >= 1_000_000:
            return f"${value / 1_000_000:.1f}M"
        else:
            return f"${value:,.0f}"
    elif format_type == "score":
        return f"{value:.1%}"
    else:
        return f"{value:,.2f}"


def prepare_report_data(
    scores_df: pd.DataFrame,
    headlines: dict[str, list[dict]],
    week_start: date,
) -> dict[str, Any]:
    """
    Prepare data structure for report templates.

    Args:
        scores_df: DataFrame with scores
        headlines: Dict of headlines by ticker
        week_start: Week start date

    Returns:
        Dict with all data for template rendering
    """
    week_end = week_start + timedelta(days=4)  # Friday

    signals = []
    for _, row in scores_df.iterrows():
        ticker = row["ticker"]

        # Parse JSON fields
        key_drivers = row.get("key_drivers")
        if isinstance(key_drivers, str):
            key_drivers = json.loads(key_drivers)
        risk_flags = row.get("risk_flags")
        if isinstance(risk_flags, str):
            risk_flags = json.loads(risk_flags)

        signal = {
            "rank": int(row["rank"]),
            "ticker": ticker,
            "name": row.get("name") or ticker,
            "sector": row.get("sector") or "Unknown",
            "industry": row.get("industry") or "Unknown",
            "score": float(row["score"]),
            "score_pct": format_number(row["score"], "score"),
            "avg_sentiment": row.get("avg_sentiment"),
            "avg_sentiment_fmt": format_number(row.get("avg_sentiment"), "default"),
            "prior_week_return": row.get("prior_week_return"),
            "prior_week_return_fmt": format_number(row.get("prior_week_return"), "percent"),
            "realized_vol": row.get("realized_vol_1w"),
            "realized_vol_fmt": format_number(row.get("realized_vol_1w"), "percent"),
            "avg_dollar_vol": row.get("avg_dollar_vol_20d"),
            "avg_dollar_vol_fmt": format_number(row.get("avg_dollar_vol_20d"), "millions"),
            "market_cap": row.get("market_cap"),
            "market_cap_fmt": format_number(row.get("market_cap"), "millions"),
            "exchange": row.get("exchange") or "N/A",
            "key_drivers": key_drivers or [],
            "risk_flags": risk_flags or [],
            "headlines": headlines.get(ticker, []),
        }
        signals.append(signal)

    # Get model version from first row
    model_version = scores_df["model_version"].iloc[0] if len(scores_df) > 0 else "unknown"
    scored_at = scores_df["scored_at"].iloc[0] if len(scores_df) > 0 else datetime.now(LONDON_TZ)

    return {
        "week_start": week_start,
        "week_end": week_end,
        "week_label": f"{week_start.strftime('%b %d')} - {week_end.strftime('%b %d, %Y')}",
        "generated_at": datetime.now(LONDON_TZ),
        "model_version": model_version,
        "scored_at": scored_at,
        "total_signals": len(signals),
        "signals": signals,
    }


def generate_csv(data: dict[str, Any], output_path: Path) -> Path:
    """
    Generate CSV report.

    Args:
        data: Report data dict
        output_path: Output file path

    Returns:
        Path to generated file
    """
    rows = []
    for s in data["signals"]:
        rows.append({
            "rank": s["rank"],
            "ticker": s["ticker"],
            "name": s["name"],
            "sector": s["sector"],
            "industry": s["industry"],
            "score": s["score"],
            "avg_sentiment": s["avg_sentiment"],
            "prior_week_return": s["prior_week_return"],
            "realized_vol_1w": s["realized_vol"],
            "avg_dollar_vol_20d": s["avg_dollar_vol"],
            "market_cap": s["market_cap"],
            "exchange": s["exchange"],
            "risk_flags": "; ".join(s["risk_flags"]) if s["risk_flags"] else "",
            "week_start": data["week_start"],
            "model_version": data["model_version"],
        })

    df = pd.DataFrame(rows)
    df.to_csv(output_path, index=False)

    logger.info("csv_generated", path=str(output_path), rows=len(df))
    return output_path


def generate_html(data: dict[str, Any], output_path: Path) -> Path:
    """
    Generate HTML report using Jinja2 template.

    Args:
        data: Report data dict
        output_path: Output file path

    Returns:
        Path to generated file
    """
    # Set up Jinja2 environment
    env = Environment(
        loader=FileSystemLoader(TEMPLATES_DIR),
        autoescape=True,
    )

    # Add custom filters
    env.filters["format_number"] = format_number

    # Load and render template
    template = env.get_template("report.html.j2")
    html = template.render(**data)

    output_path.write_text(html, encoding="utf-8")

    logger.info("html_generated", path=str(output_path))
    return output_path


def render_report(
    week_start: date | None = None,
    top_n: int = 25,
) -> dict[str, Path]:
    """
    Generate weekly signals report in CSV and HTML formats.

    Args:
        week_start: Monday of target week (default: current week)
        top_n: Number of top signals to include

    Returns:
        Dict with paths to generated files
    """
    configure_logging()

    # Default to latest scored week (usually next week)
    if week_start is None:
        # Try to find latest scored week
        query = """
            SELECT MAX(week_start_monday) as latest_week
            FROM fact_weekly_scores
        """
        from app.db import fetch_one
        result = fetch_one(query)
        if result and result.get("latest_week"):
            week_start = result["latest_week"]
        else:
            # Fallback to next week if no scores found
            from app.config import get_next_week_start
            week_start = get_next_week_start()

    logger.info(
        "render_report_start",
        week_start=str(week_start),
        top_n=top_n,
    )

    # Ensure reports directory exists
    REPORTS_DIR.mkdir(exist_ok=True)

    # Load data
    scores_df = load_weekly_scores(week_start, top_n)

    if scores_df.empty:
        logger.warning("no_scores_found", week_start=str(week_start))
        raise ValueError(f"No scores found for week starting {week_start}")

    # Load headlines for scored tickers
    tickers = scores_df["ticker"].tolist()
    headlines = load_recent_headlines(tickers)

    # Prepare report data
    data = prepare_report_data(scores_df, headlines, week_start)

    # Generate output file paths
    base_name = f"{week_start}_signals"
    csv_path = REPORTS_DIR / f"{base_name}.csv"
    html_path = REPORTS_DIR / f"{base_name}.html"

    # Generate reports
    generate_csv(data, csv_path)
    generate_html(data, html_path)

    logger.info(
        "render_report_complete",
        week_start=str(week_start),
        signals=len(data["signals"]),
        csv=str(csv_path),
        html=str(html_path),
    )

    return {
        "csv": csv_path,
        "html": html_path,
    }


def main() -> None:
    """CLI entry point for report rendering."""
    parser = argparse.ArgumentParser(
        description="Generate weekly signals report",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--top_n",
        type=int,
        default=settings.default_top_n,
        help="Number of top signals to include",
    )
    parser.add_argument(
        "--week_start",
        type=str,
        default=None,
        help="Week start date (YYYY-MM-DD), defaults to current week",
    )

    args = parser.parse_args()

    # Parse week_start if provided
    week_start = None
    if args.week_start:
        week_start = parse_date(args.week_start)

    try:
        paths = render_report(week_start=week_start, top_n=args.top_n)

        # Print summary
        print("\n" + "=" * 60)
        print("REPORT GENERATION COMPLETE")
        print("=" * 60)
        print(f"CSV:  {paths['csv']}")
        print(f"HTML: {paths['html']}")
        print("=" * 60)

    except ValueError as e:
        print(f"\nError: {e}")
        print("Make sure to run score_week before rendering the report.")


if __name__ == "__main__":
    main()
