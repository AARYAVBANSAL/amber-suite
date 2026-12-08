"""Token, latency and cost accounting (thread-safe)."""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from .schemas import RunMeta


@dataclass
class Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0


@dataclass
class Span:
    """One LLM call with OTel GenAI attribute names."""
    phase: str
    "gen_ai.provider.name"
    provider: str
    "gen_ai.request.model"
    model: str
    start_ms: int
    end_ms: int
    "gen_ai.usage.input_tokens"
    input_tokens: int
    "gen_ai.usage.output_tokens"
    output_tokens: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "phase": self.phase,
            "gen_ai.provider.name": self.provider,
            "gen_ai.request.model": self.model,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "duration_ms": self.end_ms - self.start_ms,
            "gen_ai.usage.input_tokens": self.input_tokens,
            "gen_ai.usage.output_tokens": self.output_tokens,
        }


@dataclass
class Tracker:
    usage: Usage = field(default_factory=Usage)
    spans: list[Span] = field(default_factory=list)
    current_phase: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def add(
        self,
        input_tokens: int,
        output_tokens: int,
        cached: bool = False,
        provider: str = "",
        model: str = "",
        start_ms: int = 0,
        end_ms: int = 0,
    ) -> None:
        with self._lock:
            if cached:
                self.usage.cache_hits += 1
                return
            self.usage.calls += 1
            self.usage.input_tokens += input_tokens
            self.usage.output_tokens += output_tokens
            if start_ms or end_ms:
                self.spans.append(Span(
                    phase=self.current_phase,
                    provider=provider,
                    model=model,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                ))


def est_cost(input_tokens: int, output_tokens: int) -> float | None:
    """Cost from rates YOU set (USD per million tokens). We never guess prices."""
    pin, pout = os.getenv("AMBER_PRICE_IN_PER_MTOK"), os.getenv("AMBER_PRICE_OUT_PER_MTOK")
    if not pin or not pout:
        return None
    return round(input_tokens / 1e6 * float(pin) + output_tokens / 1e6 * float(pout), 5)


@contextmanager
def run_meta(specialist: str, backend_name: str, model: str, tracker: Tracker):
    """Yields a dict that is filled with a RunMeta on exit: meta = box['meta']."""
    box: dict = {}
    t0 = time.perf_counter()
    try:
        yield box
    finally:
        u = tracker.usage
        box["meta"] = RunMeta(
            specialist=specialist, backend=backend_name, model=model, llm_calls=u.calls,
            input_tokens=u.input_tokens, output_tokens=u.output_tokens, cache_hits=u.cache_hits,
            latency_s=round(time.perf_counter() - t0, 3), est_cost_usd=est_cost(u.input_tokens, u.output_tokens),
        )
