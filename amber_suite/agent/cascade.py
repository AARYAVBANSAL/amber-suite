"""Model cascade: run a task with a fast model; re-run with a full model only when needed.

The cascade avoids paying the cost of a large model when a small one is
sufficient, and avoids the hallucination risk of a small model when the task is
complex.  Confidence is the signal: if the fast model returns high confidence,
we trust it; if it returns low confidence (or signals uncertainty), we re-run
with the full model.

Usage
-----
    from amber_suite.agent.cascade import ModelCascade

    cascade = ModelCascade(threshold=0.70)

    fast_llm = get_backend(tracker, model="claude-haiku-4-5-20251001")
    full_llm = get_backend(tracker, model="claude-sonnet-4-6")

    result = cascade.run(
        bid_leveling.run,
        fast_llm=fast_llm,
        full_llm=full_llm,
        inp=BidLevelingInput(...),
        confidence_fn=lambda env: env.confidence,
    )

    print(f"Used {result.model_tier} model, confidence={result.confidence:.0%}")
    if result.upgraded:
        print("Fast model was not confident enough — re-ran with full model.")

Design
------
- The function MUST accept ``llm`` as a keyword argument.
- ``confidence_fn`` extracts a 0–1 float from the result.
- If the fast-model run raises an exception, the cascade falls back to the full
  model automatically (never surfaces the error from the fast run).
- The cascade records which tier was used and both confidence scores so callers
  can log them for calibration.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Literal, TypeVar

T = TypeVar("T")


@dataclass
class CascadeResult:
    """The output of a cascaded model call."""
    result: Any
    model_tier: Literal["fast", "full"]
    confidence: float
    fast_confidence: float | None
    upgraded: bool


class ModelCascade:
    """Run a task with a cheap model first; escalate to the full model if needed.

    Parameters
    ----------
    threshold:
        Minimum confidence from the fast model to accept its result.  Below
        this, the full model is called.
    fast_model:
        Model identifier string for the cheap/fast tier.
    full_model:
        Model identifier string for the capable/full tier.
    """

    DEFAULT_FAST = "claude-haiku-4-5-20251001"
    DEFAULT_FULL = "claude-sonnet-4-6"

    def __init__(
        self,
        threshold: float = 0.70,
        fast_model: str = DEFAULT_FAST,
        full_model: str = DEFAULT_FULL,
    ) -> None:
        self.threshold = threshold
        self.fast_model = fast_model
        self.full_model = full_model

    def run(
        self,
        fn: Callable[..., T],
        *,
        fast_llm: Any,
        full_llm: Any,
        confidence_fn: Callable[[T], float] = lambda r: 0.5,
        **kwargs: Any,
    ) -> CascadeResult:
        """Call ``fn`` with the fast LLM; upgrade to full if confidence is low.

        Parameters
        ----------
        fn:
            The specialist run function.  Must accept ``llm`` as a keyword arg.
        fast_llm:
            LLMBackend instance configured for the fast/cheap model.
        full_llm:
            LLMBackend instance configured for the full/capable model.
        confidence_fn:
            Callable that extracts a confidence float (0–1) from ``fn``'s result.
        **kwargs:
            All other keyword arguments passed through to ``fn``.
        """
        fast_confidence: float | None = None
        fast_error: Exception | None = None

        try:
            fast_result = fn(llm=fast_llm, **kwargs)
            fast_confidence = confidence_fn(fast_result)
        except Exception as exc:  # noqa: BLE001
            fast_error = exc

        if fast_error is None and fast_confidence is not None and fast_confidence >= self.threshold:
            return CascadeResult(
                result=fast_result,
                model_tier="fast",
                confidence=fast_confidence,
                fast_confidence=fast_confidence,
                upgraded=False,
            )

        full_result = fn(llm=full_llm, **kwargs)
        full_confidence = confidence_fn(full_result)

        return CascadeResult(
            result=full_result,
            model_tier="full",
            confidence=full_confidence,
            fast_confidence=fast_confidence,
            upgraded=True,
        )

    # ------------------------------------------------------------------
    # Factory helpers
    # ------------------------------------------------------------------

    @classmethod
    def default(cls, threshold: float = 0.70) -> "ModelCascade":
        """Return a cascade with default Haiku → Sonnet tier configuration."""
        return cls(
            threshold=threshold,
            fast_model=cls.DEFAULT_FAST,
            full_model=cls.DEFAULT_FULL,
        )

    def describe(self) -> str:
        """Human-readable description of this cascade configuration."""
        return (
            f"ModelCascade(threshold={self.threshold:.0%}, "
            f"fast={self.fast_model}, full={self.full_model})"
        )
