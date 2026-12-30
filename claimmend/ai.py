"""Local model calls only (design decision D4): one provider, one router, every call recorded.

There is no cloud provider in this code base. Health data is read by an open-weight model running
on the clinic's own machine through Ollama. Every call asks for JSON matching a schema, has a compute
cap, and is written to `model_calls` and the audit log with its prompt hash (never the prompt itself).
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from sqlalchemy.orm import Session

from claimmend import audit
from claimmend.models import ModelCall


@dataclass
class ModelRequest:
    purpose: str  # read_note | draft_message
    system: str
    prompt: str
    schema: dict[str, Any]
    max_tokens: int = 2000


@dataclass
class ModelResult:
    data: dict[str, Any]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0


class ModelError(RuntimeError):
    """The model could not produce a usable answer. Callers fall back to rules and a person."""


class ModelProvider(Protocol):
    name: str

    def generate_json(self, request: ModelRequest, model: str) -> ModelResult: ...


def parse_json(text: str) -> dict[str, Any]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ModelError(f"model returned invalid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ModelError("model returned JSON that is not an object")
    return data


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, timeout_seconds: float) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=timeout_seconds)

    def generate_json(self, request: ModelRequest, model: str) -> ModelResult:
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.prompt},
            ],
            "format": request.schema,  # Ollama constrains decoding to this JSON schema
            "stream": False,
            "think": False,
            "options": {"temperature": 0, "num_predict": request.max_tokens},
        }
        started = time.monotonic()
        try:
            response = self._client.post("/api/chat", json=body)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise ModelError(f"local model call failed: {exc}") from exc
        payload = response.json()
        if payload.get("done_reason") == "length":
            raise ModelError("model answer cut off at the token limit")
        return ModelResult(
            data=parse_json(payload["message"]["content"]),
            model=model,
            input_tokens=int(payload.get("prompt_eval_count", 0)),
            output_tokens=int(payload.get("eval_count", 0)),
            latency_ms=int((time.monotonic() - started) * 1000),
        )


@dataclass
class ModelRouter:
    """Records every call. With `session=None` (offline evals) calls are kept in `calls`."""

    provider: ModelProvider
    model: str
    session: Session | None = None
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    calls: list[ModelCall] = field(default_factory=list)

    def generate(self, request: ModelRequest) -> ModelResult:
        digest = hashlib.sha256(
            json.dumps([request.system, request.prompt, request.schema], sort_keys=True).encode()
        ).hexdigest()
        call = ModelCall(purpose=request.purpose, model=self.model, prompt_sha256=digest, created_at=self.now)
        started = time.monotonic()
        try:
            result = self.provider.generate_json(request, self.model)
        except ModelError as exc:
            call.ok, call.error = False, str(exc)[:500]
            call.latency_ms = int((time.monotonic() - started) * 1000)  # time spent before failing
            self._record(call)
            raise
        call.ok = True  # set here too: the column default applies only when the call is stored
        call.input_tokens, call.output_tokens = result.input_tokens, result.output_tokens
        call.latency_ms = result.latency_ms
        self._record(call)
        return result

    def _record(self, call: ModelCall) -> None:
        self.calls.append(call)
        if self.session is None:
            return
        self.session.add(call)
        self.session.flush()
        audit.record(
            self.session,
            actor="model",
            event="model_call",
            entity="model_call",
            entity_id=call.id,
            data={
                "purpose": call.purpose,
                "model": call.model,
                "input_tokens": call.input_tokens,
                "output_tokens": call.output_tokens,
                "latency_ms": call.latency_ms,
                "prompt_sha256": call.prompt_sha256,
                "ok": call.ok,
                "error": call.error,
            },
            now=self.now,
        )
