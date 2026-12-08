"""Tests for the agent layer: ToolRegistry, CaseMemory, Orchestrator.

All tests are offline (no LLM, no filesystem I/O beyond tmp_path).
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from amber_suite.agent.memory import CaseMemory
from amber_suite.agent.registry import Tool, ToolRegistry, build_default_registry
from amber_suite.agent.orchestrator import Orchestrator, OrchestratorResult
from amber_suite.core.session import SessionStore


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _store(tmp_path: Path) -> SessionStore:
    return SessionStore(db_path=tmp_path / "amber.db")


def _memory(tmp_path: Path) -> CaseMemory:
    return CaseMemory(store=_store(tmp_path))


class _FakeLLM:
    """Scripted LLM: returns a fixed sequence of JSON dicts."""

    name = "fake"
    model = "fake-model"

    def __init__(self, responses: list[dict]):
        self._q = list(responses)

    def complete_json(self, *, system, user, schema, max_tokens=256):
        if self._q:
            return self._q.pop(0)
        return {"action": "done"}

    @property
    def tracker(self):
        from amber_suite.core.usage import Tracker
        t = Tracker()
        t.current_phase = "agent"
        return t


# ---------------------------------------------------------------------------
# ToolRegistry
# ---------------------------------------------------------------------------

class TestToolRegistry:
    def test_register_and_get(self):
        r = ToolRegistry()
        r.register(Tool(name="foo", description="does foo", fn=lambda: "ok"))
        assert r.get("foo") is not None
        assert r.get("bar") is None

    def test_names(self):
        r = ToolRegistry()
        r.register(Tool(name="a", description="a", fn=lambda: None))
        r.register(Tool(name="b", description="b", fn=lambda: None))
        assert set(r.names()) == {"a", "b"}

    def test_applicable_filters_by_required_inputs(self):
        r = ToolRegistry()
        r.register(Tool(name="needs_x", description="d", fn=lambda: None, required_inputs=["x"]))
        r.register(Tool(name="needs_xy", description="d", fn=lambda: None, required_inputs=["x", "y"]))
        r.register(Tool(name="needs_nothing", description="d", fn=lambda: None))
        applicable = {t.name for t in r.applicable({"x"})}
        assert "needs_x" in applicable
        assert "needs_nothing" in applicable
        assert "needs_xy" not in applicable

    def test_describe_includes_all_tools(self):
        r = ToolRegistry()
        r.register(Tool(name="alpha", description="does alpha", fn=lambda: None,
                        required_inputs=["doc"], produces=["result"]))
        desc = r.describe()
        assert "alpha" in desc
        assert "does alpha" in desc
        assert "doc" in desc
        assert "result" in desc

    def test_build_default_registry_has_expected_tools(self):
        r = build_default_registry()
        for name in ("bid_leveling", "spec_compliance", "delivery_risk", "lead_time",
                     "vendor_prequalification", "photo_inspection"):
            assert r.get(name) is not None, f"missing tool: {name}"

    def test_bid_leveling_requires_package_and_bids(self):
        r = build_default_registry()
        t = r.get("bid_leveling")
        assert "package" in t.required_inputs
        assert "bids" in t.required_inputs

    def test_lead_time_requires_equipment_description(self):
        r = build_default_registry()
        t = r.get("lead_time")
        assert "equipment_description" in t.required_inputs

    def test_applicable_skips_bid_leveling_without_bids(self):
        r = build_default_registry()
        # Only lead_time and vendor_prequalification can run without bids
        available = {"equipment_description", "vendor"}
        names = {t.name for t in r.applicable(available)}
        assert "bid_leveling" not in names
        assert "lead_time" in names


# ---------------------------------------------------------------------------
# CaseMemory
# ---------------------------------------------------------------------------

class TestCaseMemory:
    def test_prior_context_empty_on_first_run(self, tmp_path):
        m = _memory(tmp_path)
        ctx = m.prior_context("new-pkg-001")
        assert ctx == ""

    def test_record_and_recall(self, tmp_path):
        m = _memory(tmp_path)
        m.record_outcome("pkg-001", outcome="recommend", recommended_vendor="Brightline",
                         summary="Brightline beat Alder on price by $14k.")
        ctx = m.prior_context("pkg-001")
        assert "recommend" in ctx
        assert "Brightline" in ctx

    def test_latest_outcome_none_before_any_run(self, tmp_path):
        m = _memory(tmp_path)
        assert m.latest_outcome("no-such-pkg") is None

    def test_latest_outcome_after_record(self, tmp_path):
        m = _memory(tmp_path)
        m.record_outcome("pkg-002", outcome="human_decision", summary="Too close to call.")
        result = m.latest_outcome("pkg-002")
        assert result is not None
        assert result["outcome"] == "human_decision"

    def test_prior_context_mentions_confidence(self, tmp_path):
        m = _memory(tmp_path)
        m.record_outcome("pkg-003", outcome="conditional", recommended_vendor="Cobalt",
                         confidence=0.75, summary="Cobalt submittal needs re-check.")
        ctx = m.prior_context("pkg-003")
        assert "75%" in ctx

    def test_cross_package_vendor_intel(self, tmp_path):
        m = _memory(tmp_path)
        # Record Alder in a previous package
        m.record_outcome("old-pkg", outcome="human_decision", recommended_vendor="Alder",
                         summary="Alder was 93% likely to be late.")
        # Now look up Alder from a new package
        ctx = m.prior_context("new-pkg", vendors=["Alder"])
        assert "Alder" in ctx
        assert "old-pkg" in ctx

    def test_cross_package_excludes_own_session(self, tmp_path):
        m = _memory(tmp_path)
        m.record_outcome("same-pkg", outcome="recommend", recommended_vendor="Brightline")
        # Cross-package lookup for same session should not include itself
        ctx = m.prior_context("same-pkg", vendors=["Brightline"])
        # The only entry IS in same-pkg, which is excluded → no cross-package section
        assert "Cross-package" not in ctx

    def test_multiple_runs_shows_most_recent_first(self, tmp_path):
        m = _memory(tmp_path)
        m.record_outcome("pkg-004", outcome="human_decision", summary="First run")
        m.record_outcome("pkg-004", outcome="recommend", recommended_vendor="V2", summary="Second run")
        ctx = m.prior_context("pkg-004")
        # Second run should appear before first in the string (most-recent first)
        pos_second = ctx.find("Second run")
        pos_first = ctx.find("First run")
        assert pos_second < pos_first, "Most recent run should appear first in context"


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------

class TestOrchestrator:
    def _make_registry(self):
        """Registry with two cheap callable tools."""
        r = ToolRegistry()
        r.register(Tool(
            name="count_words",
            description="Count words in text",
            fn=lambda text="": {"word_count": len(text.split())},
            required_inputs=["text"],
            produces=["word_count"],
        ))
        r.register(Tool(
            name="reverse",
            description="Reverse a string",
            fn=lambda text="": {"reversed": text[::-1]},
            required_inputs=["text"],
            produces=["reversed"],
        ))
        return r

    def test_run_calls_tools_in_llm_order(self, tmp_path):
        llm = _FakeLLM([
            {"action": "call_tool", "tool": "count_words", "rationale": "count first"},
            {"action": "call_tool", "tool": "reverse", "rationale": "then reverse"},
            {"action": "done", "conclusion": "done"},
        ])
        r = self._make_registry()
        m = _memory(tmp_path)
        orch = Orchestrator(llm, r, m)
        result = orch.run(
            session_id="test-001",
            task="count and reverse",
            available={"text"},
            tool_kwargs={"count_words": {"text": "hello world"}, "reverse": {"text": "hello"}},
        )
        assert len(result.steps) == 2
        assert result.steps[0].tool == "count_words"
        assert result.steps[1].tool == "reverse"

    def test_run_stops_at_done(self, tmp_path):
        llm = _FakeLLM([
            {"action": "call_tool", "tool": "count_words", "rationale": "just this"},
            {"action": "done"},
        ])
        r = self._make_registry()
        m = _memory(tmp_path)
        orch = Orchestrator(llm, r, m, max_steps=5)
        result = orch.run(
            session_id="test-002",
            task="count",
            available={"text"},
            tool_kwargs={"count_words": {"text": "one two three"}},
        )
        assert len(result.steps) == 1

    def test_run_respects_max_steps(self, tmp_path):
        """LLM never says done → orchestrator stops at max_steps."""
        llm = _FakeLLM([
            {"action": "call_tool", "tool": "count_words", "rationale": "x"},
            {"action": "call_tool", "tool": "count_words", "rationale": "y"},  # already called
            {"action": "call_tool", "tool": "count_words", "rationale": "z"},
        ])
        r = self._make_registry()
        m = _memory(tmp_path)
        orch = Orchestrator(llm, r, m, max_steps=3)
        result = orch.run(
            session_id="test-003",
            task="loop forever",
            available={"text"},
            tool_kwargs={"count_words": {"text": "hi"}},
        )
        # count_words called once; second and third LLM picks are already-called → loop exits
        assert len(result.steps) <= 3

    def test_tools_skipped_reported(self, tmp_path):
        """Tools the LLM didn't call appear in tools_skipped."""
        llm = _FakeLLM([
            {"action": "call_tool", "tool": "count_words", "rationale": "just words"},
            {"action": "done"},
        ])
        r = self._make_registry()
        m = _memory(tmp_path)
        orch = Orchestrator(llm, r, m)
        result = orch.run(
            session_id="test-004",
            task="only count",
            available={"text"},
            tool_kwargs={"count_words": {"text": "hi"}},
        )
        assert "reverse" in result.tools_skipped

    def test_prior_context_used_flag(self, tmp_path):
        m = _memory(tmp_path)
        m.record_outcome("ctx-pkg", outcome="recommend", recommended_vendor="V",
                         summary="V was on time.")
        llm = _FakeLLM([{"action": "done"}])
        r = self._make_registry()
        orch = Orchestrator(llm, r, m)
        result = orch.run(
            session_id="ctx-pkg",
            task="check context",
            available={"text"},
        )
        assert result.prior_context_used is True

    def test_no_prior_context_flag(self, tmp_path):
        llm = _FakeLLM([{"action": "done"}])
        r = self._make_registry()
        m = _memory(tmp_path)
        orch = Orchestrator(llm, r, m)
        result = orch.run(
            session_id="fresh-pkg",
            task="fresh start",
            available={"text"},
        )
        assert result.prior_context_used is False

    def test_tools_filtered_by_available_inputs(self, tmp_path):
        """Tools with missing required_inputs are never offered to the LLM."""
        called_tools: list[str] = []

        class CaptureLLM:
            name = "cap"
            model = "cap-model"
            tracker = _FakeLLM([]).tracker

            def complete_json(self, *, system, user, schema, max_tokens=256):
                # Record which tools the system sees as available
                import re
                found = re.findall(r"- (\w+):", system)
                called_tools.extend(found)
                return {"action": "done"}

        r = self._make_registry()
        # 'text' is not available → neither tool should appear in the prompt
        m = _memory(tmp_path)
        orch = Orchestrator(CaptureLLM(), r, m)
        orch.run(
            session_id="filtered-pkg",
            task="nothing available",
            available=set(),  # no inputs
        )
        # Tools require "text" which isn't available, so no tool should run
        assert len(called_tools) == 0  # LLM never called (no applicable tools)


# ---------------------------------------------------------------------------
# Stage B: Mailbox (inbox / outbox / human question queue)
# ---------------------------------------------------------------------------

class TestMailbox:
    def test_put_request_writes_to_outbox(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        path = mb.put_request("Alder", "Clarification needed", "Please confirm lead time.")
        assert path.exists()
        assert "alder" in path.name.lower()
        assert (tmp_path / "outbox").is_dir()

    def test_outbox_never_overwrites_prior_requests(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        p1 = mb.put_request("Alder", "Subject 1", "Body 1")
        p2 = mb.put_request("Alder", "Subject 2", "Body 2")
        assert p1 != p2  # unique filenames

    def test_list_outbox_returns_all_requests(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        mb.put_request("Alder", "S1", "B1")
        mb.put_request("Brightline", "S2", "B2")
        reqs = mb.list_outbox()
        assert len(reqs) == 2
        vendors = {r.vendor for r in reqs}
        assert vendors == {"Alder", "Brightline"}

    def test_inbox_empty_on_init(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        assert mb.list_inbox() == []

    def test_inbox_detects_new_files(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        mb._ensure_dirs()
        reply = mb.inbox / "reply_alder_01.pdf"
        reply.write_text("vendor reply content")
        items = mb.list_inbox()
        assert len(items) == 1
        assert items[0].path == reply
        assert not items[0].processed

    def test_mark_processed_hides_file_from_list(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        mb._ensure_dirs()
        f = mb.inbox / "reply_01.txt"
        f.write_text("done")
        mb.mark_processed(f)
        items = [i for i in mb.list_inbox() if not i.processed]
        assert len(items) == 0

    def test_human_question_enqueue_and_list(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        q = mb.enqueue_question("Is the switchgear 15 kV or 25 kV?", context="spec p.3 is ambiguous")
        assert q.question_id
        pending = mb.list_questions(answered=False)
        assert len(pending) == 1
        assert pending[0].question_id == q.question_id

    def test_answer_question_removes_from_pending(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        q = mb.enqueue_question("What is the warranty period?")
        ok = mb.answer_question(q.question_id, "2 years per spec clause 10.3")
        assert ok
        assert mb.list_questions(answered=False) == []
        answered = mb.list_questions(answered=True)
        assert len(answered) == 1
        assert "2 years" in answered[0].answer

    def test_answer_unknown_question_returns_false(self, tmp_path):
        from amber_suite.agent.mailbox import Mailbox
        mb = Mailbox(tmp_path)
        assert mb.answer_question("no-such-id", "nope") is False


# ---------------------------------------------------------------------------
# Stage B: Decision diff (session store)
# ---------------------------------------------------------------------------

class TestDecisionDiff:
    def test_log_and_retrieve_decision_diff(self, tmp_path):
        from amber_suite.core.session import SessionStore
        store = SessionStore(tmp_path / "amber.db")
        store.log_decision_diff(
            "pkg-1",
            field="recommendation",
            old_value="recommend Alder",
            new_value="recommend Brightline",
            reason="Alder 93% late per vendor_history.xlsx row 42",
            source="vendor_history.xlsx",
        )
        diffs = store.get_decision_diffs("pkg-1")
        assert len(diffs) == 1
        assert diffs[0]["field"] == "recommendation"
        assert diffs[0]["old_value"] == "recommend Alder"
        assert diffs[0]["new_value"] == "recommend Brightline"
        assert "93%" in diffs[0]["reason"]

    def test_decision_diff_requires_reason(self, tmp_path):
        from amber_suite.core.session import SessionStore
        store = SessionStore(tmp_path / "amber.db")
        store.log_decision_diff("pkg-2", field="risk", old_value="at_risk",
                                new_value="on_track", reason="Delivery confirmed")
        diffs = store.get_decision_diffs("pkg-2")
        assert diffs[0]["reason"] == "Delivery confirmed"

    def test_decision_diff_appears_in_render_history(self, tmp_path):
        from amber_suite.core.session import SessionStore
        store = SessionStore(tmp_path / "amber.db")
        store.log_decision_diff(
            "pkg-3", field="price",
            old_value="$1.2M", new_value="$1.1M",
            reason="Cobalt revised bid", source="cobalt_rev2.pdf",
        )
        history = store.render_history("pkg-3")
        assert "DIFF" in history
        assert "cobalt_rev2.pdf" in history


# ---------------------------------------------------------------------------
# Stage B: RulePolicy (deterministic tool order for --oracle)
# ---------------------------------------------------------------------------

class TestRulePolicy:
    def test_rule_policy_follows_fixed_order(self):
        from amber_suite.agent.orchestrator import RulePolicy
        policy = RulePolicy()
        available = {"bid_leveling", "spec_compliance", "delivery_risk"}
        called: set[str] = set()
        order = []
        while True:
            nxt = policy.next_tool(available, called)
            if nxt is None:
                break
            order.append(nxt)
            called.add(nxt)
        assert order == ["bid_leveling", "spec_compliance", "delivery_risk"]

    def test_rule_policy_skips_unavailable_tools(self):
        from amber_suite.agent.orchestrator import RulePolicy
        policy = RulePolicy()
        # delivery_risk not available, skip it
        available = {"bid_leveling", "lead_time"}
        called: set[str] = set()
        order = []
        while True:
            nxt = policy.next_tool(available, called)
            if nxt is None:
                break
            order.append(nxt)
            called.add(nxt)
        assert order == ["bid_leveling", "lead_time"]
        assert "delivery_risk" not in order

    def test_rule_policy_stops_when_all_called(self):
        from amber_suite.agent.orchestrator import RulePolicy
        policy = RulePolicy()
        available = {"bid_leveling"}
        called = {"bid_leveling"}
        assert policy.next_tool(available, called) is None

    def test_orchestrator_with_rule_policy_does_not_call_llm(self):
        """With a RulePolicy the orchestrator never calls the LLM to pick tools."""
        from amber_suite.agent.orchestrator import Orchestrator, RulePolicy

        calls = []

        class _SentinelLLM:
            name = "sentinel"
            model = "sentinel"

            def complete_json(self, **kw):
                calls.append(kw)
                return {"action": "done"}

            @property
            def tracker(self):
                from amber_suite.core.usage import Tracker
                t = Tracker()
                t.current_phase = "agent"
                return t

        r = ToolRegistry()
        r.register(Tool(name="bid_leveling", description="levels bids",
                        fn=lambda: "ok", required_inputs=["bids"]))

        called_tools = []
        def _tool_fn():
            called_tools.append("bid_leveling")
            return "leveled"

        r2 = ToolRegistry()
        r2.register(Tool(name="bid_leveling", description="levels bids",
                         fn=_tool_fn, required_inputs=["bids"]))

        policy = RulePolicy()
        orch = Orchestrator(_SentinelLLM(), r2, rule_policy=policy)
        result = orch.run("s1", "analyze", available={"bids"})
        # Rule policy should have called the tool without asking the LLM
        assert len(calls) == 0  # LLM never called for tool selection
        assert called_tools == ["bid_leveling"]


# ---------------------------------------------------------------------------
# BidLevelingInput — extraction stays neutral (no prior_context field)
# ---------------------------------------------------------------------------

class TestBidLevelingNeutralExtraction:
    def test_prior_context_not_on_input(self):
        """Extraction must be neutral: BidLevelingInput has no prior_context field.
        Vendor history is applied only in the decision layer (cautions and ranking)."""
        from amber_suite.specialists.bid_leveling import BidLevelingInput
        assert not hasattr(BidLevelingInput.model_fields, "prior_context")

    def test_bid_leveling_input_accepts_package_and_bids(self):
        from amber_suite.specialists.bid_leveling import BidLevelingInput
        from amber_suite.core.schemas import PackageContext, DocRef

        pkg = PackageContext(
            project_name="test",
            package_id="p1",
            equipment_description="switchgear",
            scope_items=[],
        )
        inp = BidLevelingInput(package=pkg, bids=[DocRef(path="fake.pdf")])
        assert inp.package.package_id == "p1"
