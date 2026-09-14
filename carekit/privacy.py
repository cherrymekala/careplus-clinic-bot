"""PII handling for a clinic.

This project handles patient name, phone number, and the medical speciality
they are booking — which together is health data. That is the most sensitive
category there is, and it changes what you are allowed to do with logs.

Three controls:
  redact()       scrub before anything crosses a trust boundary — a log line,
                 an external model call, a trace exported to a vendor
  audit()        an append-only record of WHAT happened without the content,
                 so an incident can be reconstructed without storing PII twice
  minimise()     strip a conversation down to what the model actually needs

Honest limitation, and say it in an interview: regex catches structured
identifiers and misses free-text names and addresses. It is a floor, not a
ceiling — pair it with an NER model and treat it as defence in depth, never as
the single control.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("carekit.privacy")

PATTERNS = {
    # Indian mobile, international, and generic 10-15 digit runs
    "PHONE": re.compile(r"(?:\+?\d{1,3}[\s-]?)?\b\d{10}\b|\+\d{1,3}[\s-]?\d[\d\s-]{7,}\d\b"),
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
    "AADHAAR": re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"),
    "DOB": re.compile(r"\b(?:0?[1-9]|[12]\d|3[01])[/-](?:0?[1-9]|1[0-2])[/-](?:19|20)\d{2}\b"),
}


def redact(text: str) -> tuple[str, dict[str, int]]:
    counts: dict[str, int] = {}
    for label, pat in PATTERNS.items():
        text, n = pat.subn(f"[{label}]", text)
        if n:
            counts[label] = n
    return text, counts


def redact_state(state: dict) -> dict:
    """A copy of the conversation state safe to log or export."""
    safe = dict(state)
    if safe.get("customer_phone"):
        safe["customer_phone"] = "[PHONE]"
    if safe.get("customer_name"):
        safe["customer_name"] = "[NAME]"
    safe["messages"] = [{**m, "content": redact(m.get("content", ""))[0]}
                        for m in state.get("messages", [])]
    return safe


def minimise(messages: list[dict], k: int = 4) -> list[dict]:
    """Send the model the last k turns, redacted. It does not need the phone
    number to decide which stage comes next — and data it never sees cannot
    leak from the model provider."""
    return [{**m, "content": redact(m.get("content", ""))[0]} for m in messages[-k:]]


AUDIT_PATH = Path(__file__).resolve().parent.parent / "data" / "audit.log"


def audit(event: str, *, thread_id: str, stage: str | None = None, **fields) -> None:
    """Append-only, structured, and deliberately content-free.

    Records that a booking was confirmed for a thread — not who, or for what.
    The booking row already holds the identity; duplicating it into a log file
    is extra copies of health data with no extra control around them.
    """
    record = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "event": event,
        "thread_id": thread_id,
        "stage": stage,
        **{k: v for k, v in fields.items() if k not in ("customer_name", "customer_phone")},
    }
    try:
        AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        with AUDIT_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except OSError as exc:                      # never let logging break a booking
        log.warning("audit write failed: %s", exc)
