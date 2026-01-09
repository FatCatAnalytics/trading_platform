"""
News enrichment module for Trading Signals system.

Enriches raw news articles with:
- Sentiment scores (FinBERT - specialized financial sentiment model)
- Event type classification (rule-based)
- Direction determination (pos/neg/neutral)

Usage:
    python -m app.enrich_news --lookback_days 8
    python -m app.enrich_news --force  # Re-enrich all articles
"""

import argparse
import re
from datetime import date, datetime, timedelta

import pandas as pd
import structlog
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import (
    EVENT_KEYWORDS,
    LONDON_TZ,
    NEGATIVE_KEYWORDS,
    POSITIVE_KEYWORDS,
    settings,
)
from app.db import fetch_dataframe, get_session, upsert_dataframe
from app.news_quality import calculate_quality_score

logger = structlog.get_logger()

# Lazy-load FinBERT to avoid slow import on module load
_finbert_client = None


def get_finbert_client():
    """Get or initialize FinBERT client (lazy-loaded singleton)."""
    global _finbert_client
    if _finbert_client is None:
        from app.clients.finbert import FinBERTClient
        _finbert_client = FinBERTClient()
    return _finbert_client


# =============================================================================
# SENTIMENT ANALYSIS
# =============================================================================


def compute_rule_based_sentiment(headline: str, summary: str | None = None) -> float:
    """
    Compute sentiment score using keyword matching.

    Scores range from -1.0 (very negative) to +1.0 (very positive).
    Uses POSITIVE_KEYWORDS and NEGATIVE_KEYWORDS from config.

    Args:
        headline: Article headline
        summary: Optional article summary

    Returns:
        Sentiment score between -1.0 and +1.0
    """
    text = headline.lower()
    if summary:
        text = f"{text} {summary.lower()}"

    # Tokenize text (simple word boundary split)
    words = set(re.findall(r"\b[a-z]+\b", text))

    pos_count = len(words & POSITIVE_KEYWORDS)
    neg_count = len(words & NEGATIVE_KEYWORDS)

    total = pos_count + neg_count
    if total == 0:
        return 0.0

    # Score = (positive - negative) / total, normalized to [-1, 1]
    score = (pos_count - neg_count) / total
    return round(max(-1.0, min(1.0, score)), 4)


def try_finnhub_sentiment(symbol: str) -> dict | None:
    """
    Try to fetch sentiment from Finnhub's news sentiment endpoint.

    Note: This endpoint is typically not available on free tier.
    Returns None on any failure.

    Args:
        symbol: Ticker symbol

    Returns:
        Dict with 'buzz' and 'sentiment' data, or None on failure
    """
    import requests

    if not settings.finnhub_api_key:
        return None

    try:
        url = "https://finnhub.io/api/v1/news-sentiment"
        params = {"symbol": symbol, "token": settings.finnhub_api_key}

        response = requests.get(url, params=params, timeout=10)

        # Free tier typically returns 403 or empty response
        if response.status_code != 200:
            logger.debug(
                "finnhub_sentiment_unavailable",
                symbol=symbol,
                status_code=response.status_code,
            )
            return None

        data = response.json()

        # Check if we got valid sentiment data
        if not data or "sentiment" not in data:
            return None

        logger.info(
            "finnhub_sentiment_fetched",
            symbol=symbol,
            score=data.get("sentiment", {}).get("bullishPercent"),
        )
        return data

    except Exception as e:
        logger.debug("finnhub_sentiment_failed", symbol=symbol, error=str(e))
        return None


# =============================================================================
# EVENT CLASSIFICATION
# =============================================================================


def classify_event_type(headline: str, summary: str | None = None) -> str:
    """
    Classify the event type of a news article.

    Uses EVENT_KEYWORDS from config to match article text to event categories.

    Args:
        headline: Article headline
        summary: Optional article summary

    Returns:
        Event type: 'earnings', 'm&a', 'guidance', 'fda', 'financing',
                   'contract', 'litigation', 'macro', or 'other'
    """
    text = headline.lower()
    if summary:
        text = f"{text} {summary.lower()}"

    # Count keyword matches for each event type
    scores: dict[str, int] = {}
    for event_type, keywords in EVENT_KEYWORDS.items():
        count = sum(1 for kw in keywords if kw in text)
        if count > 0:
            scores[event_type] = count

    if not scores:
        return "other"

    # Return event type with highest match count
    return max(scores, key=lambda k: scores[k])


def determine_direction(sentiment_score: float) -> str:
    """
    Determine direction based on sentiment score.

    Args:
        sentiment_score: Score between -1.0 and +1.0

    Returns:
        'pos', 'neg', or 'neutral'
    """
    if sentiment_score > 0.1:
        return "pos"
    elif sentiment_score < -0.1:
        return "neg"
    else:
        return "neutral"


def determine_certainty(headline: str, summary: str | None = None) -> str:
    """
    Classify certainty level of the news.

    Args:
        headline: Article headline
        summary: Optional article summary

    Returns:
        'confirmed', 'rumor', or 'speculation'
    """
    text = headline.lower()
    if summary:
        text = f"{text} {summary.lower()}"

    rumor_keywords = {"rumor", "rumour", "reportedly", "allegedly", "may", "might", "could"}
    speculation_keywords = {"speculation", "speculate", "expected", "anticipate", "likely"}

    words = set(re.findall(r"\b[a-z]+\b", text))

    if words & rumor_keywords:
        return "rumor"
    elif words & speculation_keywords:
        return "speculation"
    else:
        return "confirmed"


# =============================================================================
# ENRICHMENT PIPELINE
# =============================================================================


def get_unenriched_news(lookback_days: int) -> pd.DataFrame:
    """
    Query news articles that haven't been enriched yet.

    Args:
        lookback_days: Only process news published within this many days

    Returns:
        DataFrame with raw news articles to enrich
    """
    cutoff_date = datetime.now(LONDON_TZ) - timedelta(days=lookback_days)

    query = """
        SELECT 
            r.news_id,
            r.ticker,
            r.headline,
            r.summary,
            r.published_at
        FROM fact_news_raw r
        WHERE r.news_id NOT IN (SELECT news_id FROM fact_news_enriched)
          AND r.published_at >= :cutoff_date
        ORDER BY r.published_at DESC
    """

    df = fetch_dataframe(query, {"cutoff_date": cutoff_date})
    logger.info("unenriched_news_queried", count=len(df), lookback_days=lookback_days)
    return df


def get_all_news(lookback_days: int) -> pd.DataFrame:
    """
    Query all news articles within lookback period (for force re-enrichment).

    Args:
        lookback_days: Only process news published within this many days

    Returns:
        DataFrame with all raw news articles
    """
    cutoff_date = datetime.now(LONDON_TZ) - timedelta(days=lookback_days)

    query = """
        SELECT 
            r.news_id,
            r.ticker,
            r.headline,
            r.summary,
            r.published_at
        FROM fact_news_raw r
        WHERE r.published_at >= :cutoff_date
        ORDER BY r.published_at DESC
    """

    df = fetch_dataframe(query, {"cutoff_date": cutoff_date})
    logger.info("all_news_queried", count=len(df), lookback_days=lookback_days)
    return df


def enrich_article(
    row: pd.Series, 
    ticker_sentiment_cache: dict[str, dict | None],
    use_finbert: bool = True
) -> dict:
    """
    Enrich a single news article with sentiment and classification.

    Uses FinBERT for sentiment analysis (specialized financial model),
    with rule-based fallback for event classification.

    Args:
        row: DataFrame row with news article data
        ticker_sentiment_cache: Cache of Finnhub sentiment by ticker (legacy)
        use_finbert: Whether to use FinBERT for sentiment (default: True)

    Returns:
        Dict with enriched article data for fact_news_enriched table
    """
    ticker = row["ticker"]
    headline = row["headline"] or ""
    summary = row.get("summary")

    # Initialize variables
    sentiment_score: float | None = None
    sentiment_confidence: float | None = None
    uncertainty_score: float | None = None
    is_forward_looking: bool = False
    sentiment_source = "rule"
    event_type = "other"
    direction = "neutral"
    certainty = "confirmed"
    relevance = 0.5

    # Combine headline + summary for analysis
    full_text = headline
    if summary:
        full_text = f"{headline}. {summary}"

    # 1. Try FinBERT (Best for financial sentiment)
    if use_finbert:
        try:
            finbert = get_finbert_client()
            analysis = finbert.analyze_sentiment(full_text, ticker=ticker)
            
            sentiment_score = analysis.get("sentiment_score")
            sentiment_confidence = analysis.get("confidence")
            uncertainty_score = analysis.get("uncertainty_score")
            is_forward_looking = analysis.get("is_forward_looking", False)
            sentiment_source = "finbert"
            
            logger.debug(
                "finbert_sentiment",
                ticker=ticker,
                score=sentiment_score,
                confidence=sentiment_confidence,
                uncertainty=uncertainty_score,
                forward_looking=is_forward_looking,
            )
        except Exception as e:
            logger.warning("finbert_enrichment_failed", news_id=row["news_id"], error=str(e))
            # Fall through to rule-based

    # 2. Fallback to rule-based sentiment
    if sentiment_score is None:
        sentiment_score = compute_rule_based_sentiment(headline, summary)
        sentiment_source = "rule"
        sentiment_confidence = 0.5  # Lower confidence for rule-based
        uncertainty_score = 0.0
        is_forward_looking = False

    # Classify event type (rule-based - FinBERT doesn't do this)
    event_type = classify_event_type(headline, summary)

    # Determine direction based on sentiment score
    direction = determine_direction(sentiment_score)

    # Determine certainty (rule-based)
    certainty = determine_certainty(headline, summary)

    # Compute relevance (simple heuristic based on text length)
    text_length = len(headline) + (len(summary) if summary else 0)
    relevance = min(1.0, text_length / 500)

    # Calculate quality scores
    source = row.get("source")
    url = row.get("url")
    quality_scores = calculate_quality_score(
        ticker=ticker,
        headline=headline,
        summary=summary,
        source=source,
        url=url,
    )

    return {
        "news_id": row["news_id"],
        "ticker": ticker,
        "sentiment_score": sentiment_score,
        "sentiment_source": sentiment_source,
        "sentiment_confidence": round(sentiment_confidence, 4) if sentiment_confidence else None,
        "uncertainty_score": round(uncertainty_score, 4) if uncertainty_score else None,
        "is_forward_looking": is_forward_looking,
        "relevance": round(relevance, 4),
        "event_type": event_type,
        "direction": direction,
        "certainty": certainty,
        # Quality scores
        "quality_score": quality_scores["quality_score"],
        "source_credibility_score": quality_scores["source_credibility_score"],
        "content_quality_score": quality_scores["content_quality_score"],
        "ticker_relevance_score": quality_scores["ticker_relevance_score"],
    }


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type(Exception),
)
def save_enriched_news(enriched_df: pd.DataFrame) -> int:
    """
    Save enriched news articles to fact_news_enriched table.

    Uses upsert to handle force re-enrichment scenario.

    Args:
        enriched_df: DataFrame with enriched article data

    Returns:
        Number of rows affected
    """
    if enriched_df.empty:
        return 0

    return upsert_dataframe(
        df=enriched_df,
        table_name="fact_news_enriched",
        conflict_columns=["news_id"],
        update_columns=[
            "ticker",
            "sentiment_score",
            "sentiment_source",
            "sentiment_confidence",
            "uncertainty_score",
            "is_forward_looking",
            "relevance",
            "event_type",
            "direction",
            "certainty",
            # Quality scores
            "quality_score",
            "source_credibility_score",
            "content_quality_score",
            "ticker_relevance_score",
        ],
    )


def enrich_news(lookback_days: int = 8, force: bool = False) -> dict:
    """
    Main enrichment pipeline.

    Uses FinBERT for sentiment analysis - a BERT model fine-tuned on financial text.
    Much more accurate than general-purpose LLMs for stock news sentiment.

    Args:
        lookback_days: Only process news published within this many days
        force: If True, re-enrich all articles (not just unenriched)

    Returns:
        Dict with enrichment statistics
    """
    logger.info("enrich_news_start", lookback_days=lookback_days, force=force)

    # Get articles to process
    if force:
        news_df = get_all_news(lookback_days)
    else:
        news_df = get_unenriched_news(lookback_days)

    if news_df.empty:
        logger.info("enrich_news_complete", processed=0, reason="no_articles")
        return {"processed": 0, "finbert_count": 0, "rule_count": 0}

    # Initialize FinBERT (loads model once)
    use_finbert = True
    try:
        logger.info("loading_finbert_model")
        finbert = get_finbert_client()
        logger.info("finbert_ready", model="ProsusAI/finbert")
    except Exception as e:
        logger.warning("finbert_init_failed", error=str(e))
        use_finbert = False

    # Process articles
    ticker_sentiment_cache: dict[str, dict | None] = {}  # Legacy, unused with FinBERT
    enriched_records: list[dict] = []
    
    total = len(news_df)
    logger.info("processing_articles", total=total)

    for idx, (_, row) in enumerate(news_df.iterrows()):
        try:
            enriched = enrich_article(row, ticker_sentiment_cache, use_finbert=use_finbert)
            enriched_records.append(enriched)
            
            # Log progress every 50 articles
            if (idx + 1) % 50 == 0:
                logger.info("enrichment_progress", processed=idx + 1, total=total)
                
        except Exception as e:
            logger.error(
                "enrich_article_failed",
                news_id=row["news_id"],
                ticker=row["ticker"],
                error=str(e),
            )
            continue

    if not enriched_records:
        logger.info("enrich_news_complete", processed=0, reason="all_failed")
        return {"processed": 0, "finbert_count": 0, "rule_count": 0}

    # Convert to DataFrame and save
    enriched_df = pd.DataFrame(enriched_records)

    # Save to database
    rows_affected = save_enriched_news(enriched_df)

    # Calculate statistics
    finbert_count = (enriched_df["sentiment_source"] == "finbert").sum()
    rule_count = (enriched_df["sentiment_source"] == "rule").sum()

    # Event type distribution
    event_distribution = enriched_df["event_type"].value_counts().to_dict()

    # Direction distribution
    direction_distribution = enriched_df["direction"].value_counts().to_dict()
    
    # Sentiment statistics
    avg_sentiment = enriched_df["sentiment_score"].mean()
    pos_count = (enriched_df["sentiment_score"] > 0.1).sum()
    neg_count = (enriched_df["sentiment_score"] < -0.1).sum()
    
    # New feature statistics
    avg_confidence = enriched_df["sentiment_confidence"].mean() if "sentiment_confidence" in enriched_df else 0
    high_confidence_count = (enriched_df["sentiment_confidence"] > 0.7).sum() if "sentiment_confidence" in enriched_df else 0
    forward_looking_count = enriched_df["is_forward_looking"].sum() if "is_forward_looking" in enriched_df else 0
    high_uncertainty_count = (enriched_df["uncertainty_score"] > 0.3).sum() if "uncertainty_score" in enriched_df else 0

    logger.info(
        "enrich_news_complete",
        processed=len(enriched_records),
        rows_affected=rows_affected,
        finbert_count=int(finbert_count),
        rule_count=int(rule_count),
        avg_sentiment=round(float(avg_sentiment), 4) if pd.notna(avg_sentiment) else 0,
        avg_confidence=round(float(avg_confidence), 4) if pd.notna(avg_confidence) else 0,
        positive_articles=int(pos_count),
        negative_articles=int(neg_count),
        forward_looking=int(forward_looking_count),
        high_uncertainty=int(high_uncertainty_count),
    )

    return {
        "processed": len(enriched_records),
        "rows_affected": rows_affected,
        "finbert_count": int(finbert_count),
        "rule_count": int(rule_count),
        "avg_sentiment": round(float(avg_sentiment), 4) if pd.notna(avg_sentiment) else 0,
        "avg_confidence": round(float(avg_confidence), 4) if pd.notna(avg_confidence) else 0,
        "high_confidence_count": int(high_confidence_count),
        "positive_articles": int(pos_count),
        "negative_articles": int(neg_count),
        "forward_looking_count": int(forward_looking_count),
        "high_uncertainty_count": int(high_uncertainty_count),
        "event_distribution": event_distribution,
        "direction_distribution": direction_distribution,
    }


# =============================================================================
# CLI
# =============================================================================


def main() -> None:
    """CLI entry point for news enrichment."""
    parser = argparse.ArgumentParser(
        description="Enrich raw news articles with sentiment and classification using FinBERT"
    )
    parser.add_argument(
        "--lookback_days",
        type=int,
        default=settings.default_news_lookback_days,
        help=f"Process news from the last N days (default: {settings.default_news_lookback_days})",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-enrich all articles (not just unenriched ones)",
    )

    args = parser.parse_args()

    print(f"Enriching news articles using FinBERT")
    print(f"  Lookback: {args.lookback_days} days")
    print(f"  Force re-enrich: {args.force}")
    print()

    result = enrich_news(lookback_days=args.lookback_days, force=args.force)

    print(f"\n{'='*60}")
    print(f"Enrichment Complete")
    print(f"{'='*60}")
    print(f"  Total processed: {result['processed']} articles")
    print(f"  FinBERT sentiment: {result.get('finbert_count', 0)}")
    print(f"  Rule-based fallback: {result.get('rule_count', 0)}")
    
    if result['processed'] > 0:
        print(f"\n📊 Sentiment Summary:")
        print(f"  Average sentiment:    {result.get('avg_sentiment', 0):+.3f}")
        print(f"  Average confidence:   {result.get('avg_confidence', 0):.1%}")
        print(f"  High confidence (>70%): {result.get('high_confidence_count', 0)}")
        print(f"  Positive articles:    {result.get('positive_articles', 0)}")
        print(f"  Negative articles:    {result.get('negative_articles', 0)}")
        
        print(f"\n🔮 Advanced NLP Features:")
        print(f"  Forward-looking news: {result.get('forward_looking_count', 0)} (guidance, forecasts)")
        print(f"  High uncertainty:     {result.get('high_uncertainty_count', 0)} (hedging language)")

    if result.get("event_distribution"):
        print(f"\n📰 Event Type Distribution:")
        for event_type, count in sorted(
            result["event_distribution"].items(), key=lambda x: -x[1]
        ):
            print(f"  {event_type}: {count}")

    if result.get("direction_distribution"):
        print(f"\n📈 Direction Distribution:")
        for direction, count in sorted(
            result["direction_distribution"].items(), key=lambda x: -x[1]
        ):
            print(f"  {direction}: {count}")


if __name__ == "__main__":
    main()
