"""Unit and integration tests for paios-runtime Cognitive Runtime components."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
if str(PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PACKAGE_ROOT))

from paios_runtime import (  # noqa: E402
    AgentRegistry,
    AgentSpec,
    ContextSegment,
    ModelProfile,
    ModelRouter,
    PermissionManager,
    estimate_tokens,
    pack_context,
    redact_sensitive_text,
)


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class ModelRouterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()
        self.local_fast = ModelProfile(
            model_id="llama3.1:8b",
            provider="ollama",
            is_local=True,
            capabilities=("chat", "code"),
            max_context_tokens=8192,
            cost_per_1k_tokens=0.0,
            priority=1,
        )
        self.cloud_pro = ModelProfile(
            model_id="claude-3.5-sonnet",
            provider="openrouter",
            is_local=False,
            capabilities=("chat", "code", "reasoning"),
            max_context_tokens=200000,
            cost_per_1k_tokens=0.003,
            priority=5,
        )
        self.router = ModelRouter(
            [self.local_fast, self.cloud_pro],
            failure_threshold=2,
            cooldown_seconds=30.0,
            clock=self.clock,
        )

    def test_offline_first_prefers_local_model_with_cloud_fallback(self) -> None:
        decision = self.router.route(required_capability="code", estimated_tokens=2048)
        self.assertEqual(decision.selected.model_id, "llama3.1:8b")
        self.assertFalse(decision.used_cloud_fallback)
        self.assertEqual([m.model_id for m in decision.fallbacks], ["claude-3.5-sonnet"])

    def test_offline_first_falls_back_to_cloud_when_context_exceeds_local(self) -> None:
        decision = self.router.route(required_capability="code", estimated_tokens=32000)
        self.assertEqual(decision.selected.model_id, "claude-3.5-sonnet")
        self.assertTrue(decision.used_cloud_fallback)

    def test_local_only_never_routes_to_cloud(self) -> None:
        with self.assertRaises(RuntimeError):
            self.router.route(
                required_capability="reasoning",
                estimated_tokens=512,
                policy="local_only",
            )

    def test_circuit_breaker_trips_and_recovers_after_cooldown(self) -> None:
        self.assertFalse(self.router.record_failure("llama3.1:8b"))
        self.assertTrue(self.router.record_failure("llama3.1:8b"))
        self.assertFalse(self.router.is_healthy("llama3.1:8b"))

        # Routes to cloud while local circuit is open
        decision = self.router.route(required_capability="chat", estimated_tokens=512)
        self.assertEqual(decision.selected.model_id, "claude-3.5-sonnet")

        # Cooldown expires -> local model recovers
        self.clock.advance(31.0)
        self.assertTrue(self.router.is_healthy("llama3.1:8b"))
        recovered = self.router.route(required_capability="chat", estimated_tokens=512)
        self.assertEqual(recovered.selected.model_id, "llama3.1:8b")

    def test_capability_first_prefers_richer_model(self) -> None:
        decision = self.router.route(
            required_capability="chat",
            estimated_tokens=512,
            policy="capability_first",
        )
        self.assertEqual(decision.selected.model_id, "claude-3.5-sonnet")


class AgentRegistryAndPermissionTests(unittest.TestCase):
    def test_registry_matches_active_agents_by_priority(self) -> None:
        registry = AgentRegistry()
        registry.register(
            AgentSpec(
                agent_name="tutor-v2",
                agent_type="specialist",
                version="2.0.0",
                supported_tasks=("explain", "quiz"),
                supported_tools=("search_notes",),
                required_permissions=("read:notes",),
                priority=1,
            )
        )
        registry.register(
            AgentSpec(
                agent_name="tutor-v1",
                agent_type="specialist",
                version="1.0.0",
                supported_tasks=("explain",),
                supported_tools=("search_notes",),
                required_permissions=("read:notes",),
                priority=5,
            )
        )
        found = registry.find_agents(task="explain", tool="search_notes")
        self.assertEqual([a.agent_name for a in found], ["tutor-v2", "tutor-v1"])

        registry.set_status("tutor-v2", "paused")
        active = registry.find_agents(task="explain")
        self.assertEqual([a.agent_name for a in active], ["tutor-v1"])

    def test_permission_manager_default_deny_and_hitl_approval(self) -> None:
        guard = PermissionManager(require_approval_scopes={"exec:shell", "net:cloud_llm"})

        denied = guard.check(
            granted_permissions={"read:notes"},
            required_permissions=("read:notes", "write:notes"),
        )
        self.assertFalse(denied.allowed)
        self.assertFalse(denied.requires_approval)
        self.assertEqual(denied.missing_permissions, ("write:notes",))

        needs_hitl = guard.check(
            granted_permissions={"read:notes", "exec:shell"},
            required_permissions=("read:notes", "exec:shell"),
        )
        self.assertFalse(needs_hitl.allowed)
        self.assertTrue(needs_hitl.requires_approval)
        self.assertEqual(needs_hitl.approval_scopes, ("exec:shell",))

        approved = guard.check(
            granted_permissions={"read:notes", "exec:shell"},
            required_permissions=("read:notes", "exec:shell"),
            approved_scopes={"exec:shell"},
        )
        self.assertTrue(approved.allowed)
        self.assertFalse(approved.requires_approval)


class ContextBudgetAndRedactionTests(unittest.TestCase):
    def test_pack_context_prioritizes_pinned_and_high_priority_segments(self) -> None:
        segments = [
            ContextSegment("system", "A" * 20, priority=100, pinned=True),  # 5 tokens
            ContextSegment("low", "B" * 40, priority=10),  # 10 tokens
            ContextSegment("high", "C" * 32, priority=90),  # 8 tokens
        ]
        result = pack_context(segments, max_tokens=15)
        self.assertEqual([s.source for s in result.included], ["system", "high"])
        self.assertEqual([s.source for s in result.dropped], ["low"])
        self.assertEqual(result.used_tokens, 13)

    def test_pack_context_raises_when_pinned_exceeds_budget(self) -> None:
        with self.assertRaises(ValueError):
            pack_context([ContextSegment("system", "X" * 100, pinned=True)], max_tokens=10)

    def test_redact_sensitive_text_masks_keys_and_tokens(self) -> None:
        # Assemble synthetic fixture strings dynamically to avoid false-positive secret scanners
        fake_openai = "sk" + "-proj-1234567890abcdef123456"
        fake_google = "AI" + "zaSyA1234567890abcdefghijk"
        fake_github = "gh" + "p_1234567890abcdefghij123456"
        fake_aws = "AK" + "IAIOSFODNN7EXAMPLE"
        sample = f"OPENAI={fake_openai} GOOGLE={fake_google} GH={fake_github} AWS={fake_aws}"

        redacted, findings = redact_sensitive_text(sample)
        self.assertNotIn(fake_openai, redacted)
        self.assertNotIn(fake_google, redacted)
        self.assertNotIn(fake_github, redacted)
        self.assertNotIn(fake_aws, redacted)
        kinds = {f.kind for f in findings}
        self.assertEqual(
            kinds,
            {"openai_or_openrouter_key", "google_api_key", "github_token", "aws_access_key"},
        )
        self.assertEqual(estimate_tokens(""), 0)
        self.assertGreater(estimate_tokens("hello"), 0)


if __name__ == "__main__":
    unittest.main()
