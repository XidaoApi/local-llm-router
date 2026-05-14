"""Tests for local-llm-router."""

import pytest
from local_llm_router.scorer import KeywordLengthScorer, ComplexityScore


class TestKeywordLengthScorer:
    def setup_method(self):
        self.scorer = KeywordLengthScorer()

    def test_simple_prompt(self):
        result = self.scorer.score("Summarize this text")
        assert result.value < 0.5
        assert result.strategy == "keyword-and-length"

    def test_complex_prompt(self):
        result = self.scorer.score(
            "Analyze the trade-offs between microservices and monoliths, "
            "considering debugging complexity, deployment strategies, and "
            "team organization. Write code examples for both approaches."
        )
        assert result.value > 0.5

    def test_code_block_boosts_complexity(self):
        simple = self.scorer.score("Hello world")
        with_code = self.scorer.score("Hello world\n```python\nprint('hi')\n```")
        assert with_code.value >= simple.value

    def test_multiple_questions_boost(self):
        result = self.scorer.score(
            "What is X? How does Y work? Why is Z important? "
            "When did it start? Who invented it? Where is it used?"
        )
        assert result.value > 0.5

    def test_score_clamped(self):
        # Very long prompt with many keywords
        prompt = "analyze " * 100
        result = self.scorer.score(prompt)
        assert 0.0 <= result.value <= 1.0

    def test_empty_prompt(self):
        result = self.scorer.score("")
        assert 0.0 <= result.value <= 1.0


class TestComplexityScore:
    def test_dataclass(self):
        score = ComplexityScore(value=0.7, reasoning="test", strategy="keyword")
        assert score.value == 0.7
        assert score.reasoning == "test"


class TestConfig:
    def test_default_config(self):
        from local_llm_router.config import Config
        config = Config.default()
        assert len(config.local_models) == 1
        assert config.local_models[0].name == "llama3.2"
        assert config.local_models[0].cost_per_1k == 0.0


class TestRoutingResult:
    def test_to_dict(self):
        from local_llm_router.result import RoutingResult
        result = RoutingResult(
            prompt="test",
            model="llama3.2",
            is_local=True,
            complexity=0.3,
            complexity_reasoning="simple",
            strategy="keyword-and-length",
            latency_ms=150.0,
            cost_estimate=0.0,
        )
        d = result.to_dict()
        assert d["model"] == "llama3.2"
        assert d["is_local"] is True
        assert d["latency_ms"] == 150.0

    def test_local_alias(self):
        from local_llm_router.result import RoutingResult
        result = RoutingResult(
            prompt="test",
            model="gpt-4.1",
            is_local=False,
            complexity=0.8,
            complexity_reasoning="complex",
            strategy="keyword",
        )
        assert result.local is False
