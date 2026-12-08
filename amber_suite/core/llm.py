"""Provider-agnostic structured-output LLM client.

Backends
  anthropic      Claude API (default). Structured output via forced tool use.
  openai_compat  Any OpenAI-compatible server (Ollama, vLLM, llama.cpp) for
                 fully private / offline deployment with open-weight models.
  scripted       Test double (see amber_suite.testing); never used in production.

Select with env vars: AMBER_LLM_BACKEND, AMBER_MODEL, AMBER_BASE_URL, AMBER_API_KEY.
Set AMBER_CACHE_DIR to cache identical calls on disk (free re-runs, repeatable demos).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .usage import Tracker

T = TypeVar("T", bound=BaseModel)

DEFAULT_ANTHROPIC_MODEL = "claude-sonnet-5-5"


class LLMError(RuntimeError):
    pass


class LLMBackend(ABC):
    name = "base"
    model = "none"

    def __init__(self, tracker: Tracker | None = None):
        self.tracker = tracker or Tracker()

    @abstractmethod
    def _call(self, system: str, user: str, schema: type[T], max_tokens: int) -> tuple[dict, int, int]:
        """Return (json_dict, input_tokens, output_tokens)."""

    def complete_json(self, *, system: str, user: str, schema: type[T], max_tokens: int = 8192) -> T:
        last_err: Exception | None = None
        prompt = user
        for attempt in range(3):
            try:
                t0 = int(time.time() * 1000)
                data, tin, tout = self._call(system, prompt, schema, max_tokens)
                t1 = int(time.time() * 1000)
                self.tracker.add(tin, tout, provider=self.name, model=self.model, start_ms=t0, end_ms=t1)
                return schema.model_validate(data)
            except ValidationError as e:  # model returned the wrong shape: show it the error once
                last_err = e
                prompt = user + f"\n\nYour previous reply failed schema validation:\n{str(e)[:1500]}\nReturn corrected JSON only."
            except (LLMError, OSError) as e:  # transient transport error
                last_err = e
                time.sleep(1.5 * (attempt + 1))
        raise LLMError(f"LLM call failed after retries: {last_err}")


class AnthropicBackend(LLMBackend):
    name = "anthropic"

    def __init__(self, model: str | None = None, tracker: Tracker | None = None):
        super().__init__(tracker)
        import anthropic

        self.model = model or os.getenv("AMBER_MODEL", DEFAULT_ANTHROPIC_MODEL)
        self.client = anthropic.Anthropic(max_retries=3)

    def _call(self, system, user, schema, max_tokens):
        tool = {
            "name": "return_result",
            "description": f"Return the structured result ({schema.__name__}).",
            "input_schema": schema.model_json_schema(),
        }
        try:
            resp = self.client.messages.create(
                model=self.model, max_tokens=max_tokens, system=system,
                tools=[tool], tool_choice={"type": "tool", "name": "return_result"},
                messages=[{"role": "user", "content": user}],
            )
        except Exception as e:  # SDK raises its own hierarchy; normalise
            raise LLMError(str(e)) from e
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use":
                return block.input, resp.usage.input_tokens, resp.usage.output_tokens
        raise LLMError("Model returned no structured result")

    def complete_vision_json(
        self,
        *,
        system: str,
        user: str,
        image_data: bytes,
        media_type: str = "image/jpeg",
        schema: type[T],
        max_tokens: int = 4096,
    ) -> T:
        """Extract structured data from an image using Claude Vision.

        The image is base64-encoded and sent as a multimodal message
        alongside the user prompt. Tool use forces a structured response.
        """
        import base64

        img_b64 = base64.standard_b64encode(image_data).decode()
        tool = {
            "name": "return_result",
            "description": f"Return the structured result ({schema.__name__}).",
            "input_schema": schema.model_json_schema(),
        }
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": img_b64}},
            {"type": "text", "text": user},
        ]
        t0 = int(time.time() * 1000)
        try:
            resp = self.client.messages.create(
                model=self.model, max_tokens=max_tokens, system=system,
                tools=[tool], tool_choice={"type": "tool", "name": "return_result"},
                messages=[{"role": "user", "content": content}],
            )
        except Exception as e:
            raise LLMError(str(e)) from e
        t1 = int(time.time() * 1000)
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use":
                self.tracker.add(resp.usage.input_tokens, resp.usage.output_tokens,
                                 provider=self.name, model=self.model, start_ms=t0, end_ms=t1)
                return schema.model_validate(block.input)
        raise LLMError("Model returned no structured result")


class OpenAICompatBackend(LLMBackend):
    name = "openai_compat"
    # Shared semaphore: limits concurrent in-flight requests (helps free-tier rate limits)
    _sem = threading.Semaphore(int(os.getenv("AMBER_CONCURRENCY", "3")))

    def __init__(self, model: str | None = None, base_url: str | None = None, tracker: Tracker | None = None):
        super().__init__(tracker)
        self.model = model or os.getenv("AMBER_MODEL", "")
        self.base_url = (base_url or os.getenv("AMBER_BASE_URL", "http://localhost:11434/v1")).rstrip("/")
        self.api_key = os.getenv("AMBER_API_KEY", "local")
        if not self.model:
            raise LLMError("Set AMBER_MODEL to the local model name (e.g. 'qwen2.5:32b-instruct')")

    def _call(self, system, user, schema, max_tokens):
        import httpx

        schema_json = schema.model_json_schema()
        sys_content = system + "\nReply with ONE JSON object only, matching this JSON Schema:\n" + json.dumps(schema_json)
        messages = [{"role": "system", "content": sys_content}, {"role": "user", "content": user}]
        body = {
            "model": self.model, "max_tokens": max_tokens, "temperature": 0,
            "messages": messages,
            "response_format": {"type": "json_schema", "json_schema": {"name": schema.__name__, "schema": schema_json}},
        }
        headers = {"Authorization": f"Bearer {self.api_key}"}
        url = f"{self.base_url}/chat/completions"
        with self._sem:
            for attempt in range(6):
                try:
                    r = httpx.post(url, json=body, timeout=600, headers=headers)
                    if r.status_code == 429:
                        wait = min(60, 4 * (2 ** attempt))  # 4, 8, 16, 32, 60, 60
                        time.sleep(wait)
                        continue
                    # fall back to json_object if the server doesn't support json_schema structured output
                    if r.status_code in (400, 422):
                        body2 = {**body, "response_format": {"type": "json_object"}}
                        r = httpx.post(url, json=body2, timeout=600, headers=headers)
                    r.raise_for_status()
                    j = r.json()
                    text = j["choices"][0]["message"]["content"]
                    usage = j.get("usage", {})
                    return _extract_json(text), usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
                except LLMError:
                    raise
                except Exception as e:
                    raise LLMError(str(e)) from e
        raise LLMError("Rate-limit retries exhausted after 6 attempts")


class GeminiBackend(LLMBackend):
    """Native Gemini backend via google-genai SDK.

    Uses response_json_schema for structured output — no prompt-engineering
    needed to coerce JSON.  Retries automatically on 429 rate-limit errors.

    Set AMBER_API_KEY to your Google AI Studio key (AQ.* or AIza* both work).
    Set AMBER_MODEL to the Gemini model name (default: gemini-2.0-flash).
    """

    name = "gemini"
    _DEFAULT_MODEL = "gemini-2.0-flash"
    _MAX_RETRIES = 5

    def __init__(self, model: str | None = None, api_key: str | None = None,
                 tracker: Tracker | None = None):
        super().__init__(tracker)
        try:
            import google.genai as _genai
            from google.genai import types as _gtypes
        except ImportError as e:
            raise LLMError("google-genai is not installed; run: pip install google-genai") from e
        self._genai = _genai
        self._gtypes = _gtypes
        key = api_key or os.getenv("AMBER_API_KEY", "")
        if not key:
            raise LLMError("Set AMBER_API_KEY to your Google AI Studio key")
        # AQ. and ya29. are OAuth2 access tokens, not API keys; wrap as credentials
        if key.startswith(("ya29.", "AQ.")):
            try:
                import google.oauth2.credentials as _gc
                self._client = _genai.Client(credentials=_gc.Credentials(token=key))
            except ImportError:
                self._client = _genai.Client(api_key=key)
        else:
            self._client = _genai.Client(api_key=key)
        self.model = model or os.getenv("AMBER_MODEL", self._DEFAULT_MODEL)

    def _call(self, system: str, user: str, schema: type, max_tokens: int) -> tuple[dict, int, int]:
        # Not used — complete_json is overridden to own all retry logic.
        raise NotImplementedError  # pragma: no cover

    def complete_json(self, *, system: str, user: str, schema: type[T],
                      max_tokens: int = 8192) -> T:
        """Structured-output call with Gemini-native retry on 429 / quota errors."""
        import time
        from pydantic import ValidationError

        prompt = f"{system}\n\n{user}"
        cfg = self._gtypes.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema=schema.model_json_schema(),
            max_output_tokens=max_tokens,
            temperature=0.0,
        )
        last_err: Exception | None = None
        for attempt in range(self._MAX_RETRIES):
            try:
                t0 = int(time.time() * 1000)
                resp = self._client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=cfg,
                )
                t1 = int(time.time() * 1000)
                text = resp.text
                usage = resp.usage_metadata
                tin = getattr(usage, "prompt_token_count", 0) or 0
                tout = getattr(usage, "candidates_token_count", 0) or 0
                self.tracker.add(tin, tout, provider=self.name, model=self.model,
                                 start_ms=t0, end_ms=t1)
                data = _extract_json(text)
                try:
                    return schema.model_validate(data)
                except ValidationError as e:
                    # Malformed schema output — not a rate-limit; raise immediately
                    raise LLMError(f"Schema validation failed: {e}") from e
            except LLMError:
                raise  # already classified; propagate without retry
            except Exception as e:
                msg = str(e)
                if "429" in msg or "resource_exhausted" in msg.lower() or "quota" in msg.lower() or "rate limit" in msg.lower():
                    time.sleep(2 ** attempt)
                    last_err = e
                    continue
                raise LLMError(msg) from e
        raise LLMError(f"Gemini rate-limit retries exhausted: {last_err}")


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if not m:
            raise LLMError("No JSON object in model output")
        return json.loads(m.group(0))


class CachingBackend(LLMBackend):
    """Disk cache around any backend: identical calls are free and repeatable."""

    def __init__(self, inner: LLMBackend, cache_dir: str | Path):
        super().__init__(inner.tracker)
        self.inner, self.dir = inner, Path(cache_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.name, self.model = inner.name, inner.model

    def _call(self, system, user, schema, max_tokens):  # pragma: no cover - unused, complete_json overridden
        raise NotImplementedError

    def complete_json(self, *, system, user, schema, max_tokens=8192):
        key = hashlib.sha256(json.dumps([self.inner.name, self.inner.model, system, user, schema.model_json_schema()], sort_keys=True).encode()).hexdigest()
        f = self.dir / f"{key}.json"
        if f.exists():
            self.tracker.add(0, 0, cached=True)
            return schema.model_validate(json.loads(f.read_text()))
        out = self.inner.complete_json(system=system, user=user, schema=schema, max_tokens=max_tokens)
        f.write_text(out.model_dump_json())
        return out


def get_backend(tracker: Tracker | None = None) -> LLMBackend:
    tracker = tracker or Tracker()
    kind = os.getenv("AMBER_LLM_BACKEND", "anthropic").lower()
    if kind == "anthropic":
        be: LLMBackend = AnthropicBackend(tracker=tracker)
    elif kind in {"openai_compat", "local"}:
        be = OpenAICompatBackend(tracker=tracker)
    elif kind == "gemini":
        be = GeminiBackend(tracker=tracker)
    elif kind == "oracle" and os.getenv("AMBER_ALLOW_TEST_BACKENDS") == "1":  # tests/CI only
        from ..testing import OracleLLM

        be = OracleLLM(os.environ["AMBER_ORACLE_TRUTH"])
        be.tracker = tracker
    else:
        raise LLMError(f"Unknown AMBER_LLM_BACKEND '{kind}'")
    cache = os.getenv("AMBER_CACHE_DIR")
    return CachingBackend(be, cache) if cache else be
