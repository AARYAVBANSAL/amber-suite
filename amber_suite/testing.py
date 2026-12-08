"""Test doubles. NOT used by the product at runtime.

OracleLLM answers extraction prompts from a ground-truth file. It lets us test all the
deterministic logic (verification, leveling arithmetic, unit comparison, ranking,
hand-off rules) without network access, and lets tests inject hallucinations to prove
the guards catch them.
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Callable

from .core.docs import _squash
from .core.llm import LLMBackend
from .core.usage import Tracker
from .specialists import bid_leveling as bl
from .specialists import compliance as cp


class OracleLLM(LLMBackend):
    name, model = "oracle", "oracle-ground-truth"

    def __init__(self, truth_path: str | Path, mutate: Callable[[str, dict], dict] | None = None):
        super().__init__(Tracker())
        self.truth = json.loads(Path(truth_path).read_text())
        self.mutate = mutate
        self.calls: list[str] = []

    def _call(self, system, user, schema, max_tokens):  # pragma: no cover
        raise NotImplementedError

    def complete_json(self, *, system, user, schema, max_tokens=8192):
        self.calls.append(schema.__name__)
        self.tracker.add(len(user) // 4, 200)
        if schema is bl.BidExtraction:
            data = next(copy.deepcopy(b) for b in self.truth["bids"].values() if b["vendor_name"].split()[0] in user)
            if self.mutate:
                data = self.mutate("bid", data)
            return schema.model_validate(data)
        if schema is cp.SpecExtraction:
            sq = _squash(user)
            reqs = [copy.deepcopy(r) for r in self.truth["spec_requirements"] if _squash(r["quote"]) in sq]
            data = {"requirements": reqs}
            if self.mutate:
                data = self.mutate("spec", data)
            return schema.model_validate(data)
        if schema is cp.SubmittalExtraction:
            marker = next(v for v in self.truth["submittal_claims"].values() if v["vendor_marker"] in user)
            claims = []
            for m in re.finditer(r"id=(R\d+) kind=\S+ attribute=(\S+)", user):
                c = copy.deepcopy(marker["claims"].get(m.group(2), {"found": False}))
                c["req_id"] = m.group(1)
                claims.append(c)
            data = {"claims": claims}
            if self.mutate:
                data = self.mutate("submittal", data)
            return schema.model_validate(data)
        raise AssertionError(f"OracleLLM has no answer for {schema.__name__}")
