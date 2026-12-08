import os
import pytest
from amber_suite.core import units
from amber_suite.core.docs import Document, Page, load_document, _load_pdf_pypdf, _load_pdf_docling
from amber_suite.core.verify import number_in_text, verify_source, cap_confidence
from amber_suite.core.schemas import Source

# docling loads PyTorch; mark tests that actually invoke it so the standard
# `pytest -q` suite stays stable. Run with AMBER_TEST_DOCLING=1 to include them.
_needs_docling = pytest.mark.skipif(
    not os.getenv("AMBER_TEST_DOCLING"),
    reason="set AMBER_TEST_DOCLING=1 to run docling tests (loads PyTorch)",
)


def doc():
    return Document("d.pdf", [Page("p.1", "The main bus shall be rated not less than 3000 A.\nFreight is by oth-\ners."), Page("p.2", "Warranty: 24 months from energization.")])


def test_quote_found_with_correct_page():
    assert doc().find_quote("Warranty: 24 months from energization.") == "p.2"


def test_quote_tolerates_whitespace_case_hyphenation():
    d = doc()
    assert d.find_quote("the MAIN bus   shall be rated not less than 3000 A") == "p.1"
    assert d.find_quote("Freight is by others") == "p.1"


def test_paraphrase_does_not_verify():
    assert doc().find_quote("Warranty lasts two years after energizing") is None


def test_too_short_quote_never_verifies():
    assert doc().find_quote("A.") is None


def test_verify_source_corrects_wrong_locator_and_flags_fake():
    ok = verify_source(doc(), "d.pdf", "p.9", "Warranty: 24 months from energization.")
    assert ok.verified and ok.locator == "p.2"
    bad = verify_source(doc(), "d.pdf", "p.1", "Warranty: 36 months from energization.")
    assert not bad.verified


def test_confidence_capped_without_verified_source():
    conf, needs, why = cap_confidence(0.95, [Source(doc="d", locator="p.1", verified=False)])
    assert conf <= 0.3 and needs and why
    assert cap_confidence(0.95, [Source(doc="d", locator="p.1", verified=True)])[0] == 0.95


def test_number_in_text():
    assert number_in_text(412000, "TOTAL: USD 412,000")
    assert not number_in_text(412000, "TOTAL: USD 421,000")
    assert number_in_text(0.2, "accuracy class 0.2")


def test_units_convert_and_compare():
    ok, _ = units.compare(">=", 65, "kA", 65000, "A")
    assert ok is True
    ok, _ = units.compare("<=", 19.5, "ft", 240, "in")
    assert ok is True  # 234 in
    ok, _ = units.compare("<=", 252, "in.", 240, "in")
    assert ok is False
    ok, _ = units.compare(">=", 2, "years", 24, "months")
    assert ok is True


def test_units_refuse_incomparable():
    assert units.compare(">=", 5, "kW", 3, "A")[0] is None
    assert units.compare(">=", 5, None, 3, "A")[0] is None
    assert units.compare(">=", 5, "furlongs", 3, "m")[0] is None


def test_pdf_loader_gives_page_locators(sample_data):
    d = load_document(sample_data / "spec_26_24_13.pdf")
    assert [p.locator for p in d.pages] == ["p.1", "p.2", "p.3"]


def test_quote_spanning_pages_reports_starting_page():
    d = Document("x", [Page("p.1", "The breakers shall be draw-out"), Page("p.2", "type power circuit breakers per UL.")])
    assert d.find_quote("breakers shall be draw-out type power circuit breakers") == "p.1"


def test_quote_verification_is_fast_on_large_documents():
    import time
    pages = [Page(f"p.{i}", ("The contractor shall provide item %d of the switchgear assembly as described herein. " % i) * 40) for i in range(1, 301)]
    d = Document("big", pages)
    t = time.time()
    for i in range(1, 301):
        assert d.find_quote(f"shall provide item {i} of the switchgear") == f"p.{i}"
    assert time.time() - t < 3


def test_truncation_is_flagged():
    d = Document("x", [Page("p.1", "a" * 50), Page("p.2", "b" * 50)])
    d.render_for_llm(max_chars=60)
    assert d.truncated
    d.render_for_llm()
    assert not d.truncated


# ---- Docling backend tests ---------------------------------------------------

@_needs_docling
def test_docling_pdf_gives_same_page_count(sample_data):
    """docling and pypdf should both return a page per PDF page."""
    pypdf_pages = _load_pdf_pypdf(sample_data / "spec_26_24_13.pdf")
    docling_pages = _load_pdf_docling(sample_data / "spec_26_24_13.pdf")
    assert len(pypdf_pages) == len(docling_pages) == 3


@_needs_docling
def test_docling_pages_have_p_locators(sample_data):
    pages = _load_pdf_docling(sample_data / "bid_A.pdf")
    assert all(p.locator.startswith("p.") for p in pages)
    assert pages[0].locator == "p.1"


@_needs_docling
def test_docling_extracts_known_text(sample_data):
    """docling must find the total price that the oracle uses for extraction."""
    pages = _load_pdf_docling(sample_data / "bid_A.pdf")
    full = " ".join(p.text for p in pages)
    assert "412,000" in full or "412000" in full


@_needs_docling
def test_docling_quote_findable(sample_data):
    """find_quote() works on a document loaded via docling."""
    pages = _load_pdf_docling(sample_data / "spec_26_24_13.pdf")
    doc = Document("spec_26_24_13.pdf", pages)
    # find_quote requires 6+ squashed chars; use a phrase we know is in the spec
    locator = doc.find_quote("shall be rated")
    assert locator is not None


def test_backend_env_pypdf_skips_docling(sample_data, monkeypatch):
    """AMBER_PDF_BACKEND=pypdf must not call docling even if installed."""
    monkeypatch.setenv("AMBER_PDF_BACKEND", "pypdf")
    import amber_suite.core.docs as docs_mod
    called = []
    orig = docs_mod._load_pdf_docling

    def spy(path):
        called.append(path)
        return orig(path)

    monkeypatch.setattr(docs_mod, "_load_pdf_docling", spy)
    load_document(sample_data / "bid_A.pdf")
    assert not called


@_needs_docling
def test_backend_env_docling_uses_docling(sample_data, monkeypatch):
    """AMBER_PDF_BACKEND=docling must call the docling loader."""
    monkeypatch.setenv("AMBER_PDF_BACKEND", "docling")
    import amber_suite.core.docs as docs_mod
    called = []
    orig = docs_mod._load_pdf_docling

    def spy(path):
        called.append(path)
        return orig(path)

    monkeypatch.setattr(docs_mod, "_load_pdf_docling", spy)
    load_document(sample_data / "bid_A.pdf")
    assert called


@_needs_docling
def test_backend_auto_uses_docling_when_installed(sample_data, monkeypatch):
    """AMBER_PDF_BACKEND=auto uses docling when docling is installed."""
    monkeypatch.setenv("AMBER_PDF_BACKEND", "auto")
    import amber_suite.core.docs as docs_mod
    called = []
    orig = docs_mod._load_pdf_docling

    def spy(path):
        called.append(path)
        return orig(path)

    monkeypatch.setattr(docs_mod, "_load_pdf_docling", spy)
    load_document(sample_data / "bid_A.pdf")
    assert called


def test_default_backend_is_pypdf(sample_data, monkeypatch):
    """Default backend is pypdf (docling is opt-in to avoid heavy model loads)."""
    monkeypatch.delenv("AMBER_PDF_BACKEND", raising=False)
    import amber_suite.core.docs as docs_mod
    called = []
    orig = docs_mod._load_pdf_docling

    def spy(path):
        called.append(path)
        return orig(path)

    monkeypatch.setattr(docs_mod, "_load_pdf_docling", spy)
    load_document(sample_data / "bid_A.pdf")
    assert not called, "docling should not be called when AMBER_PDF_BACKEND is unset"


# ---------------------------------------------------------------------------
# GeminiBackend — mocked (no real API key needed)
# ---------------------------------------------------------------------------

class TestGeminiBackend:
    def test_get_backend_returns_gemini_when_env_set(self, monkeypatch):
        """AMBER_LLM_BACKEND=gemini selects GeminiBackend."""
        monkeypatch.setenv("AMBER_LLM_BACKEND", "gemini")
        monkeypatch.setenv("AMBER_API_KEY", "fake-key")
        monkeypatch.setenv("AMBER_MODEL", "gemini-2.0-flash")

        # Stub out the google-genai Client so no network call is made
        import types as _types
        import amber_suite.core.llm as llm_mod

        fake_client = object.__new__(object)
        monkeypatch.setattr(llm_mod, "_gemini_client_factory",
                            lambda key: fake_client, raising=False)

        # Patch google.genai so the import doesn't fail
        fake_genai = _types.SimpleNamespace(
            Client=lambda api_key: fake_client,
        )
        fake_gtypes = _types.SimpleNamespace(GenerateContentConfig=lambda **kw: None)
        import sys
        google_ns = _types.ModuleType("google")
        google_genai_ns = _types.ModuleType("google.genai")
        google_genai_ns.__version__ = "3.8.0"
        google_genai_ns.Client = lambda api_key: fake_client
        google_genai_ns.types = fake_gtypes
        sys.modules.setdefault("google", google_ns)
        sys.modules["google.genai"] = google_genai_ns
        sys.modules["google.genai.types"] = fake_gtypes

        from amber_suite.core.llm import get_backend, GeminiBackend
        from amber_suite.core.usage import Tracker
        be = get_backend(Tracker())
        assert isinstance(be, GeminiBackend)
        assert be.model == "gemini-2.0-flash"

    def test_gemini_backend_retries_on_429(self, monkeypatch):
        """GeminiBackend retries up to _MAX_RETRIES times on 429 / rate-limit errors."""
        from amber_suite.core.llm import GeminiBackend
        from amber_suite.core.usage import Tracker
        from pydantic import BaseModel

        class _Out(BaseModel):
            x: int

        calls = []

        class _FakeClient:
            class models:
                @staticmethod
                def generate_content(*, model, contents, config):
                    calls.append(model)
                    if len(calls) < 3:
                        raise RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")
                    import types as _t
                    resp = _t.SimpleNamespace(
                        text='{"x": 7}',
                        usage_metadata=_t.SimpleNamespace(
                            prompt_token_count=10, candidates_token_count=5
                        ),
                    )
                    return resp

        be = GeminiBackend.__new__(GeminiBackend)
        be.tracker = Tracker()
        be.model = "gemini-2.0-flash"

        import types as _t
        be._genai = _t.SimpleNamespace()
        be._gtypes = _t.SimpleNamespace(
            GenerateContentConfig=lambda **kw: _t.SimpleNamespace()
        )
        be._client = _FakeClient()

        monkeypatch.setattr("time.sleep", lambda s: None)  # don't actually wait

        result = be.complete_json(system="sys", user="usr", schema=_Out)
        assert result.x == 7
        assert len(calls) == 3  # failed twice, succeeded third time

    def test_gemini_backend_raises_after_all_retries_exhausted(self, monkeypatch):
        """After _MAX_RETRIES all rate-limited, LLMError is raised."""
        from amber_suite.core.llm import GeminiBackend, LLMError
        from amber_suite.core.usage import Tracker
        from pydantic import BaseModel

        class _Out(BaseModel):
            x: int

        class _AlwaysRateLimit:
            class models:
                @staticmethod
                def generate_content(*, model, contents, config):
                    raise RuntimeError("429 rate limit")

        be = GeminiBackend.__new__(GeminiBackend)
        be.tracker = Tracker()
        be.model = "gemini-2.0-flash"

        import types as _t
        be._genai = _t.SimpleNamespace()
        be._gtypes = _t.SimpleNamespace(
            GenerateContentConfig=lambda **kw: _t.SimpleNamespace()
        )
        be._client = _AlwaysRateLimit()

        monkeypatch.setattr("time.sleep", lambda s: None)
        with pytest.raises(LLMError, match="retries exhausted"):
            be.complete_json(system="sys", user="usr", schema=_Out)

    def test_gemini_backend_non_rate_limit_error_raises_immediately(self, monkeypatch):
        """Non-429 errors are not retried — they raise LLMError immediately."""
        from amber_suite.core.llm import GeminiBackend, LLMError
        from amber_suite.core.usage import Tracker
        from pydantic import BaseModel

        class _Out(BaseModel):
            x: int

        calls = []

        class _FakeClient:
            class models:
                @staticmethod
                def generate_content(*, model, contents, config):
                    calls.append(1)
                    raise RuntimeError("400 invalid request")

        be = GeminiBackend.__new__(GeminiBackend)
        be.tracker = Tracker()
        be.model = "gemini-2.0-flash"

        import types as _t
        be._genai = _t.SimpleNamespace()
        be._gtypes = _t.SimpleNamespace(
            GenerateContentConfig=lambda **kw: _t.SimpleNamespace()
        )
        be._client = _FakeClient()

        with pytest.raises(LLMError):
            be.complete_json(system="sys", user="usr", schema=_Out)
        assert len(calls) == 1  # only one attempt, no retries
