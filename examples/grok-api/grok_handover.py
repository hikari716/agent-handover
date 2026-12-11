#!/usr/bin/env python3
"""Write an agent-handover note with Grok (xAI API) summarizing the session.

Grok reads a raw session transcript and returns a short handover: what was
done (Layer-1 session note) and where things stand (Layer-2 current state).
agent-handover then writes both into ``memory/`` with a checkpointed engine,
so the next session -- Grok Build, Codex, Claude Code, anything -- resumes
from ``memory/layer2/current-state.md``.

The xAI API is OpenAI-compatible (``POST /v1/chat/completions``), so this
script needs only the standard library -- no SDK, no extra dependency.

    export XAI_API_KEY=...            # your key; never commit it
    python examples/grok-api/grok_handover.py session.log

Environment:
    XAI_API_KEY   required. Read from the environment only; never printed.
    XAI_MODEL     optional model id (default: ``grok-4``).
    XAI_BASE_URL  optional (default: ``https://api.x.ai/v1``). Must be https on
                  an ``x.ai`` host, so the key is only ever sent to xAI.
    AH_PUSH       ``1`` to publish ``memory/`` via git (default ``0``: local).
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit
from typing import Callable

from agent_handover.adapters.grok import build_grok_handover_engine

DEFAULT_BASE_URL = "https://api.x.ai/v1"
DEFAULT_MODEL = "grok-4"
API_KEY_ENV = "XAI_API_KEY"
MAX_TRANSCRIPT_CHARS = 20_000
REDACTED = "[redacted]"

SYSTEM_PROMPT = (
    "You write handover notes for AI coding agents. Read the session "
    "transcript and reply with JSON only: "
    '{"session_note": "<1-3 sentences: what was done>", '
    '"current_state": "<1-3 sentences: where things stand and the next step>"}'
)

# A transport takes (url, headers, body_bytes) and returns the response body.
Transport = Callable[[str, dict, bytes], bytes]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse every redirect so the Authorization header never leaves the API host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"refusing redirect to {newurl}", headers, fp)


def _urllib_transport(url: str, headers: dict, body: bytes) -> bytes:
    if not url.startswith("https://"):
        raise ValueError("XAI_BASE_URL must use https")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect)
    with opener.open(req, timeout=60) as resp:  # noqa: S310 (https only, no redirects)
        return resp.read()


def _checked_base_url(url: str) -> str:
    """Allow only https URLs on an x.ai host: the API key must never go elsewhere."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not (host == "x.ai" or host.endswith(".x.ai")):
        raise ValueError("XAI_BASE_URL must be an https URL on an x.ai host")
    return url.rstrip("/")


def build_request(transcript: str, *, model: str = DEFAULT_MODEL) -> dict:
    """Return the chat-completions payload sent to Grok (tail-trimmed transcript)."""
    return {
        "model": model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": transcript[-MAX_TRANSCRIPT_CHARS:]},
        ],
    }


def parse_reply(raw: bytes) -> tuple[str, str]:
    """Extract (session_note, current_state) from a chat-completions response."""
    content = json.loads(raw)["choices"][0]["message"]["content"].strip()
    if content.startswith("```"):  # tolerate a fenced ```json block
        content = content.strip("`").removeprefix("json").strip()
    data = json.loads(content)
    note = str(data.get("session_note", "")).strip()
    state = str(data.get("current_state", "")).strip()
    if not note or not state:
        raise ValueError("Grok reply is missing session_note or current_state")
    return note, state


def summarize_with_grok(
    transcript: str,
    *,
    api_key: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    transport: Transport = _urllib_transport,
) -> tuple[str, str]:
    """Ask Grok for a handover summary. The key comes from XAI_API_KEY by default."""
    key = api_key if api_key is not None else os.environ.get(API_KEY_ENV, "")
    if not key:
        raise RuntimeError(f"{API_KEY_ENV} is not set")
    url = _checked_base_url(base_url or os.environ.get("XAI_BASE_URL") or DEFAULT_BASE_URL)
    transcript = transcript.replace(key, REDACTED)  # never echo the key into the prompt
    payload = build_request(transcript, model=model or os.environ.get("XAI_MODEL") or DEFAULT_MODEL)
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    raw = transport(url + "/chat/completions", headers, json.dumps(payload).encode("utf-8"))
    note, state = parse_reply(raw)
    return note.replace(key, REDACTED), state.replace(key, REDACTED)  # nor into memory/


def run_handover(
    transcript: str,
    *,
    memory_dir: Path | str = "memory",
    checkpoint: Path | str = ".agent-handover/checkpoint.json",
    push: bool = False,
    transport: Transport = _urllib_transport,
) -> list[str]:
    """Summarize with Grok, then write memory/ through the checkpointed engine."""
    note, state = summarize_with_grok(transcript, transport=transport)
    engine = build_grok_handover_engine(
        session_note=note,
        current_state=state,
        memory_dir=memory_dir,
        tag="grok-api",
        push=push,
        checkpoint=checkpoint,
    )
    return engine.run()


def main(argv: list[str] | None = None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print("usage: grok_handover.py <transcript-file|->", file=sys.stderr)
        return 2
    transcript = sys.stdin.read() if argv[0] == "-" else Path(argv[0]).read_text(encoding="utf-8")
    executed = run_handover(transcript, push=os.environ.get("AH_PUSH", "0") == "1")
    print("handover steps executed:", ", ".join(executed) or "(none)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
