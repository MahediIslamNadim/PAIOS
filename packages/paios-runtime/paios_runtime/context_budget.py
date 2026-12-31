"""Priority-based Context Budgeter and Pre-Cloud Secret Redactor for PAIOS CRA."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Iterable

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("openai_or_openrouter_key", re.compile(r"\bsk-(?:or-v1-|proj-|live-|test-)?[A-Za-z0-9_-]{16,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
)


@dataclass(frozen=True)
class ContextSegment:
    """Single piece of prompt context with priority and pinning rules."""

    source: str
    content: str
    priority: int = 50
    pinned: bool = False

    def __post_init__(self) -> None:
        if not self.source or not self.source.strip():
            raise ValueError("source must not be blank")


@dataclass(frozen=True)
class ContextBudgetResult:
    """Packed context segments fitting within the configured token budget."""

    included: tuple[ContextSegment, ...]
    dropped: tuple[ContextSegment, ...]
    used_tokens: int
    max_tokens: int


@dataclass(frozen=True)
class RedactionFinding:
    """Audit summary for a single redacted secret category."""

    kind: str
    count: int


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimator (~4 chars per token, minimum 1 for non-empty)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4))


def pack_context(
    segments: Iterable[ContextSegment],
    *,
    max_tokens: int,
) -> ContextBudgetResult:
    """Pack pinned segments first, then highest-priority segments within `max_tokens`."""
    if max_tokens < 1:
        raise ValueError("max_tokens must be >= 1")

    indexed = list(enumerate(segments))
    pinned = [(idx, seg) for idx, seg in indexed if seg.pinned]
    optional = [(idx, seg) for idx, seg in indexed if not seg.pinned]

    # Higher priority first; preserve original order on ties
    pinned.sort(key=lambda item: (-item[1].priority, item[0]))
    optional.sort(key=lambda item: (-item[1].priority, item[0]))

    used = 0
    included_indexed: list[tuple[int, ContextSegment]] = []
    dropped_indexed: list[tuple[int, ContextSegment]] = []

    for idx, seg in pinned:
        cost = estimate_tokens(seg.content)
        if used + cost > max_tokens:
            raise ValueError(
                f"Pinned segment {seg.source!r} ({cost} tokens) exceeds remaining budget "
                f"({max_tokens - used} tokens)."
            )
        used += cost
        included_indexed.append((idx, seg))

    for idx, seg in optional:
        cost = estimate_tokens(seg.content)
        if used + cost <= max_tokens:
            used += cost
            included_indexed.append((idx, seg))
        else:
            dropped_indexed.append((idx, seg))

    # Restore original ordering for coherent prompt assembly
    included_indexed.sort(key=lambda item: item[0])
    dropped_indexed.sort(key=lambda item: item[0])

    return ContextBudgetResult(
        included=tuple(seg for _, seg in included_indexed),
        dropped=tuple(seg for _, seg in dropped_indexed),
        used_tokens=used,
        max_tokens=max_tokens,
    )


def redact_sensitive_text(text: str) -> tuple[str, tuple[RedactionFinding, ...]]:
    """Redact common API keys, tokens, and private keys before cloud LLM fallback."""
    redacted = text
    findings: list[RedactionFinding] = []
    for kind, pattern in SECRET_PATTERNS:
        redacted, count = pattern.subn(f"[REDACTED:{kind}]", redacted)
        if count > 0:
            findings.append(RedactionFinding(kind=kind, count=count))
    return redacted, tuple(findings)
