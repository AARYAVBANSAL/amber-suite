"""Document loading with citation-grade locators, and verbatim quote checking.

PDF backends
------------
  pypdf   (default, always available)  — fast, text-only
  docling (optional, `pip install "amber-suite[ocr]"`) — layout-aware:
          preserves table structure, handles multi-column text, renders
          tables as Markdown so the LLM sees clean rows and columns.

Select with AMBER_PDF_BACKEND env var: "auto" (default), "docling", "pypdf".
"auto" uses docling when it is installed, otherwise falls back to pypdf.
"""
from __future__ import annotations

import csv
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .schemas import DocRef

# Module-level docling converter — loaded once; reused across calls.
# Weights load in ~100ms on first call; subsequent calls are fast.
_docling_converter: Any = None


def _get_docling_converter() -> Any:
    global _docling_converter
    if _docling_converter is not None:
        return _docling_converter
    from docling.document_converter import DocumentConverter, PdfFormatOption
    from docling.datamodel.pipeline_options import PdfPipelineOptions

    opt = PdfPipelineOptions()
    opt.do_ocr = False          # skip OCR (embedded text only)
    opt.do_table_structure = True  # extract table rows/cells
    _docling_converter = DocumentConverter(
        format_options={"pdf": PdfFormatOption(pipeline_options=opt)}
    )
    return _docling_converter


@dataclass
class Page:
    locator: str  # "p.3", "Sheet!R7", "text"
    text: str


@dataclass
class Document:
    name: str
    pages: list[Page] = field(default_factory=list)
    truncated: bool = False

    def full_text(self) -> str:
        return "\n".join(p.text for p in self.pages)

    def render_for_llm(self, max_chars: int = 400_000) -> str:
        """Text with explicit locator markers the model must cite from."""
        out, used = [], 0
        self.truncated = False
        for p in self.pages:
            chunk = f"[[{p.locator}]]\n{p.text}\n"
            used += len(chunk)
            if used > max_chars:
                out.append("[[TRUNCATED: document longer than context budget]]")
                self.truncated = True
                break
            out.append(chunk)
        return "".join(out)

    def _index(self) -> tuple[list[str], str]:
        """Normalised page texts, built once per document (cache invalidated if pages change)."""
        key = (len(self.pages), sum(len(p.text) for p in self.pages))
        if getattr(self, "_idx_key", None) != key:
            self._idx = [_squash(p.text) for p in self.pages]
            self._joined = "".join(self._idx)
            self._idx_key = key
        return self._idx, self._joined

    def find_quote(self, quote: str) -> str | None:
        """Return the locator of the page containing `quote` verbatim, else None.

        Matching ignores case, whitespace, hyphenation and punctuation
        differences only; wording must match. Paraphrases do not verify.
        """
        needle = _squash(quote)
        if len(needle) < 6:
            return None
        per_page, joined = self._index()
        for p, sq in zip(self.pages, per_page):
            if needle in sq:
                return p.locator
        # quote spanning a page break: report the page where it starts
        pos = joined.find(needle)
        if pos >= 0:
            off = 0
            for p, sq in zip(self.pages, per_page):
                off += len(sq)
                if pos < off:
                    return p.locator
        return None


def _squash(s: str) -> str:
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = re.sub(r"-\s*\n\s*", "", s)  # de-hyphenate line breaks
    return re.sub(r"[^0-9a-z]+", "", s.casefold())


def _load_pdf_pypdf(path: Path) -> list[Page]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    return [Page(f"p.{i}", (pg.extract_text() or "").strip()) for i, pg in enumerate(reader.pages, 1)]


def _load_pdf_docling(path: Path) -> list[Page]:
    """Layout-aware PDF loading: tables become Markdown tables; columns are read in order."""
    converter = _get_docling_converter()
    result = converter.convert(str(path))
    doc = result.document

    page_chunks: dict[int, list[str]] = defaultdict(list)
    for item, _ in doc.iterate_items():
        pno = item.prov[0].page_no if getattr(item, "prov", None) else 1
        if hasattr(item, "export_to_markdown"):
            chunk = item.export_to_markdown()
        elif hasattr(item, "text"):
            chunk = item.text
        else:
            continue
        if chunk and chunk.strip():
            page_chunks[pno].append(chunk.strip())

    pages = [Page(f"p.{pno}", "\n\n".join(chunks)) for pno, chunks in sorted(page_chunks.items())]
    return pages


def _load_pdf(path: Path) -> list[Page]:
    """Select PDF backend based on AMBER_PDF_BACKEND env var.

    pypdf  (default) — fast, text-only, always available
    docling          — layout-aware, tables as markdown; requires docling installed
    auto             — try docling if installed, fallback to pypdf
    """
    backend = os.getenv("AMBER_PDF_BACKEND", "pypdf").lower()

    if backend == "pypdf":
        return _load_pdf_pypdf(path)

    if backend in {"docling", "auto"}:
        try:
            pages = _load_pdf_docling(path)
            if any(p.text for p in pages):
                return pages
            if backend == "docling":
                raise ValueError(f"docling extracted no text from {path.name}")
            # auto: fall through to pypdf
        except ImportError:
            if backend == "docling":
                raise ImportError(
                    "AMBER_PDF_BACKEND=docling but docling is not installed. "
                    "Run: pip install 'amber-suite[ocr]'"
                ) from None
            # auto: use pypdf silently
        except Exception:  # noqa: BLE001
            if backend == "docling":
                raise
            # auto: fall through to pypdf

    return _load_pdf_pypdf(path)


def _load_xlsx(path: Path) -> list[Page]:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), data_only=True, read_only=True)
    pages: list[Page] = []
    for ws in wb.worksheets:
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            continue
        header = [str(c).strip() if c is not None else f"col{i}" for i, c in enumerate(rows[0], 1)]
        lines = [f"[[{ws.title}!R1]] " + " | ".join(header)]
        for r, row in enumerate(rows[1:], 2):
            if all(c is None for c in row):
                continue
            cells = [f"{h}={_fmt(c)}" for h, c in zip(header, row) if c is not None]
            lines.append(f"[[{ws.title}!R{r}]] " + " | ".join(cells))
        for ln in lines:
            m = re.match(r"\[\[(.+?)\]\] (.*)", ln)
            pages.append(Page(m.group(1), m.group(2)))
    return pages


def _load_csv(path: Path) -> list[Page]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows:
        return []
    header = rows[0]
    pages = [Page("R1", " | ".join(header))]
    for r, row in enumerate(rows[1:], 2):
        pages.append(Page(f"R{r}", " | ".join(f"{h}={c}" for h, c in zip(header, row) if c != "")))
    return pages


def _fmt(v) -> str:
    if hasattr(v, "date") and callable(v.date):
        return v.date().isoformat()
    return str(v)


def load_document(ref: DocRef | str | Path) -> Document:
    if isinstance(ref, (str, Path)):
        ref = DocRef(path=str(ref))
    if ref.text is not None:
        return Document(ref.name or "inline-text", [Page("text", ref.text)])
    if not ref.path:
        raise ValueError("DocRef needs `path` or `text`")
    path = Path(ref.path)
    if not path.exists():
        raise FileNotFoundError(f"Document not found: {path}")
    ext = path.suffix.lower()
    if ext == ".pdf":
        pages = _load_pdf(path)
    elif ext in {".xlsx", ".xlsm"}:
        pages = _load_xlsx(path)
    elif ext == ".csv":
        pages = _load_csv(path)
    elif ext in {".txt", ".md"}:
        pages = [Page("text", path.read_text(encoding="utf-8"))]
    else:
        raise ValueError(f"Unsupported document type: {ext}")
    doc = Document(ref.name or path.name, pages)
    if not doc.full_text().strip():
        raise ValueError(f"No extractable text in {path.name} (scanned PDF? OCR is out of scope)")
    return doc
