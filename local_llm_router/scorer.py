"""Prompt complexity scoring strategies."""

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class ComplexityScore:
    value: float  # 0.0 (simple) to 1.0 (complex)
    reasoning: str  # Human-readable explanation
    strategy: str  # Which scorer produced this


class BaseScorer(ABC):
    @abstractmethod
    def score(self, prompt: str) -> ComplexityScore:
        ...


class KeywordLengthScorer(BaseScorer):
    """Fast keyword + length based complexity scoring."""

    DEFAULT_HIGH_KEYWORDS = [
        "analyze", "compare and contrast", "write code", "debug",
        "multi-step", "chain of thought", "reasoning", "design",
        "architect", "refactor", "optimize", "explain in detail",
        "step by step", "algorithm", "implement", "prove",
        "trade-offs", "evaluate", "synthesize", "critique",
    ]

    DEFAULT_LOW_KEYWORDS = [
        "summarize", "extract", "list", "translate", "format",
        "convert", "what is", "define", "name", "count",
        "yes or no", "true or false", "fill in",
    ]

    def __init__(self, rules: dict = None):
        rules = rules or {}
        self.high_keywords = [
            kw.lower() for kw in rules.get("high_complexity_keywords", self.DEFAULT_HIGH_KEYWORDS)
        ]
        self.low_keywords = [
            kw.lower() for kw in rules.get("low_complexity_keywords", self.DEFAULT_LOW_KEYWORDS)
        ]
        self.length_thresholds = rules.get("length_thresholds", {"short": 200, "long": 2000})

    def score(self, prompt: str) -> ComplexityScore:
        prompt_lower = prompt.lower()
        score = 0.5  # baseline

        # Keyword signals
        high_hits = sum(1 for kw in self.high_keywords if kw in prompt_lower)
        low_hits = sum(1 for kw in self.low_keywords if kw in prompt_lower)
        score += high_hits * 0.12
        score -= low_hits * 0.12

        # Length signal
        word_count = len(prompt.split())
        short = self.length_thresholds.get("short", 200)
        long_ = self.length_thresholds.get("long", 2000)

        if word_count > long_:
            score += 0.15
        elif word_count < short:
            score -= 0.1

        # Code block detection
        if "```" in prompt:
            score += 0.1

        # Question mark density (many questions = multi-step)
        question_marks = prompt.count("?")
        if question_marks > 3:
            score += 0.1

        # Clamp
        score = max(0.0, min(1.0, score))

        reasons = []
        if high_hits:
            reasons.append(f"{high_hits} high-complexity keyword(s)")
        if low_hits:
            reasons.append(f"{low_hits} low-complexity keyword(s)")
        reasons.append(f"{word_count} words")

        return ComplexityScore(
            value=round(score, 3),
            reasoning=", ".join(reasons),
            strategy="keyword-and-length",
        )


class ClassifierScorer(BaseScorer):
    """ML classifier-based complexity scoring (ships a tiny model)."""

    def __init__(self, model_path: str = None):
        self.model_path = model_path
        self._model = None

    def _load_model(self):
        if self._model is None:
            try:
                from sklearn.feature_extraction.text import TfidfVectorizer
                from sklearn.linear_model import LogisticRegression
                import pickle

                if self.model_path and Path(self.model_path).exists():
                    with open(self.model_path, "rb") as f:
                        self._model = pickle.load(f)
                else:
                    # Use a pre-trained heuristic as fallback
                    self._model = "fallback"
            except ImportError:
                self._model = "fallback"

    def score(self, prompt: str) -> ComplexityScore:
        self._load_model()

        if self._model == "fallback":
            # Fall back to keyword scorer
            return KeywordLengthScorer().score(prompt)

        # Use ML model (placeholder for actual trained model)
        features = self._vectorizer.transform([prompt])
        proba = self._model.predict_proba(features)[0]
        complexity = proba[1]  # P(complex)

        return ComplexityScore(
            value=round(complexity, 3),
            reasoning=f"classifier confidence: {complexity:.1%}",
            strategy="classifier",
        )


class LLMJudgeScorer(BaseScorer):
    """Use a small local LLM to judge prompt complexity."""

    def __init__(self, judge_endpoint: str = "http://localhost:11434",
                 judge_model: str = "llama3.2", threshold: float = 6.0):
        self.judge_endpoint = judge_endpoint
        self.judge_model = judge_model
        self.threshold = threshold

    def score(self, prompt: str) -> ComplexityScore:
        import httpx

        judge_prompt = (
            f"Rate this task's complexity from 1 (trivial) to 10 (very complex). "
            f"Reply with ONLY a number.\n\nTask: {prompt[:500]}"
        )

        try:
            response = httpx.post(
                f"{self.judge_endpoint}/v1/chat/completions",
                json={
                    "model": self.judge_model,
                    "messages": [{"role": "user", "content": judge_prompt}],
                    "max_tokens": 5,
                    "temperature": 0,
                },
                timeout=5.0,
            )
            data = response.json()
            content = data["choices"][0]["message"]["content"].strip()
            # Extract number
            match = re.search(r"(\d+(?:\.\d+)?)", content)
            if match:
                raw = float(match.group(1))
                normalized = max(0.0, min(1.0, (raw - 1) / 9))
                return ComplexityScore(
                    value=round(normalized, 3),
                    reasoning=f"LLM judge rated {raw}/10",
                    strategy="llm-judge",
                )
        except Exception:
            pass

        # Fallback
        return KeywordLengthScorer().score(prompt)


def get_scorer(strategy: str, config: dict = None) -> BaseScorer:
    """Factory function to get the appropriate scorer."""
    config = config or {}
    if strategy == "keyword-and-length":
        return KeywordLengthScorer(config.get("complexity_rules", {}))
    elif strategy == "classifier":
        return ClassifierScorer(config.get("classifier_model"))
    elif strategy == "llm-judge":
        return LLMJudgeScorer(
            judge_endpoint=config.get("judge_endpoint", "http://localhost:11434"),
            judge_model=config.get("judge_model", "llama3.2"),
            threshold=config.get("threshold", 6.0),
        )
    else:
        raise ValueError(f"Unknown scorer strategy: {strategy}")
