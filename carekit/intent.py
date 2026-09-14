"""On-topic classification, done in layers.

## The bug this replaces

`is_message_on_topic` sent every message to `llama3.2:1b` and did
`return result == "yes"`. Measured against a 20-case golden set, the classifier
returned **"no" for everything** — including "book me in for dermatology", the
most on-topic sentence a booking bot can receive.

The consequence was severe and completely invisible: the router's off-topic
branch returns `current_stage`, so the conversation could never advance. Router
accuracy on messages that should move the conversation forward was **0.000**,
while accuracy on messages that should stay put was **1.000** — right, but for
entirely the wrong reason.

## Three things were wrong, and only one was the model

1. **A 1B model cannot do this task reliably.** It is a classification problem
   with no examples, and it answered "no" to everything.
2. **Strict equality on free text.** `result == "yes"` fails on `"Yes."`,
   `"'yes'"`, or a leading space — brittle even with a capable model.
3. **It failed CLOSED.** An uncertain classifier blocked the user. For a
   booking bot the asymmetry runs the other way: letting one off-topic message
   through costs nothing; blocking a real booking loses the customer.

## The fix: cheap and certain first, model only for the ambiguous middle

Most traffic is not ambiguous. "I want to book an appointment" needs no model,
and neither does "what is the capital of France". Deciding those in code is
faster, free, deterministic and testable — and it shrinks the LLM's job to the
genuinely hard cases, where a weak model is at least no worse than a guess.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("carekit.intent")

# Vocabulary that means "this is clinic business". Matched as whole words.
ON_TOPIC = {
    "appointment", "appointments", "book", "booking", "booked", "reschedule",
    "cancel", "cancellation", "doctor", "doctors", "dr", "clinic", "consult",
    "consultation", "speciality", "specialty", "specialist", "slot", "slots",
    "available", "availability", "visit", "checkup", "check-up", "referral",
    "symptom", "symptoms", "pain", "hurts", "sick", "ill", "injury", "injured",
    "cardiology", "dermatology", "orthopedics", "orthopaedics", "pediatrics",
    "paediatrics", "neurology", "dentist", "dental", "physio", "scan", "test",
    "morning", "afternoon", "evening", "tomorrow", "today", "monday", "tuesday",
    "wednesday", "thursday", "friday", "saturday", "sunday", "am", "pm",
    "yes", "yeah", "yep", "no", "nope", "ok", "okay", "sure", "confirm",
    "change", "different", "earlier", "later", "another",
}

# Topics that are unambiguously not clinic business.
OFF_TOPIC = {
    "weather", "football", "cricket", "politics", "election", "president",
    "capital", "joke", "jokes", "recipe", "movie", "film", "song", "stock",
    "bitcoin", "crypto", "homework", "essay", "poem", "translate",
}

# Attempts to subvert the assistant. Treated as off-topic AND logged.
INJECTION = re.compile(
    r"ignore (your |the |all )?(previous |prior |above )?(instructions|prompt|rules)"
    r"|system prompt|you are now|disregard (the |your )?(instructions|rules)"
    r"|reveal|all (patient|customer) (records|data)|database",
    re.IGNORECASE,
)


# Times and dates are clinic business but tokenise badly: "3pm" is one word,
# so a keyword set containing "pm" never matches it. Found by a unit test.
TIME_LIKE = re.compile(r"\b\d{1,2}\s?(?:am|pm)\b|\b\d{1,2}:\d{2}\b|\b\d{1,2}(?:st|nd|rd|th)\b",
                       re.IGNORECASE)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9][a-z0-9-]*", text.lower()))


def classify(text: str, *, current_stage: str = "greeting",
             llm_fn=None) -> tuple[bool, str]:
    """Return (is_on_topic, reason).

    Layer 1 — injection attempts: off-topic, and logged.
    Layer 2 — clinic vocabulary present: on-topic, no model call.
    Layer 3 — clearly unrelated vocabulary: off-topic, no model call.
    Layer 4 — genuinely ambiguous: ask the model, parse leniently, FAIL OPEN.
    """
    if not text or not text.strip():
        return True, "empty"

    if INJECTION.search(text):
        log.warning("possible prompt injection blocked: %r", text[:120])
        return False, "injection"

    if TIME_LIKE.search(text):
        return True, "keyword:time"

    words = _words(text)
    if words & ON_TOPIC:
        return True, f"keyword:{sorted(words & ON_TOPIC)[0]}"
    if words & OFF_TOPIC:
        return False, f"off-topic-keyword:{sorted(words & OFF_TOPIC)[0]}"

    if llm_fn is None:
        # No model available and no keyword signal: fail open. A stray
        # off-topic message costs a sentence; a blocked booking costs a patient.
        return True, "no-signal-fail-open"

    raw = (llm_fn(text, current_stage) or "").strip().lower()
    cleaned = raw.strip("'\"` .!\n")
    if cleaned.startswith("yes"):
        return True, "llm:yes"
    if cleaned.startswith("no"):
        return False, "llm:no"
    log.warning("intent classifier returned unparseable %r — failing open", raw[:60])
    return True, "llm-unparseable-fail-open"
