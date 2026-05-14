"""Router configuration management."""

import os
import yaml
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class ModelConfig:
    name: str
    provider: str
    endpoint: str
    api_key: Optional[str] = None
    max_tokens: int = 4096
    cost_per_1k: float = 0.0
    timeout_ms: int = 30000


@dataclass
class RoutingConfig:
    complexity_threshold: float = 0.6
    scorer: str = "keyword-and-length"
    fallback_chain: list[str] = field(default_factory=list)
    timeout_ms: int = 30000
    retry_attempts: int = 2
    complexity_rules: dict = field(default_factory=dict)


@dataclass
class LoggingConfig:
    format: str = "json"
    output: str = "./logs/routing.jsonl"
    log_prompts: bool = False


@dataclass
class Config:
    local_models: list[ModelConfig] = field(default_factory=list)
    cloud_models: list[ModelConfig] = field(default_factory=list)
    routing: RoutingConfig = field(default_factory=RoutingConfig)
    logging: LoggingConfig = field(default_factory=LoggingConfig)

    @classmethod
    def from_file(cls, path: str) -> "Config":
        """Load config from a YAML file."""
        with open(path) as f:
            data = yaml.safe_load(f)

        config = cls()

        # Parse models
        for m in data.get("models", {}).get("local", []):
            config.local_models.append(ModelConfig(
                name=m["name"],
                provider=m.get("provider", "ollama"),
                endpoint=m.get("endpoint", "http://localhost:11434"),
                api_key=_resolve_env(m.get("api_key")),
                max_tokens=m.get("max_tokens", 4096),
                cost_per_1k=m.get("cost_per_1k", 0.0),
                timeout_ms=m.get("timeout_ms", 30000),
            ))

        for m in data.get("models", {}).get("cloud", []):
            config.cloud_models.append(ModelConfig(
                name=m["name"],
                provider=m.get("provider", "openai-compatible"),
                endpoint=m["endpoint"],
                api_key=_resolve_env(m.get("api_key")),
                max_tokens=m.get("max_tokens", 4096),
                cost_per_1k=m.get("cost_per_1k", 0.002),
                timeout_ms=m.get("timeout_ms", 30000),
            ))

        # Parse routing
        r = data.get("routing", {})
        config.routing = RoutingConfig(
            complexity_threshold=r.get("complexity_threshold", 0.6),
            scorer=r.get("scorer", "keyword-and-length"),
            fallback_chain=r.get("fallback_chain", []),
            timeout_ms=r.get("timeout_ms", 30000),
            retry_attempts=r.get("retry_attempts", 2),
            complexity_rules=r.get("complexity_rules", {}),
        )

        # Parse logging
        l = data.get("logging", {})
        config.logging = LoggingConfig(
            format=l.get("format", "json"),
            output=l.get("output", "./logs/routing.jsonl"),
            log_prompts=l.get("log_prompts", False),
        )

        return config

    @classmethod
    def default(cls) -> "Config":
        """Create a default config for local-only Ollama usage."""
        return cls(
            local_models=[
                ModelConfig(
                    name="llama3.2",
                    provider="ollama",
                    endpoint="http://localhost:11434",
                )
            ],
            cloud_models=[],
            routing=RoutingConfig(complexity_threshold=0.6),
        )

    def get_all_models(self) -> dict[str, ModelConfig]:
        """Return all models as a name→config dict."""
        models = {}
        for m in self.local_models:
            models[m.name] = m
        for m in self.cloud_models:
            models[m.name] = m
        return models

    def to_yaml(self, path: str) -> None:
        """Write config to a YAML file."""
        data = {
            "models": {
                "local": [
                    {
                        "name": m.name,
                        "provider": m.provider,
                        "endpoint": m.endpoint,
                        "max_tokens": m.max_tokens,
                        "cost_per_1k": m.cost_per_1k,
                    }
                    for m in self.local_models
                ],
                "cloud": [
                    {
                        "name": m.name,
                        "provider": m.provider,
                        "endpoint": m.endpoint,
                        "api_key": m.api_key or "${API_KEY}",
                        "max_tokens": m.max_tokens,
                        "cost_per_1k": m.cost_per_1k,
                    }
                    for m in self.cloud_models
                ],
            },
            "routing": {
                "complexity_threshold": self.routing.complexity_threshold,
                "scorer": self.routing.scorer,
                "fallback_chain": self.routing.fallback_chain,
                "timeout_ms": self.routing.timeout_ms,
                "retry_attempts": self.routing.retry_attempts,
            },
            "logging": {
                "format": self.logging.format,
                "output": self.logging.output,
                "log_prompts": self.logging.log_prompts,
            },
        }
        with open(path, "w") as f:
            yaml.dump(data, f, default_flow_style=False, sort_keys=False)


def _resolve_env(value: Optional[str]) -> Optional[str]:
    """Resolve ${ENV_VAR} references in strings."""
    if value and isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        env_name = value[2:-1]
        return os.environ.get(env_name)
    return value
