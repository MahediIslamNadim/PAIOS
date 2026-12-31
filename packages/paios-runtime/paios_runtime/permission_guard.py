"""Agent Registry and default-deny Permission Manager for PAIOS Multi-Agent CRA."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

VALID_AGENT_STATUSES = frozenset({"active", "paused", "disabled"})


@dataclass(frozen=True)
class AgentSpec:
    """Metadata matching `agent_registry` in PAIOS 05-AI-Runtime-Architecture-p2.md."""

    agent_name: str
    agent_type: str
    version: str
    supported_tasks: tuple[str, ...]
    supported_tools: tuple[str, ...] = ()
    required_permissions: tuple[str, ...] = ()
    description: str = ""
    status: str = "active"
    priority: int = 10

    def __post_init__(self) -> None:
        if not self.agent_name or not self.agent_name.strip():
            raise ValueError("agent_name must not be blank")
        if not self.agent_type or not self.agent_type.strip():
            raise ValueError("agent_type must not be blank")
        if not self.version or not self.version.strip():
            raise ValueError("version must not be blank")
        if self.status not in VALID_AGENT_STATUSES:
            raise ValueError(f"status must be one of {sorted(VALID_AGENT_STATUSES)}")


@dataclass(frozen=True)
class PermissionDecision:
    """Outcome of evaluating required permissions against granted scopes and HITL policy."""

    allowed: bool
    requires_approval: bool
    missing_permissions: tuple[str, ...]
    approval_scopes: tuple[str, ...]
    reason: str


class AgentRegistry:
    """In-memory registry for discovering and prioritizing specialized PAIOS agents."""

    def __init__(self) -> None:
        self._agents: dict[str, AgentSpec] = {}

    def register(self, spec: AgentSpec) -> None:
        """Register or replace an agent specification by unique agent_name."""
        self._agents[spec.agent_name] = spec

    def get(self, agent_name: str) -> AgentSpec | None:
        """Return an AgentSpec by name, or None if not registered."""
        return self._agents.get(agent_name)

    def set_status(self, agent_name: str, status: str) -> AgentSpec:
        """Update an agent's lifecycle status ('active', 'paused', 'disabled')."""
        if status not in VALID_AGENT_STATUSES:
            raise ValueError(f"status must be one of {sorted(VALID_AGENT_STATUSES)}")
        existing = self._agents.get(agent_name)
        if existing is None:
            raise KeyError(f"Unknown agent: {agent_name}")
        updated = AgentSpec(
            agent_name=existing.agent_name,
            agent_type=existing.agent_type,
            version=existing.version,
            supported_tasks=existing.supported_tasks,
            supported_tools=existing.supported_tools,
            required_permissions=existing.required_permissions,
            description=existing.description,
            status=status,
            priority=existing.priority,
        )
        self._agents[agent_name] = updated
        return updated

    def find_agents(
        self,
        *,
        task: str | None = None,
        tool: str | None = None,
        active_only: bool = True,
    ) -> list[AgentSpec]:
        """Find matching agents ordered by ascending priority then agent_name."""
        matches: list[AgentSpec] = []
        for spec in self._agents.values():
            if active_only and spec.status != "active":
                continue
            if task is not None and task not in spec.supported_tasks:
                continue
            if tool is not None and tool not in spec.supported_tools:
                continue
            matches.append(spec)
        matches.sort(key=lambda item: (item.priority, item.agent_name))
        return matches


class PermissionManager:
    """Default-deny permission evaluator with Human-in-the-Loop (HITL) escalation."""

    def __init__(self, *, require_approval_scopes: Iterable[str] = ()) -> None:
        self._approval_scopes = frozenset(scope.strip() for scope in require_approval_scopes if scope.strip())

    def check(
        self,
        *,
        granted_permissions: Iterable[str],
        required_permissions: Iterable[str],
        approved_scopes: Iterable[str] = (),
    ) -> PermissionDecision:
        """Evaluate whether execution is permitted or requires explicit user approval."""
        granted = frozenset(p.strip() for p in granted_permissions if p.strip())
        required = tuple(sorted({p.strip() for p in required_permissions if p.strip()}))
        approved = frozenset(p.strip() for p in approved_scopes if p.strip())

        missing = tuple(p for p in required if p not in granted)
        if missing:
            return PermissionDecision(
                allowed=False,
                requires_approval=False,
                missing_permissions=missing,
                approval_scopes=(),
                reason=f"Denied: missing required permission(s): {', '.join(missing)}.",
            )

        pending_approval = tuple(
            p for p in required if p in self._approval_scopes and p not in approved
        )
        if pending_approval:
            return PermissionDecision(
                allowed=False,
                requires_approval=True,
                missing_permissions=(),
                approval_scopes=pending_approval,
                reason=f"Approval required for sensitive scope(s): {', '.join(pending_approval)}.",
            )

        return PermissionDecision(
            allowed=True,
            requires_approval=False,
            missing_permissions=(),
            approval_scopes=(),
            reason="Allowed: all required permissions granted and approved.",
        )
