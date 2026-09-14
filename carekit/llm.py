"""LLM client: injectable, resilient, and honest about failure.

Two problems with the original `call_llm`:

1. `except Exception: return ""` — a timeout, a refused connection and a model
   refusal all became the same empty string, which then flowed downstream as if
   it were a valid answer. A failed network call and "the model said nothing"
   are different events and the caller has to be able to tell them apart.

2. No timeout and no retry on a network call. Ollama hanging meant the whole
   request hung.

Also: the client is injectable, which is what makes the evaluation harness
possible. `ScriptedClient` replays canned responses so the router and the graph
can be tested with no model running at all.
"""
from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from typing import Protocol

log = logging.getLogger("carekit.llm")

DEFAULT_MODEL = "llama3.2:1b"


@dataclass
class LLMResult:
    """Explicit success/failure, so a caller can never mistake one for the other."""
    text: str = ""
    ok: bool = True
    error: str | None = None
    attempts: int = 1
    latency_ms: float = 0.0

    def __bool__(self) -> bool:          # `if result:` reads naturally
        return self.ok and bool(self.text)


class LLMClient(Protocol):
    def complete(self, system: str, user: str, *, model: str = DEFAULT_MODEL,
                 temperature: float = 0.7, max_tokens: int = 50) -> LLMResult: ...


class OllamaClient:
    """Real client. Timeout, bounded retries, exponential backoff with jitter."""

    def __init__(self, attempts: int = 3, base_delay: float = 0.25, timeout_s: float = 20.0):
        self.attempts, self.base_delay, self.timeout_s = attempts, base_delay, timeout_s

    def complete(self, system: str, user: str, *, model: str = DEFAULT_MODEL,
                 temperature: float = 0.7, max_tokens: int = 50) -> LLMResult:
        from langchain_ollama import ChatOllama
        t0 = time.perf_counter()
        last = "unknown"
        for attempt in range(1, self.attempts + 1):
            try:
                llm = ChatOllama(model=model, temperature=temperature,
                                 num_predict=max_tokens, timeout=self.timeout_s)
                raw = llm.invoke([("system", system), ("human", user)]).content
                text = _coerce(raw)
                return LLMResult(text=text, ok=True, attempts=attempt,
                                 latency_ms=(time.perf_counter() - t0) * 1000)
            except Exception as exc:
                last = f"{type(exc).__name__}: {exc}"
                log.warning("llm attempt %d/%d failed: %s", attempt, self.attempts, last)
                if attempt == self.attempts:
                    break
                # exponential backoff WITH JITTER — without the jitter every
                # concurrent session retries in lockstep against a struggling
                # Ollama and makes it worse.
                time.sleep(self.base_delay * (2 ** (attempt - 1)) * (0.5 + random.random()))
        return LLMResult(text="", ok=False, error=last, attempts=self.attempts,
                         latency_ms=(time.perf_counter() - t0) * 1000)


@dataclass
class ScriptedClient:
    """Deterministic stand-in for tests and evaluation.

    `responses` is consumed in order. `by_keyword` matches a substring of the
    user prompt, which is what lets the evaluation harness drive the router
    through specific branches without a model.
    """
    responses: list[str] = field(default_factory=list)
    by_keyword: dict[str, str] = field(default_factory=dict)
    default: str = ""
    fail_on: set[int] = field(default_factory=set)   # 1-indexed calls that should fail
    calls: list[tuple[str, str]] = field(default_factory=list)

    def complete(self, system: str, user: str, *, model: str = DEFAULT_MODEL,
                 temperature: float = 0.7, max_tokens: int = 50) -> LLMResult:
        self.calls.append((system, user))
        n = len(self.calls)
        if n in self.fail_on:
            return LLMResult(ok=False, error="ScriptedClient: simulated failure", attempts=1)
        for kw, reply in self.by_keyword.items():
            if kw.lower() in user.lower():
                return LLMResult(text=reply)
        if self.responses:
            return LLMResult(text=self.responses.pop(0))
        return LLMResult(text=self.default)


def _coerce(raw) -> str:
    if isinstance(raw, str):
        return raw.strip()
    if isinstance(raw, list):
        return " ".join(b.get("text", "") for b in raw if isinstance(b, dict)).strip()
    return str(raw).strip()


# --- module-level injection point ------------------------------------------
_CLIENT: LLMClient | None = None


def get_client() -> LLMClient:
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = OllamaClient()
    return _CLIENT


def set_client(client: LLMClient | None) -> None:
    """Swap the client. Pass None to restore the real one."""
    global _CLIENT
    _CLIENT = client
