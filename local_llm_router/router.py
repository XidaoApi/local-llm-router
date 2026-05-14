"""Core router — scores prompts and dispatches to local or cloud models."""

import json
import time
import logging
from pathlib import Path
from typing import Optional

import httpx

from .config import Config, ModelConfig
from .scorer import get_scorer, ComplexityScore
from .result import RoutingResult

logger = logging.getLogger("local-llm-router")


class Router:
    """Routes prompts between local and cloud LLMs based on complexity."""

    def __init__(self, config: Config):
        self.config = config
        self.scorer = get_scorer(config.routing.scorer, {
            "complexity_rules": config.routing.complexity_rules,
        })
        self.all_models = config.get_all_models()
        self._stats = []
        self._setup_logging()

    @classmethod
    def from_config(cls, path: str) -> "Router":
        """Create a router from a config file."""
        config = Config.from_file(path)
        return cls(config)

    @classmethod
    def default(cls) -> "Router":
        """Create a router with default settings (Ollama, no cloud)."""
        return cls(Config.default())

    def _setup_logging(self):
        log_path = Path(self.config.logging.output)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(log_path)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)

    def _classify(self, prompt: str) -> ComplexityScore:
        """Score prompt complexity."""
        return self.scorer.score(prompt)

    def _pick_model(self, complexity: float, force_model: str = None) -> ModelConfig:
        """Choose a model based on complexity score."""
        if force_model:
            if force_model in self.all_models:
                return self.all_models[force_model]
            raise ValueError(f"Unknown model: {force_model}")

        threshold = self.config.routing.complexity_threshold

        if complexity <= threshold and self.config.local_models:
            # Use the best local model (first in list)
            return self.config.local_models[0]
        elif self.config.cloud_models:
            # Use the best cloud model
            return self.config.cloud_models[0]
        elif self.config.local_models:
            # No cloud models — use local for everything
            return self.config.local_models[0]
        else:
            raise RuntimeError("No models configured")

    def _get_fallback_chain(self, failed_model: str) -> list[ModelConfig]:
        """Get ordered fallback models, excluding the failed one."""
        chain = []
        for name in self.config.routing.fallback_chain:
            if name != failed_model and name in self.all_models:
                chain.append(self.all_models[name])
        return chain

    def _call_model(self, model: ModelConfig, prompt: str, **kwargs) -> dict:
        """Call a model's OpenAI-compatible API."""
        messages = kwargs.get("messages", [{"role": "user", "content": prompt}])
        max_tokens = kwargs.get("max_tokens", model.max_tokens)

        # Ollama native API
        if model.provider == "ollama":
            try:
                resp = httpx.post(
                    f"{model.endpoint}/api/chat",
                    json={
                        "model": model.name,
                        "messages": messages,
                        "stream": False,
                        "options": {"num_predict": max_tokens},
                    },
                    timeout=model.timeout_ms / 1000,
                )
                data = resp.json()
                return {
                    "content": data["message"]["content"],
                    "usage": data.get("eval_count", 0),
                }
            except Exception:
                # Fall through to OpenAI-compatible endpoint
                pass

        # OpenAI-compatible endpoint
        resp = httpx.post(
            f"{model.endpoint}/v1/chat/completions",
            json={
                "model": model.name,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": kwargs.get("temperature", 0.7),
            },
            headers={
                "Authorization": f"Bearer {model.api_key}" if model.api_key else "",
                "Content-Type": "application/json",
            },
            timeout=model.timeout_ms / 1000,
        )
        resp.raise_for_status()
        data = resp.json()
        return {
            "content": data["choices"][0]["message"]["content"],
            "usage": data.get("usage", {}).get("total_tokens", 0),
        }

    def route(self, prompt: str, force_model: str = None, **kwargs) -> RoutingResult:
        """Route a prompt to the best model and return the result."""
        start = time.time()

        # Score complexity
        complexity = self._classify(prompt)

        # Pick model
        model = self._pick_model(complexity.value, force_model)
        is_local = model in self.config.local_models

        # Call model with retries
        error = None
        response = None
        retries = 0
        fallback_used = False

        for attempt in range(self.config.routing.retry_attempts + 1):
            try:
                result = self._call_model(model, prompt, **kwargs)
                response = result["content"]
                break
            except Exception as e:
                error = str(e)
                retries = attempt + 1

                # Try fallback
                fallbacks = self._get_fallback_chain(model.name)
                if fallbacks:
                    model = fallbacks[0]
                    is_local = model in self.config.local_models
                    fallback_used = True
                    error = None  # Reset error for retry
                elif attempt == self.config.routing.retry_attempts:
                    break

        latency_ms = (time.time() - start) * 1000
        cost_estimate = (len(response or "") / 1000) * model.cost_per_1k if response else 0

        result = RoutingResult(
            prompt=prompt if self.config.logging.log_prompts else "[redacted]",
            model=model.name,
            is_local=is_local,
            complexity=complexity.value,
            complexity_reasoning=complexity.reasoning,
            strategy=complexity.strategy,
            latency_ms=latency_ms,
            cost_estimate=cost_estimate,
            response=response,
            error=error,
            retries=retries,
            fallback_used=fallback_used,
        )

        # Log
        self._stats.append(result)
        self._log_result(result)

        return result

    def _log_result(self, result: RoutingResult):
        """Log routing result to file."""
        try:
            logger.info(json.dumps(result.to_dict()))
        except Exception:
            pass

    def stats(self, period: str = "all") -> "RouterStats":
        """Get routing statistics."""
        return RouterStats(self._stats)

    def serve(self, host: str = "0.0.0.0", port: int = 8080):
        """Run as an OpenAI-compatible proxy server."""
        try:
            from .server import create_app
            app = create_app(self)
            import uvicorn
            uvicorn.run(app, host=host, port=port)
        except ImportError:
            raise RuntimeError("Install uvicorn for server mode: pip install uvicorn")


class RouterStats:
    """Aggregated routing statistics."""

    def __init__(self, results: list[RoutingResult]):
        self.results = results
        self.total_queries = len(results)
        self.local_queries = sum(1 for r in results if r.is_local)
        self.cloud_queries = self.total_queries - self.local_queries
        self.total_cost = sum(r.cost_estimate for r in results)
        self.avg_latency = (
            sum(r.latency_ms for r in results) / self.total_queries
            if self.total_queries else 0
        )

    @property
    def local_rate(self) -> float:
        return self.local_queries / self.total_queries if self.total_queries else 0

    @property
    def cloud_rate(self) -> float:
        return self.cloud_queries / self.total_queries if self.total_queries else 0

    def by_model(self) -> dict:
        """Group stats by model name."""
        models = {}
        for r in self.results:
            if r.model not in models:
                models[r.model] = {"count": 0, "cost": 0, "latency": 0, "is_local": r.is_local}
            models[r.model]["count"] += 1
            models[r.model]["cost"] += r.cost_estimate
            models[r.model]["latency"] += r.latency_ms

        for m in models.values():
            if m["count"] > 0:
                m["avg_latency"] = m["latency"] / m["count"]
                m["avg_cost"] = m["cost"] / m["count"]
            del m["latency"]

        return models

    def summary(self) -> str:
        """Print a CLI summary table."""
        lines = []
        lines.append(f"Total: {self.total_queries} queries | ${self.total_cost:.3f} spent | {self.local_rate:.1%} local routing rate")

        if self.total_queries > 0:
            cloud_only_cost = sum(
                r.cost_estimate / (1 if r.is_local else 1)
                for r in self.results
                if not r.is_local
            )
            # Estimate what it would cost if everything went to cloud
            cloud_model_cost = next(
                (m.cost_per_1k for m in []), 0.003
            )

        lines.append(f"Avg latency: {self.avg_latency:.0f}ms")
        return "\n".join(lines)
