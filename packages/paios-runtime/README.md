# PAIOS Cognitive Runtime (`paios-runtime`)

Zero-dependency, offline-first Python library implementing foundational **Cognitive Runtime Architecture (CRA)** components specified in [`05-AI-Runtime-Architecture-p1.md`](../../05-AI-Runtime-Architecture-p1.md) and [`05-AI-Runtime-Architecture-p2.md`](../../05-AI-Runtime-Architecture-p2.md):

- **Offline-First Model Router & Circuit Breaker** (`paios_runtime.model_router`) — routes requests across local (`ollama`) and optional cloud (`openrouter`, `openai_compat`) models by policy (`offline_first`, `local_only`, `cost_optimized`, `capability_first`), capability, context window, and live circuit-breaker health, returning an explainable `RoutingDecision`.
- **Agent Registry & Permission Manager** (`paios_runtime.permission_guard`) — implements `agent_registry` capability matching and default-deny, HITL-aware scope enforcement for multi-agent tool execution.
- **Context Budgeter & Secret Redactor** (`paios_runtime.context_budget`) — packs priority-weighted system/knowledge/memory segments into a strict token budget and redacts API keys/tokens/private keys before optional cloud fallback.

## Quickstart

Requires Python 3.10+ (standard library only).

```python
from paios_runtime import (
    AgentRegistry,
    AgentSpec,
    ContextSegment,
    ModelProfile,
    ModelRouter,
    PermissionManager,
    pack_context,
    redact_sensitive_text,
)

# 1. Offline-first model routing
router = ModelRouter([
    ModelProfile("llama3.1:8b", "ollama", is_local=True, capabilities=("chat", "code"), max_context_tokens=8192),
    ModelProfile("claude-3.5-sonnet", "openrouter", is_local=False, capabilities=("chat", "code", "reasoning"), max_context_tokens=200000, cost_per_1k_tokens=0.003),
])
decision = router.route(required_capability="code", estimated_tokens=2048, policy="offline_first")
print(decision.selected.model_id, decision.reason)

# 2. Agent registry & permission guard
registry = AgentRegistry()
registry.register(AgentSpec(
    agent_name="learning-tutor",
    agent_type="specialist",
    version="1.0.0",
    supported_tasks=("explain", "quiz"),
    supported_tools=("search_notes",),
    required_permissions=("read:notes",),
))
guard = PermissionManager(require_approval_scopes={"exec:shell", "net:cloud_llm"})
print(guard.check(granted_permissions={"read:notes"}, required_permissions=("read:notes",)))

# 3. Context budgeting & pre-cloud redaction
packed = pack_context([
    ContextSegment("system", "You are PAIOS.", priority=100, pinned=True),
    ContextSegment("memory", "User is studying STM32 PID loops.", priority=80),
], max_tokens=512)
clean_text, findings = redact_sensitive_text(user_prompt_text)
```

## Running Tests

```bash
python3 -m unittest discover -s packages/paios-runtime/tests -v
```
