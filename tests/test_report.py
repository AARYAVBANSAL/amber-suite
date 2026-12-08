import json
import re
import shutil
import subprocess
import sys
from datetime import date

import pytest
from openpyxl import load_workbook

from amber_suite import pipeline as pl, report
from amber_suite.discover import discover

from conftest import D


@pytest.fixture(scope="module")
def run_env():
    from amber_suite.testing import OracleLLM
    d = discover(D, as_of=date(2026, 12, 1))
    return pl.run(d.input, OracleLLM(D / "ground_truth.json")), d.input


def test_html_is_self_contained_and_embeds_source_pages(run_env):
    env, inp = run_env
    html = report.render_html(env, inp)
    assert "http://" not in html.replace("http://www.w3.org", "") and "https://" not in html  # no CDN, works offline
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert {"bid_A.pdf", "spec_26_24_13.pdf", "submittal_C.pdf", "schedule.xlsx"} <= set(data["docs"])
    assert data["decision"]["outcome"] == "human_decision"


def test_every_finding_source_has_an_embedded_page_or_a_quote(run_env):
    env, inp = run_env
    payload = report.build_payload(env, inp)
    for f in payload["findings"]:
        for s in f["sources"]:
            pages = payload["docs"].get(s["doc"])
            assert (pages and any(p["loc"] == s["locator"] for p in pages)) or s["quote"], (f["id"], s)


def test_script_tag_cannot_be_broken_by_document_text(run_env):
    env, inp = run_env
    env.warnings.append("evil </script><script>alert(1)</script>")
    html = report.render_html(env, inp)
    assert html.count("</script>") == 2  # data block + app script only
    env.warnings.pop()


def test_excel_leveling_recalculates_to_the_same_prices(run_env, tmp_path):
    env, _ = run_env
    x = tmp_path / "d.xlsx"
    report.export_xlsx(env, x)
    wb = load_workbook(x)
    assert {"Decision", "Leveling", "Scope coverage", "Findings and sources"} <= set(wb.sheetnames)
    ws = wb["Leveling"]
    formula_row = next(r for r in ws.iter_rows(min_row=1) if str(r[0].value).startswith("Leveled total"))
    assert all(str(c.value).startswith("=") for c in formula_row[1:])
    soffice = shutil.which("soffice")
    if not soffice:
        pytest.skip("LibreOffice not installed; formula recalculation not checked")
    subprocess.run([soffice, "--headless", "--convert-to", "xlsx", "--outdir", str(tmp_path / "re"), str(x)], capture_output=True, timeout=120)
    v = load_workbook(tmp_path / "re" / "d.xlsx", data_only=True)["Leveling"]
    row = next(r for r in v.iter_rows() if str(r[0].value).startswith("Leveled total"))
    assert [c.value for c in row[1:]] == [496250, 468500, 456300]
