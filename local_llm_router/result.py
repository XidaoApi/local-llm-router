"""Routing result dataclass."""

import time
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class RoutingResult:
    """Result of a routing decision."""
    prompt: str
    model: str
    is_local: bool
    complexity: float
    complexity_reasoning: str
    strategy: str
    latency_ms: float = 0.0
    cost_estimate: float = 0.0
    response: Optional[str] = None
    error: Optional[str] = None
    retries: int = 0
    fallback_used: bool = False
    timestamp: float = field(default_factory=time.time)

    @property
    def local(self) -> bool:
        """Alias for is_local."""
        return self.is_local

    def to_dict(self) -> dict:
        return {
            "model": self.model,
            "is_local": self.is_local,
            "complexity": self.complexity,
            "complexity_reasoning": self.complexity_reasoning,
            "strategy": self.strategy,
            "latency_ms": round(self.latency_ms, 1),
            "cost_estimate": round(self.cost_estimate, 6),
            "retries": self.retries,
            "fallback_used": self.fallback_used,
            "timestamp": self.timestamp,
            "error": self.error,
        }
