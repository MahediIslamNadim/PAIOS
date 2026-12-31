"""Offline-first Model Router with per-model circuit breaker for PAIOS CRA."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Callable, Iterable

VALID_POLICIES = frozenset({"offline_first", "local_only", "cost_optimized", "capability_first"})


@dataclass(frozen=True)
class ModelProfile:
    """Declarative metadata for a local or cloud AI model."""

    model_id: str
    provider: str
    is_local: bool
    capabilities: tuple[str, ...]
    max_context_tokens: int
    cost_per_1k_tokens: float = 0.0
    priority: int = 10

    def __post_init__(self) -> None:
        if not self.model_id or not self.model_id.strip():
            raise ValueError("model_id must not be blank")
        if not self.provider or not self.provider.strip():
            raise ValueError("provider must not be blank")
        if not self.capabilities:
            raise ValueError("capabilities must not be empty")
        if self.max_context_tokens < 1:
            raise ValueError("max_context_tokens must be >= 1")
        if self.cost_per_1k_tokens < 0.0:
            raise ValueError("cost_per_1k_tokens must be >= 0")


@dataclass(frozen=True)
class RoutingDecision:
    """Explainable routing decision produced by ModelRouter."""

    selected: ModelProfile
    fallbacks: tuple[ModelProfile, ...]
    policy: str
    reason: str
    used_cloud_fallback: bool


@dataclass
class _CircuitState:
    consecutive_failures: int = 0
    open_until: float = 0.0


class ModelRouter:
    """Selects models by privacy policy, capability, context size, and circuit health."""

    def __init__(
        self,
        models: Iterable[ModelProfile],
        *,
        failure_threshold: int = 3,
        cooldown_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1")
        if cooldown_seconds < 0:
            raise ValueError("cooldown_seconds must be >= 0")

        self._models: dict[str, ModelProfile] = {}
        for model in models:
            if model.model_id in self._models:
                raise ValueError(f"Duplicate model_id: {model.model_id}")
            self._models[model.model_id] = model

        self._failure_threshold = failure_threshold
        self._cooldown_seconds = cooldown_seconds
        self._clock = clock
        self._circuits: dict[str, _CircuitState] = {mid: _CircuitState() for mid in self._models}

    def is_healthy(self, model_id: str) -> bool:
        """Return True if the model's circuit breaker is closed or cooldown has elapsed."""
        state = self._circuits.get(model_id)
        if state is None:
            raise KeyError(f"Unknown model_id: {model_id}")
        if state.open_until <= 0.0:
            return True
        if self._clock() >= state.open_until:
            state.consecutive_failures = 0
            state.open_until = 0.0
            return True
        return False

    def record_success(self, model_id: str) -> None:
        """Reset failure counter and close circuit for a model."""
        state = self._circuits.get(model_id)
        if state is None:
            raise KeyError(f"Unknown model_id: {model_id}")
        state.consecutive_failures = 0
        state.open_until = 0.0

    def record_failure(self, model_id: str) -> bool:
        """Increment failure count; return True if this failure tripped the circuit."""
        state = self._circuits.get(model_id)
        if state is None:
            raise KeyError(f"Unknown model_id: {model_id}")
        state.consecutive_failures += 1
        if state.consecutive_failures >= self._failure_threshold:
            state.open_until = self._clock() + self._cooldown_seconds
            return True
        return False

    def route(
        self,
        *,
        required_capability: str,
        estimated_tokens: int = 512,
        policy: str = "offline_first",
        allow_cloud_fallback: bool = True,
    ) -> RoutingDecision:
        """Choose the best healthy model and ordered fallbacks for a request."""
        if policy not in VALID_POLICIES:
            raise ValueError(f"policy must be one of {sorted(VALID_POLICIES)}")
        if not required_capability or not required_capability.strip():
            raise ValueError("required_capability must not be blank")
        if estimated_tokens < 1:
            raise ValueError("estimated_tokens must be >= 1")

        cap = required_capability.strip()
        effective_allow_cloud = allow_cloud_fallback and policy != "local_only"

        candidates: list[ModelProfile] = []
        for model in self._models.values():
            if cap not in model.capabilities:
                continue
            if model.max_context_tokens < estimated_tokens:
                continue
            if not model.is_local and not effective_allow_cloud:
                continue
            if not self.is_healthy(model.model_id):
                continue
            candidates.append(model)

        if not candidates:
            raise RuntimeError(
                f"No healthy model available for capability={cap!r}, "
                f"tokens={estimated_tokens}, policy={policy!r}"
            )

        if policy in ("offline_first", "local_only"):
            candidates.sort(
                key=lambda m: (0 if m.is_local else 1, m.priority, m.cost_per_1k_tokens, m.model_id)
            )
        elif policy == "cost_optimized":
            candidates.sort(
                key=lambda m: (m.cost_per_1k_tokens, 0 if m.is_local else 1, m.priority, m.model_id)
            )
        else:  # capability_first
            candidates.sort(
                key=lambda m: (-len(m.capabilities), -m.max_context_tokens, m.priority, m.model_id)
            )

        selected = candidates[0]
        fallbacks = tuple(candidates[1:])
        used_cloud_fallback = not selected.is_local

        if selected.is_local:
            reason = f"Selected local model '{selected.model_id}' under {policy} policy."
        else:
            reason = (
                f"Selected cloud model '{selected.model_id}' ({selected.provider}) "
                f"under {policy} policy."
            )

        return RoutingDecision(
            selected=selected,
            fallbacks=fallbacks,
            policy=policy,
            reason=reason,
            used_cloud_fallback=used_cloud_fallback,
        )
