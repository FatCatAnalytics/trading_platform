"""
News quality scoring module.

Calculates quality scores for news articles based on:
- Relevance to ticker (keyword matching, ticker mentions)
- Source credibility (known financial news sources)
- Content quality (length, completeness, summary presence)
"""

import re
from typing import Any

import structlog

logger = structlog.get_logger()

# High-credibility financial news sources
HIGH_CREDIBILITY_SOURCES = {
    "bloomberg",
    "reuters",
    "wall street journal",
    "financial times",
    "marketwatch",
    "yahoo finance",
    "cnbc",
    "seeking alpha",
    "barrons",
    "forbes",
    "business insider",
    "the motley fool",
    "zacks",
    "morningstar",
    "benzinga",
}

# Medium-credibility sources (still reliable but less authoritative)
MEDIUM_CREDIBILITY_SOURCES = {
    "yahoo",
    "google finance",
    "nasdaq",
    "investorplace",
    "fool",
    "street",
    "marketbeat",
    "tipranks",
}

# Ticker-related keywords that indicate high relevance
TICKER_RELEVANCE_KEYWORDS = {
    "earnings",
    "revenue",
    "profit",
    "guidance",
    "forecast",
    "fda approval",
    "clinical trial",
    "merger",
    "acquisition",
    "partnership",
    "contract",
    "lawsuit",
    "litigation",
    "ipo",
    "offering",
    "dividend",
    "buyback",
    "ceo",
    "cfo",
    "executive",
    "board",
    "analyst",
    "upgrade",
    "downgrade",
    "price target",
}


def calculate_source_credibility(source: str | None) -> float:
    """
    Calculate source credibility score based on known financial news sources.

    Args:
        source: News source name (e.g., "Bloomberg", "Reuters")

    Returns:
        Credibility score between 0.0 (low) and 1.0 (high)
    """
    if not source:
        return 0.3  # Unknown source = low credibility

    source_lower = source.lower().strip()

    # Check for high-credibility sources
    for high_cred_source in HIGH_CREDIBILITY_SOURCES:
        if high_cred_source in source_lower:
            return 1.0

    # Check for medium-credibility sources
    for med_cred_source in MEDIUM_CREDIBILITY_SOURCES:
        if med_cred_source in source_lower:
            return 0.7

    # Check for common low-quality indicators
    low_quality_indicators = ["blog", "forum", "reddit", "twitter", "social media"]
    for indicator in low_quality_indicators:
        if indicator in source_lower:
            return 0.2

    # Default: medium-low credibility for unknown sources
    return 0.5


def calculate_content_quality(
    headline: str | None,
    summary: str | None,
    url: str | None,
) -> float:
    """
    Calculate content quality score based on article completeness.

    Args:
        headline: Article headline
        summary: Article summary (optional)
        url: Article URL

    Returns:
        Quality score between 0.0 (low) and 1.0 (high)
    """
    score = 0.0

    # Headline quality (0-0.4 points)
    if headline:
        headline_len = len(headline.strip())
        if headline_len >= 50:  # Good headline length
            score += 0.4
        elif headline_len >= 20:  # Minimum acceptable
            score += 0.2
        else:
            score += 0.1  # Too short

        # Check for clickbait indicators (reduce score)
        clickbait_patterns = [
            r"you won't believe",
            r"shocking",
            r"amazing",
            r"incredible",
            r"this one trick",
            r"number \d+ will",
        ]
        headline_lower = headline.lower()
        for pattern in clickbait_patterns:
            if re.search(pattern, headline_lower):
                score -= 0.1
                break
    else:
        return 0.0  # No headline = very low quality

    # Summary quality (0-0.4 points)
    if summary:
        summary_len = len(summary.strip())
        if summary_len >= 200:  # Good summary
            score += 0.4
        elif summary_len >= 100:  # Acceptable
            score += 0.2
        elif summary_len >= 50:  # Minimal
            score += 0.1
    else:
        # No summary reduces quality
        score *= 0.7

    # URL quality (0-0.2 points)
    if url:
        # Prefer HTTPS
        if url.startswith("https://"):
            score += 0.1
        elif url.startswith("http://"):
            score += 0.05

        # Prefer known domains
        known_domains = [
            "bloomberg.com",
            "reuters.com",
            "wsj.com",
            "ft.com",
            "marketwatch.com",
            "yahoo.com",
            "cnbc.com",
        ]
        url_lower = url.lower()
        for domain in known_domains:
            if domain in url_lower:
                score += 0.1
                break

    # Ensure score is between 0 and 1
    return max(0.0, min(1.0, round(score, 4)))


def calculate_ticker_relevance(
    ticker: str,
    headline: str | None,
    summary: str | None,
) -> float:
    """
    Calculate how relevant the news article is to the specific ticker.

    Args:
        ticker: Ticker symbol (e.g., "AAPL")
        headline: Article headline
        summary: Article summary (optional)

    Returns:
        Relevance score between 0.0 (low) and 1.0 (high)
    """
    if not headline:
        return 0.0

    text = headline.lower()
    if summary:
        text = f"{text} {summary.lower()}"

    score = 0.0

    # Direct ticker mention (highest relevance)
    ticker_pattern = rf"\b{ticker.lower()}\b"
    if re.search(ticker_pattern, text):
        score += 0.5
    else:
        # Company name variations (if we had company names, we'd check here)
        # For now, just check for ticker
        pass

    # Ticker-related keywords
    keyword_matches = 0
    for keyword in TICKER_RELEVANCE_KEYWORDS:
        if keyword in text:
            keyword_matches += 1

    # More keywords = higher relevance
    if keyword_matches >= 3:
        score += 0.5
    elif keyword_matches >= 2:
        score += 0.3
    elif keyword_matches >= 1:
        score += 0.2

    # Check for financial terms
    financial_terms = ["stock", "share", "price", "market", "trading", "investor"]
    financial_matches = sum(1 for term in financial_terms if term in text)
    if financial_matches >= 2:
        score += 0.1

    # Ensure score is between 0 and 1
    return max(0.0, min(1.0, round(score, 4)))


def calculate_quality_score(
    ticker: str,
    headline: str | None,
    summary: str | None,
    source: str | None,
    url: str | None,
) -> dict[str, float]:
    """
    Calculate comprehensive quality score for a news article.

    Combines:
    - Source credibility (30% weight)
    - Content quality (30% weight)
    - Ticker relevance (40% weight)

    Args:
        ticker: Ticker symbol
        headline: Article headline
        summary: Article summary
        source: News source
        url: Article URL

    Returns:
        Dict with:
        - quality_score: Overall quality (0.0 to 1.0)
        - source_credibility_score: Source credibility (0.0 to 1.0)
        - content_quality_score: Content quality (0.0 to 1.0)
        - ticker_relevance_score: Ticker relevance (0.0 to 1.0)
    """
    source_cred = calculate_source_credibility(source)
    content_qual = calculate_content_quality(headline, summary, url)
    ticker_rel = calculate_ticker_relevance(ticker, headline, summary)

    # Weighted combination
    overall_quality = (
        source_cred * 0.3 + content_qual * 0.3 + ticker_rel * 0.4
    )

    return {
        "quality_score": round(overall_quality, 4),
        "source_credibility_score": round(source_cred, 4),
        "content_quality_score": round(content_qual, 4),
        "ticker_relevance_score": round(ticker_rel, 4),
    }


def calculate_time_decay_weight(
    published_at: Any,
    reference_date: Any,
    half_life_days: float = 2.0,
) -> float:
    """
    Calculate time-based decay weight for news articles.

    Uses exponential decay: weight = 0.5 ^ (days_old / half_life_days)

    Args:
        published_at: Publication datetime
        reference_date: Reference date (typically week end date)
        half_life_days: Days for weight to decay to 0.5 (default: 2 days)

    Returns:
        Weight between 0.0 (very old) and 1.0 (very recent)
    """
    from datetime import date, datetime

    # Convert to date if datetime
    if isinstance(published_at, datetime):
        pub_date = published_at.date()
    else:
        pub_date = published_at

    if isinstance(reference_date, datetime):
        ref_date = reference_date.date()
    else:
        ref_date = reference_date

    # Calculate days difference
    days_diff = (ref_date - pub_date).days

    if days_diff < 0:
        # Future date (shouldn't happen, but handle gracefully)
        return 1.0

    if days_diff == 0:
        return 1.0  # Same day = full weight

    # Exponential decay: weight = 0.5 ^ (days / half_life)
    weight = 0.5 ** (days_diff / half_life_days)

    # Ensure weight is between 0 and 1
    return max(0.0, min(1.0, round(weight, 4)))
