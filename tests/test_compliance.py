from amber_suite.core.schemas import DocRef
from amber_suite.specialists import compliance as cp

from conftest import D


def run(llm, sub):
    return cp.run(cp.ComplianceInput(spec=DocRef(path=str(D / "spec_26_24_13.pdf")), submittal=DocRef(path=str(D / f"submittal_{sub}.pdf"))), llm)


def status(env):
    return {i.attribute: i for i in env.result.items}


def test_cobalt_deviations_match_ground_truth(oracle, truth):
    s = status(run(oracle(), "C"))
    exp = truth["expected"]["submittal_C_statuses"]
    for attr in exp["deviates"]:
        assert s[attr].status == "deviates", attr
    for attr in exp["missing"]:
        assert s[attr].status == "missing", attr
    assert run(oracle(), "C").result.recommended_action == "revise_and_resubmit"


def test_unit_conversion_is_done_by_code(oracle):
    b, c = status(run(oracle(), "B")), status(run(oracle(), "C"))
    assert b["lineup_length"].status == "compliant"  # 19.5 ft = 234 in <= 240 in
    assert c["lineup_length"].status == "deviates"   # 252 in
    assert b["main_bus_rating"].status == "compliant"  # 3200 A >= 3000 A


def test_critical_missing_item_is_escalated(oracle):
    env = run(oracle(), "C")
    assert "R009" in env.result.critical_open
    assert status(env)["arc_flash_maintenance_switch"].severity == "critical"


def test_advisory_gap_does_not_block(oracle):
    env = run(oracle(), "B")
    assert env.result.recommended_action == "approve_as_noted"
    sp = status(env)["spare_parts_list"]
    assert sp.status == "missing" and sp.severity == "minor" and not sp.needs_human


def test_findings_cite_both_documents(oracle):
    env = run(oracle(), "C")
    f = next(f for f in env.findings if f.data["req_id"] == "R004")
    assert {s.doc for s in f.sources} == {"spec_26_24_13.pdf", "submittal_C.pdf"}
    assert all(s.verified for s in f.sources)


def test_invented_requirement_is_dropped(oracle):
    def mutate(kind, d):
        if kind == "spec":
            d["requirements"].append(dict(clause="9.9", attribute="made_up_rating", kind="numeric", operator=">=", value=99, unit="kA", mandatory=True,
                                          quote="Switchgear shall withstand 99 kA for 10 seconds.", locator="p.2"))
        return d
    env = run(oracle(mutate), "B")
    assert "made_up_rating" not in status(env)
    assert any("dropped" in w for w in env.warnings)


def test_fabricated_submittal_quote_is_never_compliant(oracle):
    def mutate(kind, d):
        if kind == "submittal":
            for c in d["claims"]:
                if c.get("quote", "") and "65 kA" in c["quote"]:
                    c["quote"], c["value"] = "Short-circuit current rating: 100 kA at 480 V", 100
        return d
    s = status(run(oracle(mutate), "B"))["short_circuit_rating"]
    assert s.status == "unclear" and s.needs_human and s.confidence <= 0.3


def test_missed_requirement_triggers_recall_second_pass(oracle):
    calls = {"n": 0}

    def mutate(kind, d):
        if kind == "spec" and calls["n"] == 0:  # first pass forgets two requirements
            calls["n"] += 1
            d["requirements"] = [r for r in d["requirements"] if r["attribute"] not in {"ul_listing", "warranty_period"}]
        return d
    env = run(oracle(mutate), "B")
    assert {"ul_listing", "warranty_period"} <= set(status(env))


def test_handoff_present_when_unclear_mandatory(oracle):
    def mutate(kind, d):
        if kind == "submittal":
            for c in d["claims"]:
                if c.get("unit") == "kA":
                    c["unit"] = None
        return d
    env = run(oracle(mutate), "B")
    assert status(env)["short_circuit_rating"].status == "unclear"
    assert env.handoff.required and env.result.recommended_action in {"human_review", "revise_and_resubmit"}


def test_truncated_submittal_never_claims_missing(oracle, monkeypatch):
    from amber_suite.core import docs
    orig = docs.Document.render_for_llm

    def cut(self, max_chars=400_000):
        out = orig(self, max_chars)
        if self.name.startswith("submittal"):
            self.truncated = True
        return out
    monkeypatch.setattr(docs.Document, "render_for_llm", cut)

    def mutate(kind, d):
        if kind == "submittal":
            d["claims"] = [c for c in d["claims"] if c["req_id"] != "R009"]  # model found nothing for one item
        return d
    env = run(oracle(mutate), "C")
    s = status(env)["arc_flash_maintenance_switch"]
    assert s.status == "unclear" and s.needs_human
    assert any("cut off" in w or "reading budget" in w for w in env.warnings)


def test_duplicate_requirements_are_collapsed(oracle):
    def mutate(kind, d):
        if kind == "spec" and d["requirements"]:
            d["requirements"] = d["requirements"] + [dict(d["requirements"][0])]
        return d
    env = run(oracle(mutate), "B")
    attrs = [i.attribute for i in env.result.items]
    assert len(attrs) == len(set(attrs))


def test_decimal_values_do_not_split_shall_sentences():
    from amber_suite.specialists.compliance import SHALL_RE

    hits = [m.group(0).strip() for m in SHALL_RE.finditer("2.1.B Primary voltage shall be 34.5 kV. 2.2.A Class not worse than 0.2 shall apply.")]
    assert hits[0].endswith("34.5 kV.") and "0.2 shall apply" in hits[1]
