"""Public web app for Amber Procurement Suite.

Local:   amber-suite ui [--port 8765] [--oracle]
Render:  set AMBER_LLM_BACKEND, AMBER_API_KEY, PORT (Render injects PORT automatically).
         Start command: amber-suite ui   (PORT + 0.0.0.0 are auto-detected)

Env vars
  AMBER_LLM_BACKEND   gemini / anthropic / local  (default anthropic)
  AMBER_API_KEY       your model API key — never logged or displayed
  AMBER_MODEL         model name, e.g. gemini-2.0-flash
  AMBER_ACCESS_CODE   optional secret; gates live analysis (samples always work)
  AMBER_RATE_LIMIT    max live runs per visitor IP per hour (default 5)
  AMBER_MAX_UPLOAD_MB max upload size in MB (default 80)
  AMBER_CACHE_DIR     disk cache dir; identical LLM calls are free on a cache hit
"""
from __future__ import annotations

import collections
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.routing import Route

from .discover import discover

# ── constants ────────────────────────────────────────────────────────────────
MAX_UPLOAD_BYTES  = int(os.getenv("AMBER_MAX_UPLOAD_MB", "80")) * 1024 * 1024
MAX_RUNS_PER_HOUR = int(os.getenv("AMBER_RATE_LIMIT", "5"))
ACCESS_CODE       = os.getenv("AMBER_ACCESS_CODE", "")
ALLOWED           = {".pdf", ".xlsx", ".xlsm", ".csv", ".txt", ".md", ".json"}

SAMPLE  = Path(__file__).resolve().parent.parent / "data" / "sample_project"
SAMPLES = {"switchgear": SAMPLE, "transformers": SAMPLE.parent / "sample_transformers"}

# ── shared state (each guarded by its own lock) ──────────────────────────────
JOBS: dict[str, dict] = {}
ROOT = Path(tempfile.mkdtemp(prefix="amber_ui_"))

_RATE_LOG: dict[str, collections.deque] = collections.defaultdict(collections.deque)
_RATE_LOCK = threading.Lock()

_HASH_TO_JOB: dict[str, str] = {}
_HASH_LOCK = threading.Lock()

_SAMPLE_BEST: dict[str, str] = {}  # which → job_id of best cached sample result
_STORY_CACHE: str | None = None


# ── small helpers ────────────────────────────────────────────────────────────
def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._ -]", "_", Path(name).name)[:120] or "file"


def _d(v: str | None) -> date | None:
    return date.fromisoformat(v) if v else None


def _client_ip(request: Request) -> str:
    xff = request.headers.get("x-forwarded-for", "")
    return (xff.split(",")[0].strip()
            or (request.client.host if request.client else "")
            or "unknown")


def _rate_check(ip: str) -> tuple[bool, int]:
    """Returns (allowed, seconds_until_next_slot). Logs one slot on allowed=True."""
    now = time.time()
    cutoff = now - 3600
    with _RATE_LOCK:
        q = _RATE_LOG[ip]
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= MAX_RUNS_PER_HOUR:
            return False, max(1, int(q[0] + 3600 - now) + 1)
        q.append(now)
        return True, 0


def _hash_upload(files: list[tuple[str, bytes]], opts: dict) -> str:
    h = hashlib.sha256()
    for name, data in sorted(files, key=lambda x: x[0]):
        h.update(name.encode())
        h.update(data)
    h.update(json.dumps(opts, sort_keys=True, default=str).encode())
    return h.hexdigest()[:20]


def _get_cached_job(content_hash: str) -> str | None:
    with _HASH_LOCK:
        job_id = _HASH_TO_JOB.get(content_hash)
    if not job_id:
        return None
    j = JOBS.get(job_id, {})
    if j.get("status") != "done":
        return None
    return job_id if (Path(j["dir"]) / "_out" / "report.html").exists() else None


def _is_quota_err(msg: str) -> bool:
    low = msg.lower()
    return any(k in low for k in ("429", "rate limit", "rate_limit",
                                  "resource_exhausted", "quota_exceeded",
                                  "quota exceeded", "toomanyrequests"))


def _has_live_backend() -> bool:
    return bool(os.getenv("AMBER_API_KEY") or os.getenv("ANTHROPIC_API_KEY"))


def _get_story() -> str:
    global _STORY_CACHE
    if _STORY_CACHE is not None:
        return _STORY_CACHE
    pre = Path(__file__).resolve().parent.parent / "video" / "demo_story_output.txt"
    if pre.exists():
        _STORY_CACHE = pre.read_text()
        return _STORY_CACHE
    from .cli import _run_story
    buf = io.StringIO()
    with redirect_stdout(buf):
        _run_story()
    _STORY_CACHE = buf.getvalue()
    return _STORY_CACHE


# ── job runners ───────────────────────────────────────────────────────────────
def _run_job(job_id: str, folder: Path, opts: dict, oracle,
             content_hash: str | None = None) -> None:
    from . import pipeline as pl, report

    job = JOBS[job_id]
    t0 = time.time()
    try:
        job["stage"] = "Reading your files"
        d = discover(folder,
                     need_by=opts.get("need_by"), order_by=opts.get("order_by"),
                     budget_usd=opts.get("budget"), as_of=opts.get("as_of"),
                     package_name=opts.get("name"), scope=opts.get("scope"))
        job["roles"], job["unclassified"], job["notes"] = d.roles, d.unclassified, d.notes
        if d.input is not None and opts.get("delay_cost") is not None:
            d.input.package.delay_cost_per_day = opts["delay_cost"]
        if d.input is None:
            raise ValueError("; ".join(d.notes) or "Could not set up the run")
        job["stage"] = "Reading bids, checking submittals and forecasting delivery"
        if oracle:
            from .testing import OracleLLM
            llm = OracleLLM(oracle if isinstance(oracle, Path) else SAMPLE / "ground_truth.json")
        else:
            from .core.llm import get_backend
            llm = get_backend()
        env = pl.run(d.input, llm)
        job["stage"] = "Writing the report"
        out = folder / "_out"
        out.mkdir(exist_ok=True)
        report.write_html(env, out / "report.html", d.input)
        report.export_xlsx(env, out / "decision.xlsx")
        (out / "result.json").write_text(env.model_dump_json(indent=2))
        job.update(status="done", stage="Done", seconds=round(time.time() - t0, 1))
        if content_hash:
            with _HASH_LOCK:
                _HASH_TO_JOB[content_hash] = job_id
    except Exception as e:  # noqa: BLE001 - shown to the user
        msg = str(e)
        if "authentication" in msg.lower():
            msg = ("No API key found. Set AMBER_API_KEY before starting the app, "
                   "or start it with --oracle for the offline demo.")
        elif _is_quota_err(msg):
            job.update(status="quota", stage="Quota reached",
                       error=(f"AI quota reached — try again in ~60 min. "
                              "The sample demos still work."),
                       seconds=round(time.time() - t0, 1))
            return
        job.update(status="error", stage="Failed", error=msg,
                   seconds=round(time.time() - t0, 1))


def _run_sample_job(job_id: str, folder: Path, which: str, force_oracle: bool) -> None:
    src = SAMPLES.get(which, SAMPLE)
    opts = {"need_by": None, "order_by": None, "as_of": date(2026, 12, 1),
            "budget": None, "name": None, "scope": []}

    if force_oracle:
        truth = src / "ground_truth.json"
        _run_job(job_id, folder, opts, truth if truth.exists() else True)
        return

    # Try live first if a backend is configured
    if _has_live_backend():
        JOBS[job_id]["mode"] = "live"
        _run_job(job_id, folder, opts, False)
        if JOBS[job_id].get("status") == "done":
            _SAMPLE_BEST[which] = job_id
            return

    # Oracle fallback — clean up any partial output from the live attempt
    out = folder / "_out"
    if out.exists():
        shutil.rmtree(out)
    JOBS[job_id].update(status="running", stage="Switching to offline demo",
                        error=None, mode="oracle")
    truth = src / "ground_truth.json"
    if truth.exists():
        _run_job(job_id, folder, opts, truth)
    else:
        JOBS[job_id].update(status="error", stage="Failed",
                            error="Sample answer key not found")


# ── HTML page ─────────────────────────────────────────────────────────────────
PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Amber Procurement Suite</title>
<style>
:root{--ink:#14213d;--mut:#5b6577;--bg:#f4f6fa;--card:#fff;--line:#dfe3ec;--amb:#e8890c}@media(prefers-color-scheme:dark){:root{--ink:#e8ecf5;--mut:#a3adc2;--bg:#0f1626;--card:#18233a;--line:#2a3856}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 Calibri,"Segoe UI",system-ui,sans-serif}main{max-width:760px;margin:0 auto;padding:32px 16px 80px}
h1{font:700 30px Cambria,Georgia,serif;margin:0}p.sub{color:var(--mut);margin:6px 0 22px}.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;margin-bottom:14px}
label{display:block;font-weight:600;margin:12px 0 4px}input,textarea{width:100%;padding:9px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink);font:inherit}
.row{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}.drop{border:2px dashed var(--line);border-radius:12px;padding:22px;text-align:center;color:var(--mut)}.drop.on{border-color:var(--amb)}
button.go{background:var(--amb);color:#fff;border:0;border-radius:10px;padding:12px 22px;font:700 16px inherit;cursor:pointer;margin-top:12px;margin-right:6px}button.go:disabled{opacity:.5}a{color:var(--amb)}
.warn{background:#fff1d6;color:#7a4d00;border:1px solid #f0c36d;border-radius:10px;padding:10px 12px;margin-bottom:14px}ul{padding-left:20px;margin:6px 0}.err{color:#b3261e}.sm{font-size:14px;color:var(--mut)}
pre.story{white-space:pre-wrap;background:var(--bg);border:1px solid var(--line);border-radius:8px;padding:14px;font:13px/1.6 Consolas,monospace;overflow-x:auto;max-height:60vh;overflow-y:auto}
</style></head><body><main>
<h1>Amber Procurement Suite</h1><p class="sub">Drop in the bids, the spec, submittals, the schedule and the PO log. Get one decision, with every claim traceable to its source page.</p>
__BANNER__
__ACCESS_CODE_CARD__
<form class="card" id="f" enctype="multipart/form-data">
<div class="drop" id="drop"><b>Drop files here</b> or <a href="#" id="pick">choose files</a><div class="sm">PDF, Excel, CSV or text. No need to label them.</div><input type="file" id="files" name="files" multiple hidden></div>
<ul id="list" class="sm"></ul>
<div class="row"><div><label>Need on site by</label><input type="date" name="need_by"></div><div><label>Order placed by</label><input type="date" name="order_by"></div><div><label>Budget (USD, optional)</label><input type="number" name="budget" min="0" step="1000"></div><div><label>Cost of 1 day of delay (USD)</label><input type="number" name="delay_cost" min="0" step="500"></div></div>
<label>Package name (optional)</label><input name="name" placeholder="e.g. 480 V switchgear">
<label>Scope items, one per line (only if you have no RFQ or package.json)</label><textarea name="scope" rows="4" placeholder="480 V switchgear lineup, complete&#10;Factory witness testing&#10;Seismic certification&#10;Freight to site"></textarea>
<button class="go" id="go" type="submit">Analyse</button>
<div class="sm" style="margin-top:8px">__RATE_INFO__</div></form>
<div class="card" id="status" hidden><b id="stage"></b><div class="sm" id="el"></div><div id="msg"></div></div>
<div class="card" id="story-card" hidden><b>Agent story demo — all five specialists offline</b><pre class="story" id="story-text"></pre></div>
__SAMPLE__
<p class="sm">__FOOTER_NOTE__</p></main>
<script>
const esc=s=>String(s==null?'':s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const files=document.getElementById('files'),drop=document.getElementById('drop'),list=document.getElementById('list');let picked=[];
function show(){list.innerHTML=picked.map(f=>'<li>'+esc(f.name)+'</li>').join('')}
document.getElementById('pick').onclick=e=>{e.preventDefault();files.click()};files.onchange=()=>{picked=picked.concat([...files.files]);show()};
['dragover','dragenter'].forEach(t=>drop.addEventListener(t,e=>{e.preventDefault();drop.classList.add('on')}));
['dragleave','drop'].forEach(t=>drop.addEventListener(t,e=>{e.preventDefault();drop.classList.remove('on')}));
drop.addEventListener('drop',e=>{picked=picked.concat([...e.dataTransfer.files]);show()});
function setStage(txt){document.getElementById('stage').textContent=txt}
function setMsg(html){document.getElementById('msg').innerHTML=html}
async function poll(id,t0){
 const r=await (await fetch('/status/'+id)).json();
 setStage(r.stage);document.getElementById('el').textContent=Math.round((Date.now()-t0)/1000)+' s';
 if(r.status==='running'){setTimeout(()=>poll(id,t0),1200);return}
 document.getElementById('go').disabled=false;
 if(r.status==='done'){
  setMsg('<p><a href="/report/'+id+'" target="_blank"><b>Open the decision report</b></a> &middot; <a href="/report/'+id+'/xlsx">Excel</a> &middot; <a href="/report/'+id+'/json">JSON</a></p>'+(r.unclassified&&r.unclassified.length?'<p class="sm">Not used: '+r.unclassified.map(u=>esc(u[0]+' ('+u[1]+')')).join('; ')+'</p>':''));
  window.open('/report/'+id,'_blank');
 } else if(r.status==='quota'){
  setMsg('<div class="warn">'+esc(r.error)+'</div><p><button class="go" onclick="runSample(\'switchgear\')">Try switchgear sample (always works)</button> <button class="go" onclick="runSample(\'transformers\')">Try transformers sample</button></p>');
 } else {
  setMsg('<p class="err"><b>Could not finish:</b> '+esc(r.error)+'</p>'+(r.unclassified&&r.unclassified.length?'<p class="sm">Could not classify: '+r.unclassified.map(u=>esc(u[0]+' ('+u[1]+')')).join('; ')+'</p>':''));
 }
}
document.getElementById('f').onsubmit=async e=>{
 e.preventDefault();if(!picked.length){alert('Add your files first');return}
 const fd=new FormData(e.target);fd.delete('files');picked.forEach(f=>fd.append('files',f));
 document.getElementById('go').disabled=true;document.getElementById('status').hidden=false;
 document.getElementById('story-card').hidden=true;setMsg('');setStage('Uploading');
 const resp=await fetch('/run',{method:'POST',body:fd});const j=await resp.json();
 if(j.error){
  if(resp.status===429){setMsg('<div class="warn">'+esc(j.error)+'</div><p><button class="go" onclick="runSample(\'switchgear\')">Try switchgear sample</button></p>');}
  else if(resp.status===403){setMsg('<p class="err">'+esc(j.error)+'</p>');}
  else{setMsg('<p class="err">'+esc(j.error)+'</p>');}
  document.getElementById('go').disabled=false;return;
 }
 if(j.cached){setStage('Returning cached result for these exact files');}
 poll(j.id,Date.now());
};
async function runSample(w){
 document.getElementById('status').hidden=false;document.getElementById('go').disabled=true;
 document.getElementById('story-card').hidden=true;setMsg('');setStage('Starting sample run');
 const j=await (await fetch('/run-sample?which='+(w||'switchgear'),{method:'POST'})).json();
 poll(j.id,Date.now());
}
async function runStory(){
 document.getElementById('story-card').hidden=false;document.getElementById('status').hidden=false;
 setStage('Running agent story (offline)');setMsg('');
 const j=await (await fetch('/story',{method:'POST'})).json();
 setStage('Done');document.getElementById('story-text').textContent=j.text;
}
</script></body></html>"""


def _page(oracle: bool) -> str:
    banner = ('<div class="warn"><b>Offline demo mode.</b> Extraction is answered from the sample '
              "project's answer key, not an AI model. The checking, pricing, unit logic and "
              "delivery forecast are real. Your own uploads will not work in this mode.</div>"
              ) if oracle else ""

    code_card = (
        '<div class="card" style="border-color:var(--amb)">'
        '<label>Access code <span class="sm">(required for live analysis)</span></label>'
        '<input name="access_code" type="password" autocomplete="off" '
        'placeholder="Enter your access code">'
        '<div class="sm">The sample demos always work without a code.</div></div>'
    ) if ACCESS_CODE else ""

    rate_info = (f"Live analysis: up to {MAX_RUNS_PER_HOUR} runs per hour per visitor IP."
                 + (" Access code required." if ACCESS_CODE else ""))

    footer_note = ("Runs on this server. Files are kept in a temporary folder for this session "
                   "and are not stored permanently.")

    sample = ""
    if SAMPLE.exists():
        sample = ('<div class="card"><b>Try a sample project</b><div class="sm">'
                  'Fictional data, runs offline. '
                  '<b>Switchgear:</b> 3 bids, 2 submittals, no clean winner — a priced trade-off. '
                  '<b>Transformers:</b> 8 bids with planted traps. '
                  '<b>Agent story:</b> all five specialists in sequence.</div>'
                  '<button class="go" onclick="runSample(\'switchgear\')">Switchgear (3 bids)</button>'
                  ' <button class="go" onclick="runSample(\'transformers\')">Transformers (8 bids)</button>'
                  ' <button class="go" onclick="runStory()">Agent story</button></div>')

    return (PAGE
            .replace("__BANNER__", banner)
            .replace("__ACCESS_CODE_CARD__", code_card)
            .replace("__RATE_INFO__", rate_info)
            .replace("__FOOTER_NOTE__", footer_note)
            .replace("__SAMPLE__", sample))


# ── Starlette app ─────────────────────────────────────────────────────────────
def create_app(oracle: bool = False) -> Starlette:

    async def index(request: Request):
        return HTMLResponse(_page(oracle))

    async def health(request: Request):
        return JSONResponse({
            "status": "ok",
            "backend": os.getenv("AMBER_LLM_BACKEND", "anthropic"),
            "model": os.getenv("AMBER_MODEL", ""),
        })

    async def story(request: Request):
        return JSONResponse({"text": _get_story()})

    async def run(request: Request):
        form = await request.form(max_files=60)

        # Access code gate
        if ACCESS_CODE and str(form.get("access_code", "")).strip() != ACCESS_CODE:
            return JSONResponse({"error": "Access code required or incorrect."}, status_code=403)

        # Rate limit
        ip = _client_ip(request)
        allowed, reset_in = _rate_check(ip)
        if not allowed:
            mins = (reset_in + 59) // 60
            return JSONResponse(
                {"error": (f"You have used your {MAX_RUNS_PER_HOUR} live runs for this hour. "
                           f"Try again in {mins} min. The sample demos always work.")},
                status_code=429)

        uploads = [f for f in form.getlist("files") if hasattr(f, "filename") and f.filename]
        if not uploads:
            return JSONResponse({"error": "No files received"}, status_code=400)

        # Read files (needed for hash)
        uploads_data: list[tuple[str, bytes]] = []
        total = 0
        for f in uploads:
            name = _safe(f.filename)
            if Path(name).suffix.lower() not in ALLOWED:
                continue
            data = await f.read()
            total += len(data)
            if total > MAX_UPLOAD_BYTES:
                return JSONResponse(
                    {"error": f"Upload too large ({MAX_UPLOAD_BYTES // 1024 // 1024} MB limit)"},
                    status_code=413)
            uploads_data.append((name, data))

        if not uploads_data:
            return JSONResponse(
                {"error": "No valid files received (PDF, Excel, CSV or text only)"},
                status_code=400)

        scope = [ln for ln in str(form.get("scope") or "").splitlines() if ln.strip()]
        try:
            opts = {
                "need_by": _d(form.get("need_by") or None),
                "order_by": _d(form.get("order_by") or None),
                "as_of": date.today(),
                "budget": float(form["budget"]) if form.get("budget") else None,
                "delay_cost": float(form["delay_cost"]) if form.get("delay_cost") else None,
                "name": (form.get("name") or "").strip() or None,
                "scope": scope,
            }
        except ValueError:
            return JSONResponse({"error": "Check the dates and budget"}, status_code=400)

        # Return cached result for identical files + options
        content_hash = _hash_upload(uploads_data, opts)
        cached = _get_cached_job(content_hash)
        if cached:
            return JSONResponse({"id": cached, "cached": True})

        job_id = uuid.uuid4().hex[:10]
        folder = ROOT / job_id
        folder.mkdir()
        for name, data in uploads_data:
            (folder / name).write_bytes(data)

        JOBS[job_id] = {
            "status": "running", "stage": "Queued",
            "unclassified": [], "roles": {}, "notes": [],
            "dir": str(folder), "mode": "live",
        }
        threading.Thread(
            target=_run_job,
            args=(job_id, folder, opts, False, content_hash),
            daemon=True,
        ).start()
        return JSONResponse({"id": job_id})

    async def run_sample(request: Request):
        which = request.query_params.get("which", "switchgear")

        # Serve cached result if still on disk
        cached = _SAMPLE_BEST.get(which)
        if cached and JOBS.get(cached, {}).get("status") == "done":
            p = Path(JOBS[cached]["dir"]) / "_out" / "report.html"
            if p.exists():
                return JSONResponse({"id": cached})

        src = SAMPLES.get(which, SAMPLE)
        job_id = uuid.uuid4().hex[:10]
        folder = ROOT / job_id
        shutil.copytree(src, folder, ignore=shutil.ignore_patterns("ground_truth.json"))
        JOBS[job_id] = {
            "status": "running", "stage": "Queued",
            "unclassified": [], "roles": {}, "notes": [],
            "dir": str(folder), "mode": "oracle" if oracle else "live",
        }
        threading.Thread(
            target=_run_sample_job,
            args=(job_id, folder, which, oracle),
            daemon=True,
        ).start()
        return JSONResponse({"id": job_id})

    async def status(request: Request):
        j = JOBS.get(request.path_params["id"])
        if not j:
            return JSONResponse(
                {"status": "error", "stage": "Unknown job", "error": "Unknown job",
                 "unclassified": []},
                status_code=404)
        return JSONResponse({k: v for k, v in j.items() if k != "dir"})

    def _file(name: str, media: str | None = None):
        async def h(request: Request):
            j = JOBS.get(request.path_params["id"])
            p = Path(j["dir"]) / "_out" / name if j else None
            if not p or not p.exists():
                return HTMLResponse("Not ready", status_code=404)
            return FileResponse(p, media_type=media,
                                filename=None if name.endswith(".html") else name)
        return h

    return Starlette(routes=[
        Route("/", index),
        Route("/health", health),
        Route("/story", story, methods=["POST"]),
        Route("/run", run, methods=["POST"]),
        Route("/run-sample", run_sample, methods=["POST"]),
        Route("/status/{id}", status),
        Route("/report/{id}", _file("report.html", "text/html")),
        Route("/report/{id}/xlsx", _file("decision.xlsx")),
        Route("/report/{id}/json", _file("result.json", "application/json")),
    ])


def serve(port: int = 8765, oracle: bool = False) -> None:
    import uvicorn

    # Render injects $PORT and expects 0.0.0.0; locally keep 127.0.0.1
    port = int(os.getenv("PORT", port))
    host = "0.0.0.0" if os.getenv("PORT") else "127.0.0.1"
    label = "   (offline demo mode)" if oracle else ""
    print(f"Amber Procurement Suite: http://{host}:{port}{label}")
    uvicorn.run(create_app(oracle), host=host, port=port, log_level="warning")
