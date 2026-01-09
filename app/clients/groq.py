"""
Groq API client for LLM-based news analysis.

Provides high-speed sentiment analysis and classification using 
Groq-hosted models (e.g., Llama 3, Qwen).
"""

import json
import time
from typing import Any

import structlog
from groq import Groq
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from app.config import settings

logger = structlog.get_logger()


class GroqClient:
    """
    Client for interacting with the Groq API for news analysis.
    
    Example:
        >>> client = GroqClient()
        >>> result = client.analyze_news("Apple releases new iPhone", "The new iPhone is great.")
        >>> print(result["sentiment_score"])
        0.8
    """

    def __init__(self, api_key: str | None = None, model: str | None = None):
        """
        Initialize GroqClient.

        Args:
            api_key: Groq API key. Defaults to settings.groq_api_key
            model: Model name. Defaults to settings.groq_model
        """
        self.api_key = api_key or settings.groq_api_key
        if not self.api_key:
            raise ValueError("Groq API key not configured. Set GROQ_API_KEY in .env")

        self.model = model or settings.groq_model
        self.client = Groq(api_key=self.api_key)
        logger.info("groq_client_initialized", model=self.model)

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=2, max=10),
        retry=retry_if_exception_type(Exception),
    )
    def analyze_news(
        self, headline: str, summary: str | None = None, ticker: str | None = None
    ) -> dict[str, Any]:
        """
        Analyze news article for sentiment, event type, and certainty.

        Args:
            headline: News headline
            summary: Optional article summary
            ticker: Stock ticker symbol (e.g., "AAPL") - sentiment is analyzed for THIS stock

        Returns:
            Dict containing:
            - sentiment_score: float (-1.0 to 1.0)
            - event_type: str (earnings, m&a, guidance, fda, financing, contract, litigation, macro, other)
            - direction: str (pos, neg, neutral)
            - certainty: str (confirmed, rumor, speculation)
            - reasoning: str (short explanation)
        """
        ticker_context = f"Ticker: {ticker}\n        " if ticker else ""
        
        prompt = f"""Analyze the following stock market news article and return a JSON object.
        
        {ticker_context}Headline: {headline}
        Summary: {summary or "No summary available."}
        
        IMPORTANT: Analyze the sentiment SPECIFICALLY for {ticker if ticker else "the primary stock mentioned"}.
        - If the article says "sell" or "underperforms", that is NEGATIVE sentiment.
        - If the article compares this stock unfavorably to alternatives, that is NEGATIVE.
        - Focus on what the news means for THIS stock's price, not the author's portfolio or alternatives.
        
        Fields to return:
        1. "sentiment_score": Float from -1.0 (very negative/sell) to +1.0 (very positive/buy). A "sell" rating = negative score.
        2. "event_type": One of: "earnings", "m&a", "guidance", "fda", "financing", "contract", "litigation", "macro", "other".
        3. "direction": One of: "pos", "neg", "neutral".
        4. "certainty": One of: "confirmed", "rumor", "speculation".
        5. "reasoning": A 1-sentence explanation.
        
        Return ONLY valid JSON."""

        try:
            start_time = time.time()
            completion = self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": "You are a financial analyst specializing in US equities sentiment analysis. You always respond in valid JSON format."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.1,  # Low temperature for consistency
                response_format={"type": "json_object"}
            )
            
            response_text = completion.choices[0].message.content
            duration = time.time() - start_time
            
            result = json.loads(response_text)
            
            logger.debug(
                "groq_analysis_success",
                headline=headline[:50] + "...",
                duration=round(duration, 2),
                sentiment=result.get("sentiment_score")
            )
            
            return result

        except Exception as e:
            logger.error(
                "groq_analysis_failed",
                headline=headline[:50] + "...",
                error=str(e)
            )
            raise


if __name__ == "__main__":
    # Quick test
    try:
        client = GroqClient()
        test_headline = "NVIDIA reports record Q3 earnings, beats expectations on AI demand"
        test_summary = "Revenue grew 200% year-over-year as H100 GPU sales soared."
        
        print(f"Analyzing: {test_headline}")
        analysis = client.analyze_news(test_headline, test_summary)
        print(json.dumps(analysis, indent=2))
    except Exception as e:
        print(f"Test failed: {e}")
