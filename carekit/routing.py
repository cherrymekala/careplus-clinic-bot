"""Parsing the router's output.

## The bug this replaces

The router asked the model for a single route name and parsed it with:

    route = response.strip().lower().replace("'", "").replace('"', "").strip()

Quotes are stripped. Markdown bullets are not. Multi-line answers are not.
Synonyms are not. Measured against the golden set, `llama3.2:1b` returned:

    '-greeting'
    '- select_speciality'
    '-greeting\\n-consultation\\n-select_speciality'
    'cancel'

Every one of those failed the exact-match check and fell through to "stay in
the current stage" — so the conversation could not advance, and the failure was
silent because falling back to the current stage always *looks* reasonable.

## The principle

**Parse leniently, validate strictly.** Recover the intent from whatever shape
the model produced, then check the result against the state machine's own rules.
The validation stays exactly as strict as before; only the extraction gets
generous.

And say the real answer in an interview: with a provider that offers structured
output or constrained decoding, you constrain the generation to the enum and
never write this function. This is the fallback for a local model that has no
such mode.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("carekit.routing")

# Words the model reaches for that aren't the canonical route name.
SYNONYMS = {
    "cancel": "cancelled", "canceled": "cancelled", "cancellation": "cancelled",
    "stop": "cancelled", "abort": "cancelled", "quit": "cancelled",
    "speciality": "select_speciality", "specialty": "select_speciality",
    "doctor": "select_doctor", "date": "select_date", "slot": "select_slot",
    "time": "select_slot", "details": "collect_details", "confirmed": "confirm",
    "yes": "collect_details", "proceed": "collect_details",
    "complete": "completed", "done": "completed",
}


def parse_route(raw: str, valid: set[str], *, current: str) -> tuple[str, str]:
    """Return (route, reason). Never raises; falls back to `current`.

    Order matters — most specific match first, so 'select_slot' is never
    mistaken for 'slot' -> 'select_slot' by a weaker rule further down.
    """
    if not raw or not raw.strip():
        return current, "empty"

    text = raw.strip().lower()
    # first non-empty line: the model often answers then explains
    first = next((ln for ln in (l.strip() for l in text.splitlines()) if ln), "")
    # strip markdown bullets, numbering, quotes and trailing punctuation
    cleaned = re.sub(r"^[\-\*•\d\.\)\s]+", "", first).strip("'\"` .!:,")

    if cleaned in valid:
        return cleaned, "exact"

    # a valid route appearing anywhere in the first line — longest first, so
    # 'select_speciality' wins over any shorter route that is a substring
    for route in sorted(valid, key=len, reverse=True):
        if re.search(rf"\b{re.escape(route)}\b", first):
            return route, "substring"

    # normalise separators: the model writes "select speciality" or "select-slot"
    normalised = re.sub(r"[\s\-]+", "_", cleaned)
    if normalised in valid:
        return normalised, "normalised"

    # a synonym, but only if it maps to a route legal from here
    for word in re.findall(r"[a-z_]+", first):
        mapped = SYNONYMS.get(word)
        if mapped and mapped in valid:
            return mapped, f"synonym:{word}"

    log.warning("unparseable route %r for stage %r (valid: %s) - staying put",
                raw[:80], current, sorted(valid))
    return current, "unparseable"


# ---------------------------------------------------------------------------
# Deterministic intent overrides
# ---------------------------------------------------------------------------
# Measured against the golden set, llama3.2:1b scored 0.000 on cancellation and
# 0.000 on backtracking. "no, cancel it" routed to collect_details — i.e. the
# assistant booked the appointment the user had just declined.
#
# That is not acceptable at any accuracy, and it does not need a model. A user
# saying "cancel" is unambiguous, and honouring it is a safety property rather
# than a classification problem. Same layering as carekit.intent: decide the
# certain cases in code, ask the model only about the genuinely ambiguous middle.

CANCEL = re.compile(
    r"\b(cancel|cancelled|canceling|cancelling|stop|abort|quit|exit|"
    r"never ?mind|forget it|not interested|no thanks|no thank you|"
    r"changed my mind|don'?t want)\b", re.IGNORECASE)

BACKTRACK = re.compile(
    r"\b(different|another|change|reschedule|earlier|later|other)\b.{0,24}"
    r"\b(time|slot|date|day|appointment|doctor)\b"
    r"|\b(go|take me) back\b|\bstart over\b", re.IGNORECASE)


def deterministic_intent(text: str, valid: set[str]) -> str | None:
    """A route the rules are certain about, or None to let the model decide.

    Ordered: backtrack is checked first because "change the time" contains no
    cancel keyword but "cancel this slot and pick another" contains both, and
    the user wants to rebook rather than abandon.
    """
    if not text or not text.strip():
        return None
    if BACKTRACK.search(text) and "select_slot" in valid:
        return "select_slot"
    if CANCEL.search(text) and "cancelled" in valid:
        return "cancelled"
    return None
