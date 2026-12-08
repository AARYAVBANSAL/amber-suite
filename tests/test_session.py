"""Tests for persistent session memory."""
import pytest

from amber_suite.core.session import SessionStore


@pytest.fixture
def store(tmp_path):
    return SessionStore(db_path=tmp_path / "test.db")


class TestBasicOperations:
    def test_log_run_returns_id(self, store):
        eid = store.log_run("pkg-1", outcome="recommend", summary="Brightline wins")
        assert isinstance(eid, int)
        assert eid > 0

    def test_events_returns_logged_events(self, store):
        store.log_run("pkg-1", outcome="recommend")
        evts = store.events("pkg-1")
        assert len(evts) == 1
        assert evts[0].event_type == "run_completed"

    def test_events_isolated_per_session(self, store):
        store.log_run("pkg-1", outcome="recommend")
        store.log_run("pkg-2", outcome="conditional")
        assert len(store.events("pkg-1")) == 1
        assert len(store.events("pkg-2")) == 1

    def test_multiple_runs_ordered(self, store):
        store.log_run("pkg-1", outcome="human_decision")
        store.log_run("pkg-1", outcome="conditional")
        store.log_run("pkg-1", outcome="recommend")
        evts = store.events("pkg-1")
        assert len(evts) == 3
        outcomes = [e.data["outcome"] for e in evts]
        assert outcomes == ["human_decision", "conditional", "recommend"]

    def test_latest_run_returns_last(self, store):
        store.log_run("pkg-1", outcome="human_decision")
        store.log_run("pkg-1", outcome="recommend")
        latest = store.latest_run("pkg-1")
        assert latest is not None
        assert latest["outcome"] == "recommend"

    def test_latest_run_none_for_unknown_session(self, store):
        assert store.latest_run("does-not-exist") is None

    def test_all_session_ids(self, store):
        store.log_run("pkg-1", outcome="recommend")
        store.log_run("pkg-2", outcome="conditional")
        ids = store.all_session_ids()
        assert "pkg-1" in ids
        assert "pkg-2" in ids


class TestChangeDeltaDetection:
    def test_first_run_returns_first_run_type(self, store):
        delta = store.detect_delta("pkg-1", {"spec.pdf": "abc"})
        assert delta["type"] == "first_run"

    def test_no_change_when_hashes_identical(self, store):
        store.log_run("pkg-1", outcome="recommend", doc_hashes={"spec.pdf": "abc", "bid_a.pdf": "def"})
        delta = store.detect_delta("pkg-1", {"spec.pdf": "abc", "bid_a.pdf": "def"})
        assert delta["type"] == "no_change"
        assert delta["changes"] == []

    def test_modified_doc_detected(self, store):
        store.log_run("pkg-1", outcome="recommend", doc_hashes={"spec.pdf": "abc", "bid_a.pdf": "old"})
        delta = store.detect_delta("pkg-1", {"spec.pdf": "abc", "bid_a.pdf": "new"})
        assert delta["type"] == "delta"
        changes = {c["name"]: c["type"] for c in delta["changes"]}
        assert changes.get("bid_a.pdf") == "modified_doc"

    def test_new_doc_detected(self, store):
        store.log_run("pkg-1", outcome="recommend", doc_hashes={"spec.pdf": "abc"})
        delta = store.detect_delta("pkg-1", {"spec.pdf": "abc", "new_bid.pdf": "xyz"})
        assert delta["type"] == "delta"
        changes = {c["name"]: c["type"] for c in delta["changes"]}
        assert changes.get("new_bid.pdf") == "new_doc"

    def test_removed_doc_detected(self, store):
        store.log_run("pkg-1", outcome="recommend", doc_hashes={"spec.pdf": "abc", "old_bid.pdf": "def"})
        delta = store.detect_delta("pkg-1", {"spec.pdf": "abc"})
        assert delta["type"] == "delta"
        changes = {c["name"]: c["type"] for c in delta["changes"]}
        assert changes.get("old_bid.pdf") == "removed_doc"

    def test_prev_outcome_returned(self, store):
        store.log_run("pkg-1", outcome="human_decision")
        delta = store.detect_delta("pkg-1", {"spec.pdf": "abc"})
        assert delta["prev_outcome"] == "human_decision"


class TestClarification:
    def test_log_clarification_recorded(self, store):
        store.log_clarification("pkg-1", vendor="Alder", subject="Spec clarification",
                                asks=["Confirm interrupting capacity", "Confirm lead time"])
        evts = store.events("pkg-1")
        assert len(evts) == 1
        assert evts[0].event_type == "clarification_sent"
        assert evts[0].data["vendor"] == "Alder"
        assert len(evts[0].data["asks"]) == 2


class TestHashHelpers:
    def test_hash_text_stable(self):
        h1 = SessionStore.hash_text("hello world")
        h2 = SessionStore.hash_text("hello world")
        assert h1 == h2

    def test_hash_text_different_for_different_content(self):
        h1 = SessionStore.hash_text("aaa")
        h2 = SessionStore.hash_text("bbb")
        assert h1 != h2

    def test_hash_file(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("test content")
        h = SessionStore.hash_file(f)
        assert len(h) == 16


class TestRenderHistory:
    def test_render_history_no_events(self, store):
        output = store.render_history("unknown-pkg")
        assert "No history" in output

    def test_render_history_shows_outcome(self, store):
        store.log_run("pkg-1", outcome="recommend", recommended_vendor="Alder", summary="Alder wins on price")
        output = store.render_history("pkg-1")
        assert "recommend" in output
        assert "Alder" in output

    def test_render_all_empty(self, store):
        output = store.render_all()
        assert "No session" in output

    def test_render_all_shows_packages(self, store):
        store.log_run("project.pkg-1", outcome="recommend")
        store.log_run("project.pkg-2", outcome="conditional")
        output = store.render_all()
        assert "project.pkg-1" in output
        assert "project.pkg-2" in output
