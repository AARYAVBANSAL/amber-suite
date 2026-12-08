import shutil
from datetime import date

import pytest

from amber_suite.discover import classify_document, discover

from conftest import D

MESSY = {"bid_A.pdf": "Alder_Q-0417_FINAL.pdf", "bid_B.pdf": "doc2.pdf", "bid_C.pdf": "scan0003.pdf", "spec_26_24_13.pdf": "26-24-13.pdf", "submittal_B.pdf": "BPS_S_114.pdf",
         "submittal_C.pdf": "CEM_208_rev0.pdf", "schedule.xlsx": "P6_export.xlsx", "purchase_orders.xlsx": "open_pos.xlsx", "vendor_history.xlsx": "history.xlsx", "package.json": "package.json"}


@pytest.fixture
def messy(tmp_path):
    for src, dst in MESSY.items():
        shutil.copy(D / src, tmp_path / dst)
    return tmp_path


def test_classifies_by_content_when_names_are_meaningless(messy):
    d = discover(messy, as_of=date(2026, 12, 1))
    assert d.ok and not d.unclassified
    assert sorted(d.roles["bid"]) == ["Alder_Q-0417_FINAL.pdf", "doc2.pdf", "scan0003.pdf"]
    assert d.roles["spec"] == ["26-24-13.pdf"]
    assert sorted(d.roles["submittal"]) == ["BPS_S_114.pdf", "CEM_208_rev0.pdf"]
    assert d.roles["schedule"] == ["P6_export.xlsx"] and d.roles["purchase_orders"] == ["open_pos.xlsx"] and d.roles["vendor_history"] == ["history.xlsx"]


def test_unrecognisable_file_is_reported_not_guessed(messy):
    (messy / "notes.txt").write_text("lunch is at noon. see you there.")
    d = discover(messy)
    assert any(n == "notes.txt" for n, _ in d.unclassified) and "notes.txt" not in sum(d.roles.values(), [])


def test_missing_required_type_is_explained(messy):
    (messy / "open_pos.xlsx").unlink()
    d = discover(messy)
    assert not d.ok and any("purchase_orders" in n for n in d.notes)


def test_two_specs_is_ambiguous_and_stops(messy):
    shutil.copy(D / "spec_26_24_13.pdf", messy / "spec_copy.pdf")
    d = discover(messy)
    assert not d.ok and any("More than one spec" in n for n in d.notes)


def test_missing_scope_is_explained(messy):
    (messy / "package.json").unlink()
    d = discover(messy)
    assert not d.ok and any("scope" in n.lower() for n in d.notes)


def test_form_values_override_package_json(messy):
    d = discover(messy, need_by=date(2028, 1, 1), budget_usd=1.0)
    assert d.input.package.need_by_date == date(2028, 1, 1) and d.input.package.budget_usd == 1.0


def test_missing_folder_is_a_clear_error():
    with pytest.raises(FileNotFoundError):
        discover("/no/such/folder")


def test_pipeline_matches_submittals_by_content_without_labels(messy, oracle):
    from amber_suite import pipeline as pl
    d = discover(messy, as_of=date(2026, 12, 1))
    env = pl.run(d.input, oracle())
    by = {c.vendor.split()[0]: c.compliance for c in env.result.candidates}
    assert by["Cobalt"] == "revise_and_resubmit" and by["Brightline"] == "approve_as_noted" and by["Alder"] == "not_checked"


def test_doc_classifier_returns_reason(sample_data):
    role, why = classify_document(sample_data / "bid_A.pdf")
    assert role == "bid" and "signals" in why
