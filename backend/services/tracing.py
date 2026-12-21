"""Trace log for building evals.

Every model call and every decision between calls is written as one JSON line to
traces/<run_id>/events.jsonl. Images sent to the model are saved once under
traces/<run_id>/images/<sha256>.png and referenced by path and hash, so the log
stays small and any call can be replayed.

Context (run, assignment, submission, student, question) is carried in context
variables: set it with trace_context(...) and every event inside picks it up.
Scripts set run_id to name a run; the app falls back to TRACE_RUN_ID or
"app-YYYYMMDD".

Tracing is on when settings.trace_dir is non-empty. A failure to write a trace
never breaks grading.
"""
import base64
import contextlib
import contextvars
import copy
import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

from backend.config import settings

logger = logging.getLogger(__name__)

# USD per million tokens: (input, output). Cache writes bill at 1.25x input and
# cache reads at 0.10x input. From FINDINGS.md (2026-11); update when prices change.
PRICES_PER_MTOK = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.10

_CONTEXT_FIELDS = ("run_id", "assignment_id", "submission_id", "student_name", "question_key")
_context: contextvars.ContextVar[dict] = contextvars.ContextVar("trace_context", default={})
_write_lock = threading.Lock()


def enabled() -> bool:
    return bool(settings.trace_dir)


@contextlib.contextmanager
def trace_context(**fields):
    """Add fields (run_id, assignment_id, submission_id, ...) to every event inside."""
    unknown = set(fields) - set(_CONTEXT_FIELDS)
    if unknown:
        raise ValueError(f"Unknown trace context fields: {sorted(unknown)}")
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def current_run_id() -> str:
    return (_context.get().get("run_id")
            or os.environ.get("TRACE_RUN_ID")
            or f"app-{datetime.now():%Y%m%d}")


def _run_dir() -> str:
    path = os.path.join(settings.trace_dir, current_run_id())
    os.makedirs(os.path.join(path, "images"), exist_ok=True)
    return path


def prompt_hash(*parts: str) -> str:
    """Short hash of a prompt template, to tell prompt versions apart across runs."""
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:12]


def record(event: str, **data) -> None:
    """Write one event line with the current context."""
    if not enabled():
        return
    ctx = _context.get()
    line = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "run_id": current_run_id(),
        **{k: ctx[k] for k in _CONTEXT_FIELDS if k in ctx and k != "run_id"},
        "event": event,
        **data,
    }
    try:
        path = os.path.join(_run_dir(), "events.jsonl")
        text = json.dumps(line, ensure_ascii=False, default=str)
        with _write_lock, open(path, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except Exception:
        logger.exception("Could not write trace event %s", event)


def _save_image(block: dict) -> dict:
    """Save an image block's bytes once; return a reference to put in the trace."""
    source = block.get("source", {})
    if source.get("type") != "base64":
        return {"type": "image", "source": source}
    raw = base64.standard_b64decode(source["data"])
    digest = hashlib.sha256(raw).hexdigest()
    ext = source.get("media_type", "image/png").split("/")[-1]
    rel = os.path.join("images", f"{digest}.{ext}")
    try:
        full = os.path.join(_run_dir(), rel)
        if not os.path.exists(full):
            with open(full, "wb") as f:
                f.write(raw)
    except Exception:
        logger.exception("Could not save trace image")
    return {"type": "image", "sha256": digest, "path": rel, "bytes": len(raw),
            "media_type": source.get("media_type")}


def _request_for_trace(kwargs: dict) -> dict:
    """The request as sent, with image data swapped for saved-file references."""
    request = copy.deepcopy(kwargs)
    for message in request.get("messages", []):
        content = message.get("content")
        if isinstance(content, list):
            message["content"] = [_save_image(b) if b.get("type") == "image" else b
                                  for b in content]
    return request


def _usage(response) -> dict:
    u = getattr(response, "usage", None)
    if u is None:
        return {}
    return {
        "input_tokens": getattr(u, "input_tokens", 0) or 0,
        "output_tokens": getattr(u, "output_tokens", 0) or 0,
        "cache_creation_input_tokens": getattr(u, "cache_creation_input_tokens", 0) or 0,
        "cache_read_input_tokens": getattr(u, "cache_read_input_tokens", 0) or 0,
    }


def estimate_cost(model: str, usage: dict) -> float | None:
    prices = PRICES_PER_MTOK.get(model)
    if not prices or not usage:
        return None
    price_in, price_out = prices
    cost = (usage["input_tokens"] * price_in
            + usage["cache_creation_input_tokens"] * price_in * CACHE_WRITE_MULTIPLIER
            + usage["cache_read_input_tokens"] * price_in * CACHE_READ_MULTIPLIER
            + usage["output_tokens"] * price_out) / 1_000_000
    return round(cost, 6)


def _content_for_trace(response) -> list[dict]:
    blocks = []
    for b in getattr(response, "content", []) or []:
        if b.type == "text":
            blocks.append({"type": "text", "text": b.text})
        elif b.type == "thinking":
            blocks.append({"type": "thinking", "thinking": getattr(b, "thinking", "")})
        else:
            blocks.append({"type": b.type})
    return blocks


def traced_create(client, stage: str, prompt_version: str | None = None, **kwargs):
    """client.messages.create(**kwargs), with the request and response traced.

    stage names the step: parse, parse_text_fallback, ocr, grade, grade_escalated,
    grade_diagram. Exceptions are traced and re-raised.
    """
    if not enabled():
        return client.messages.create(**kwargs)

    request = _request_for_trace(kwargs)
    start = time.monotonic()
    try:
        response = client.messages.create(**kwargs)
    except Exception as e:
        record("llm_call", stage=stage, model=kwargs.get("model"), prompt_version=prompt_version,
               request=request, error=f"{type(e).__name__}: {e}",
               latency_s=round(time.monotonic() - start, 3))
        raise

    usage = _usage(response)
    record(
        "llm_call",
        stage=stage,
        model=kwargs.get("model"),
        effort=(kwargs.get("output_config") or {}).get("effort"),
        prompt_version=prompt_version,
        request=request,
        response={
            "id": getattr(response, "id", None),
            "model": getattr(response, "model", None),
            "stop_reason": getattr(response, "stop_reason", None),
            "content": _content_for_trace(response),
        },
        usage=usage,
        cost_usd=estimate_cost(kwargs.get("model"), usage),
        latency_s=round(time.monotonic() - start, 3),
    )
    return response
