"""
FinBERT client for financial sentiment analysis.

Uses ProsusAI/finbert - a BERT model fine-tuned specifically on financial text.
Much more accurate than general-purpose LLMs for stock/financial news sentiment.

Additional features:
- Uncertainty detection (may, might, could, expected, etc.)
- Forward-looking statement detection (guidance, forecast, outlook, etc.)
- Confidence scores for signal quality filtering
"""

import re

import structlog
import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer, pipeline

logger = structlog.get_logger()

# Model identifier - ProsusAI/finbert is the most widely used financial sentiment model
FINBERT_MODEL = "ProsusAI/finbert"

# Uncertainty keywords (SEC-style classification)
UNCERTAINTY_KEYWORDS = {
    # High uncertainty
    "may", "might", "could", "would", "should",
    "possibly", "potentially", "approximately", "uncertain",
    "expected", "anticipate", "anticipated", "estimate", "estimated",
    "believe", "believes", "likely", "unlikely", "probable",
    "predict", "predicted", "forecast", "forecasted", "projected",
    "intend", "intends", "plan", "plans", "planned",
    # Medium uncertainty
    "appears", "appear", "seems", "seem", "suggests",
    "indicates", "indicate", "consider", "considering",
}

# Forward-looking keywords (based on SEC safe harbor language)
FORWARD_LOOKING_KEYWORDS = {
    # Explicit forward-looking
    "guidance", "outlook", "forecast", "projection", "target",
    "expects", "expect", "anticipates", "anticipate",
    "estimates", "estimate", "predicts", "predict",
    "intends", "intend", "plans", "plan", "believes", "believe",
    # Time-based forward
    "next quarter", "next year", "fiscal year", "fy20", "fy21", "fy22", "fy23", "fy24", "fy25",
    "q1", "q2", "q3", "q4", "2024", "2025", "2026",
    "future", "forward", "upcoming", "coming quarters",
    "will be", "will report", "will deliver", "will achieve",
    # Strategy/outlook
    "strategy", "roadmap", "pipeline", "backlog",
    "raises guidance", "lowers guidance", "reaffirms guidance",
    "raises outlook", "lowers outlook", "maintains outlook",
}


class FinBERTClient:
    """
    Client for financial sentiment analysis using FinBERT.
    
    FinBERT outputs three classes: positive, negative, neutral.
    We convert these to a sentiment score from -1.0 to +1.0.
    
    Example:
        >>> client = FinBERTClient()
        >>> result = client.analyze_sentiment("Apple reports record earnings")
        >>> print(result["sentiment_score"])  # e.g., 0.85
    """
    
    _instance = None  # Singleton to avoid reloading model
    
    def __new__(cls):
        """Singleton pattern - only load model once."""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        """Initialize FinBERT model (only runs once due to singleton)."""
        if self._initialized:
            return
            
        logger.info("finbert_loading", model=FINBERT_MODEL)
        
        # Determine device
        if torch.cuda.is_available():
            self.device = "cuda"
        elif torch.backends.mps.is_available():
            self.device = "mps"  # Apple Silicon
        else:
            self.device = "cpu"
        
        logger.info("finbert_device", device=self.device)
        
        # Load tokenizer and model
        self.tokenizer = AutoTokenizer.from_pretrained(FINBERT_MODEL)
        self.model = AutoModelForSequenceClassification.from_pretrained(FINBERT_MODEL)
        
        # Create pipeline for easy inference
        self.classifier = pipeline(
            "sentiment-analysis",
            model=self.model,
            tokenizer=self.tokenizer,
            device=self.device if self.device != "mps" else -1,  # MPS not fully supported
            top_k=None,  # Return all class probabilities
            truncation=True,
            max_length=512,
        )
        
        self._initialized = True
        logger.info("finbert_loaded", model=FINBERT_MODEL, device=self.device)
    
    def compute_uncertainty_score(self, text: str) -> float:
        """
        Compute uncertainty score based on hedging language.
        
        SEC-style analysis looking for words like "may", "might", "could",
        "expected", "anticipated", etc.
        
        Args:
            text: Text to analyze
            
        Returns:
            Score from 0.0 (certain) to 1.0 (very uncertain)
        """
        if not text:
            return 0.0
            
        text_lower = text.lower()
        words = set(re.findall(r"\b[a-z]+\b", text_lower))
        
        # Count uncertainty keywords
        uncertainty_matches = words & UNCERTAINTY_KEYWORDS
        
        # Also check multi-word phrases
        phrase_matches = sum(1 for phrase in UNCERTAINTY_KEYWORDS if " " in phrase and phrase in text_lower)
        
        total_matches = len(uncertainty_matches) + phrase_matches
        
        # Normalize: 0 matches = 0.0, 5+ matches = 1.0
        score = min(1.0, total_matches / 5.0)
        
        return round(score, 4)
    
    def is_forward_looking(self, text: str) -> bool:
        """
        Detect if text contains forward-looking statements.
        
        Forward-looking statements (guidance, forecasts, projections) are
        typically more predictive for stock movement than historical news.
        
        Args:
            text: Text to analyze
            
        Returns:
            True if forward-looking statement detected
        """
        if not text:
            return False
            
        text_lower = text.lower()
        
        # Check single words
        words = set(re.findall(r"\b[a-z0-9]+\b", text_lower))
        if words & {kw for kw in FORWARD_LOOKING_KEYWORDS if " " not in kw}:
            return True
        
        # Check multi-word phrases
        for phrase in FORWARD_LOOKING_KEYWORDS:
            if " " in phrase and phrase in text_lower:
                return True
                
        return False
    
    def analyze_sentiment(
        self, 
        text: str, 
        ticker: str | None = None
    ) -> dict:
        """
        Analyze sentiment of financial text with additional NLP features.
        
        Args:
            text: Text to analyze (headline + summary)
            ticker: Optional ticker symbol (for logging)
        
        Returns:
            Dict containing:
            - sentiment_score: float (-1.0 to 1.0)
            - sentiment_label: str (positive, negative, neutral)
            - confidence: float (0.0 to 1.0)
            - uncertainty_score: float (0.0 to 1.0)
            - is_forward_looking: bool
            - probabilities: dict of class probabilities
        """
        if not text or not text.strip():
            return {
                "sentiment_score": 0.0,
                "sentiment_label": "neutral",
                "confidence": 0.0,
                "uncertainty_score": 0.0,
                "is_forward_looking": False,
                "probabilities": {"positive": 0.33, "negative": 0.33, "neutral": 0.34},
            }
        
        # Truncate very long text
        text = text[:2000]
        
        # Run FinBERT inference
        results = self.classifier(text)
        
        # results is a list of dicts: [{"label": "positive", "score": 0.8}, ...]
        # Convert to dict for easier access
        probs = {r["label"]: r["score"] for r in results[0]}
        
        # Calculate sentiment score: positive - negative (weighted)
        # This gives us a score from -1.0 to +1.0
        pos_prob = probs.get("positive", 0.0)
        neg_prob = probs.get("negative", 0.0)
        
        # Weighted sentiment score
        sentiment_score = pos_prob - neg_prob
        
        # Determine label based on highest probability
        max_label = max(probs, key=probs.get)
        confidence = probs[max_label]
        
        # Compute additional NLP features
        uncertainty_score = self.compute_uncertainty_score(text)
        forward_looking = self.is_forward_looking(text)
        
        logger.debug(
            "finbert_analyzed",
            ticker=ticker,
            text_preview=text[:50] + "...",
            score=round(sentiment_score, 4),
            label=max_label,
            confidence=round(confidence, 4),
            uncertainty=uncertainty_score,
            forward_looking=forward_looking,
        )
        
        return {
            "sentiment_score": round(sentiment_score, 4),
            "sentiment_label": max_label,
            "confidence": round(confidence, 4),
            "uncertainty_score": uncertainty_score,
            "is_forward_looking": forward_looking,
            "probabilities": {k: round(v, 4) for k, v in probs.items()},
        }
    
    def analyze_batch(
        self, 
        texts: list[str], 
        tickers: list[str] | None = None
    ) -> list[dict]:
        """
        Analyze sentiment of multiple texts efficiently.
        
        Args:
            texts: List of texts to analyze
            tickers: Optional list of ticker symbols (for logging)
        
        Returns:
            List of sentiment result dicts with all features
        """
        if not texts:
            return []
        
        # Filter empty texts
        valid_texts = []
        valid_indices = []
        for i, text in enumerate(texts):
            if text and text.strip():
                valid_texts.append(text[:2000])  # Truncate
                valid_indices.append(i)
        
        if not valid_texts:
            return [self._empty_result() for _ in texts]
        
        # Batch inference
        logger.info("finbert_batch_analyzing", count=len(valid_texts))
        batch_results = self.classifier(valid_texts, batch_size=16)
        
        # Process results
        results = [self._empty_result() for _ in texts]
        
        for idx, (text, raw_result) in zip(valid_indices, zip(valid_texts, batch_results)):
            probs = {r["label"]: r["score"] for r in raw_result}
            pos_prob = probs.get("positive", 0.0)
            neg_prob = probs.get("negative", 0.0)
            
            sentiment_score = pos_prob - neg_prob
            max_label = max(probs, key=probs.get)
            confidence = probs[max_label]
            
            # Compute additional features
            uncertainty_score = self.compute_uncertainty_score(text)
            forward_looking = self.is_forward_looking(text)
            
            results[idx] = {
                "sentiment_score": round(sentiment_score, 4),
                "sentiment_label": max_label,
                "confidence": round(confidence, 4),
                "uncertainty_score": uncertainty_score,
                "is_forward_looking": forward_looking,
                "probabilities": {k: round(v, 4) for k, v in probs.items()},
            }
        
        logger.info("finbert_batch_complete", count=len(valid_texts))
        return results
    
    def _empty_result(self) -> dict:
        """Return empty/neutral result for invalid text."""
        return {
            "sentiment_score": 0.0,
            "sentiment_label": "neutral",
            "confidence": 0.0,
            "uncertainty_score": 0.0,
            "is_forward_looking": False,
            "probabilities": {"positive": 0.33, "negative": 0.33, "neutral": 0.34},
        }


if __name__ == "__main__":
    # Quick test
    print("Loading FinBERT model...")
    client = FinBERTClient()
    
    test_cases = [
        # Historical/confirmed news
        "Apple reports record Q3 earnings, beats analyst expectations",
        "Company announces massive layoffs amid declining sales",
        "Stock market closes mixed on economic uncertainty",
        "SCHD is reaffirmed a sell as it lags the S&P 500 and NASDAQ",
        "FDA approves breakthrough cancer treatment from Pfizer",
        "CEO under investigation for accounting fraud",
        # Forward-looking / uncertain
        "Company expects revenue to grow 20% next quarter",
        "Analysts believe the stock may outperform in 2025",
        "Management raises full-year guidance citing strong demand",
        "The acquisition could potentially double market share",
    ]
    
    print("\n" + "=" * 80)
    print("FinBERT Sentiment Analysis Test (with Uncertainty & Forward-Looking Detection)")
    print("=" * 80)
    
    for text in test_cases:
        result = client.analyze_sentiment(text)
        score = result["sentiment_score"]
        label = result["sentiment_label"]
        conf = result["confidence"]
        uncertainty = result["uncertainty_score"]
        forward = result["is_forward_looking"]
        
        # Color code sentiment
        if score > 0.2:
            indicator = "🟢"
        elif score < -0.2:
            indicator = "🔴"
        else:
            indicator = "🟡"
        
        # Flags
        flags = []
        if forward:
            flags.append("📈 Forward-Looking")
        if uncertainty > 0.3:
            flags.append(f"❓ Uncertain ({uncertainty:.0%})")
        
        print(f"\n{indicator} Sentiment: {score:+.3f} ({label}, conf: {conf:.0%})")
        if flags:
            print(f"   Flags: {' | '.join(flags)}")
        print(f"   Text: {text[:65]}{'...' if len(text) > 65 else ''}")
