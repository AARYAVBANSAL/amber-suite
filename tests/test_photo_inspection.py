"""Tests for photo inspection specialist.

The vision path requires an API key; all tests here use .txt files
(text mode) or test the comparison logic directly — fully offline.
"""
import csv
from pathlib import Path

import pytest

from amber_suite.core.schemas import DocRef
from amber_suite.specialists.photo_inspection import (
    PhotoInspectionInput,
    PhotoInspectionResult,
    _compare,
    _NameplateExtraction,
    _extract_ka,
    _extract_kv,
    _extract_amps,
    _fuzzy_match,
)


# ---------------------------------------------------------------------------
# Unit tests for value extraction helpers
# ---------------------------------------------------------------------------

class TestExtractKv:
    def test_15kv(self):
        assert _extract_kv("15 kV") == pytest.approx(15.0)

    def test_480v_to_kv(self):
        assert _extract_kv("480V") == pytest.approx(0.48)

    def test_case_insensitive(self):
        assert _extract_kv("15KV") == pytest.approx(15.0)

    def test_none_for_empty(self):
        assert _extract_kv("") is None

    def test_none_for_no_voltage(self):
        assert _extract_kv("2000 A three phase") is None


class TestExtractAmps:
    def test_2000a(self):
        assert _extract_amps("2000 A") == pytest.approx(2000.0)

    def test_case_insensitive(self):
        assert _extract_amps("1200A") == pytest.approx(1200.0)

    def test_none_for_empty(self):
        assert _extract_amps("") is None


class TestExtractKa:
    def test_40ka(self):
        assert _extract_ka("40 kA") == pytest.approx(40.0)

    def test_kaic(self):
        assert _extract_ka("65 kAIC") == pytest.approx(65.0)

    def test_none_for_empty(self):
        assert _extract_ka("") is None


class TestFuzzyMatch:
    def test_exact_match(self):
        assert _fuzzy_match("Siemens", "Siemens")

    def test_case_insensitive(self):
        assert _fuzzy_match("siemens", "SIEMENS")

    def test_substring(self):
        assert _fuzzy_match("ABB", "ABB Ltd.")

    def test_no_match(self):
        assert not _fuzzy_match("Siemens", "Eaton")

    def test_empty(self):
        assert not _fuzzy_match("", "Siemens")


# ---------------------------------------------------------------------------
# Comparison logic tests
# ---------------------------------------------------------------------------

def _plate(**kwargs) -> _NameplateExtraction:
    defaults = dict(
        manufacturer_quote="",
        ratings_quote="",
    )
    defaults.update(kwargs)
    return _NameplateExtraction(**defaults)


class TestCompareVoltage:
    def test_matching_voltage(self):
        plate = _plate(rated_voltage="15 kV", ratings_quote="15 kV, 2000 A")
        inp = PhotoInspectionInput(photos=[], expected_voltage="15 kV")
        items = _compare(plate, inp)
        v = next(i for i in items if i.field == "voltage_rating")
        assert v.match == "match"

    def test_mismatched_voltage_critical(self):
        plate = _plate(rated_voltage="15 kV", ratings_quote="15 kV")
        inp = PhotoInspectionInput(photos=[], expected_voltage="27 kV")
        items = _compare(plate, inp)
        v = next(i for i in items if i.field == "voltage_rating")
        assert v.match == "mismatch"
        assert v.severity == "critical"

    def test_voltage_from_po_description(self):
        plate = _plate(rated_voltage="15 kV", ratings_quote="15 kV")
        inp = PhotoInspectionInput(photos=[], po_description="15 kV medium-voltage switchgear 2000 A")
        items = _compare(plate, inp)
        v = next((i for i in items if i.field == "voltage_rating"), None)
        assert v is not None
        assert v.match == "match"


class TestCompareInterrupting:
    def test_matching_ka(self):
        plate = _plate(interrupting_capacity="40 kA", ratings_quote="40 kA", interrupting_quote="40 kA")
        inp = PhotoInspectionInput(photos=[], expected_interrupting_ka=40.0)
        items = _compare(plate, inp)
        k = next((i for i in items if i.field == "interrupting_capacity_ka"), None)
        assert k is not None
        assert k.match == "match"

    def test_higher_ka_acceptable(self):
        """Delivered > ordered is OK for interrupting capacity."""
        plate = _plate(interrupting_capacity="65 kA", ratings_quote="65 kA", interrupting_quote="65 kA")
        inp = PhotoInspectionInput(photos=[], expected_interrupting_ka=40.0)
        items = _compare(plate, inp)
        k = next((i for i in items if i.field == "interrupting_capacity_ka"), None)
        assert k is not None
        assert k.match == "match"

    def test_lower_ka_mismatch(self):
        plate = _plate(interrupting_capacity="35 kA", ratings_quote="35 kA", interrupting_quote="35 kA")
        inp = PhotoInspectionInput(photos=[], expected_interrupting_ka=40.0)
        items = _compare(plate, inp)
        k = next((i for i in items if i.field == "interrupting_capacity_ka"), None)
        assert k is not None
        assert k.match == "mismatch"
        assert k.severity == "critical"


class TestCompareManufacturer:
    def test_matching_manufacturer(self):
        plate = _plate(manufacturer="Siemens", manufacturer_quote="Siemens", ratings_quote="")
        inp = PhotoInspectionInput(photos=[], expected_manufacturer="Siemens")
        items = _compare(plate, inp)
        m = next((i for i in items if i.field == "manufacturer"), None)
        assert m is not None
        assert m.match == "match"
        assert m.severity == "minor"

    def test_different_manufacturer_minor(self):
        plate = _plate(manufacturer="Eaton", manufacturer_quote="Eaton", ratings_quote="")
        inp = PhotoInspectionInput(photos=[], expected_manufacturer="Siemens")
        items = _compare(plate, inp)
        m = next((i for i in items if i.field == "manufacturer"), None)
        assert m is not None
        assert m.match == "mismatch"
        assert m.severity == "minor"


class TestSerialRecorded:
    def test_serial_informational(self):
        plate = _plate(serial_number="SN-123456", manufacturer_quote="", ratings_quote="")
        inp = PhotoInspectionInput(photos=[])
        items = _compare(plate, inp)
        s = next((i for i in items if i.field == "serial_number"), None)
        assert s is not None
        assert s.severity == "informational"
        assert s.delivered == "SN-123456"


# ---------------------------------------------------------------------------
# Text-mode integration test (offline, no API key needed)
# ---------------------------------------------------------------------------

class TestTextMode:
    def test_txt_file_runs_offline(self, tmp_path, monkeypatch):
        """With a .txt file, the specialist goes through llm.complete_json —
        in offline tests we mock it out to return a canned extraction."""
        from amber_suite.specialists import photo_inspection as pi
        from amber_suite.core.llm import LLMBackend

        class FakeBackend(LLMBackend):
            name = "fake"
            model = "fake"

            def _call(self, system, user, schema, max_tokens):
                return {
                    "manufacturer": "Siemens",
                    "model_number": "3AH50",
                    "rated_voltage": "15 kV",
                    "rated_current_a": "2000 A",
                    "interrupting_capacity": "40 kA",
                    "manufacturer_quote": "SIEMENS",
                    "ratings_quote": "15 kV / 2000 A / 40 kA sym",
                }, 100, 50

        txt = tmp_path / "nameplate.txt"
        txt.write_text("SIEMENS  3AH50\n15 kV / 2000 A / 40 kA sym\nSN-20240001")

        inp = pi.PhotoInspectionInput(
            photos=[DocRef(path=str(txt))],
            expected_voltage="15 kV",
            expected_current_a=2000.0,
            expected_interrupting_ka=40.0,
            expected_manufacturer="Siemens",
        )
        env = pi.run(inp, llm=FakeBackend())
        assert env.result is not None
        assert env.result.photos_analyzed == 1
        assert env.result.nameplate.rated_voltage == "15 kV"

    def test_all_match_returns_ok_status(self, tmp_path, monkeypatch):
        from amber_suite.specialists import photo_inspection as pi
        from amber_suite.core.llm import LLMBackend

        class FakeBackend(LLMBackend):
            name = "fake"
            model = "fake"

            def _call(self, system, user, schema, max_tokens):
                return {
                    "manufacturer": "ABB",
                    "rated_voltage": "15 kV",
                    "rated_current_a": "2000 A",
                    "interrupting_capacity": "40 kA",
                    "manufacturer_quote": "ABB",
                    "ratings_quote": "15 kV 2000 A 40 kA",
                }, 100, 50

        txt = tmp_path / "nameplate.txt"
        txt.write_text("ABB 15kV 2000A 40kA")

        inp = pi.PhotoInspectionInput(
            photos=[DocRef(path=str(txt))],
            expected_voltage="15 kV",
            expected_current_a=2000.0,
            expected_interrupting_ka=40.0,
        )
        env = pi.run(inp, llm=FakeBackend())
        assert env.result is not None
        assert env.result.critical_count == 0
        assert env.result.all_critical_match

    def test_critical_mismatch_triggers_handoff(self, tmp_path):
        from amber_suite.specialists import photo_inspection as pi
        from amber_suite.core.llm import LLMBackend

        class FakeBackend(LLMBackend):
            name = "fake"
            model = "fake"

            def _call(self, system, user, schema, max_tokens):
                return {
                    "manufacturer": "Eaton",
                    "rated_voltage": "15 kV",
                    "rated_current_a": "2000 A",
                    "interrupting_capacity": "35 kA",  # lower than spec!
                    "manufacturer_quote": "Eaton",
                    "ratings_quote": "15 kV 2000 A 35 kA",
                }, 100, 50

        txt = tmp_path / "nameplate.txt"
        txt.write_text("Eaton 15kV 2000A 35kA")

        inp = pi.PhotoInspectionInput(
            photos=[DocRef(path=str(txt))],
            expected_interrupting_ka=40.0,
        )
        env = pi.run(inp, llm=FakeBackend())
        assert env.result is not None
        assert env.result.critical_count >= 1
        assert env.handoff.required
        assert not env.result.all_critical_match

    def test_no_photos_returns_needs_human(self):
        from amber_suite.specialists import photo_inspection as pi

        inp = pi.PhotoInspectionInput(photos=[])
        env = pi.run(inp)
        assert env.status == "needs_human"
