"""Loop guards for the booking graph.

The graph has self-loops: greeting -> greeting, select_speciality ->
select_speciality, select_date -> select_date, select_slot -> select_slot,
confirm -> confirm. Each exists for a good reason — the user hasn't given a
usable answer yet, so stay put and ask again.

But nothing bounds them. A user who keeps typing nonsense, or a router that
keeps mis-classifying, loops forever. Each turn is an LLM call, so an unbounded
loop is an unbounded bill and a user stuck in a corridor.

Two guards, because they catch different things:
  - a hard turn cap per conversation
  - no-progress detection: N consecutive turns in the same stage with no new
    slot filled means the user is stuck, so escalate rather than ask again
"""
from __future__ import annotations

from dataclasses import dataclass, field

SLOT_FIELDS = ("selected_speciality", "selected_doctor", "selected_date",
               "selected_slot", "customer_name", "customer_phone")


@dataclass
class ConversationGuard:
    max_turns: int = 40
    max_stage_repeats: int = 4

    turns: int = 0
    _stage_streak: int = 0
    _last_stage: str | None = None
    _last_filled: tuple = field(default_factory=tuple)

    def snapshot(self, state: dict) -> tuple:
        return tuple(bool(state.get(f)) for f in SLOT_FIELDS)

    def record(self, state: dict) -> str | None:
        """Call once per user turn. Returns None to continue, or a reason to stop."""
        self.turns += 1
        if self.turns > self.max_turns:
            return "max_turns"

        stage = state.get("stage", "greeting")
        filled = self.snapshot(state)

        # progress = we moved stage, OR a new slot got filled
        if stage != self._last_stage or filled != self._last_filled:
            self._stage_streak = 1
        else:
            self._stage_streak += 1

        self._last_stage, self._last_filled = stage, filled

        if self._stage_streak > self.max_stage_repeats:
            return "no_progress"
        return None

    @property
    def stuck_in(self) -> str | None:
        return self._last_stage if self._stage_streak > 1 else None


ESCALATION = {
    "max_turns": ("This conversation has gone on longer than I can handle. "
                  "Let me pass you to a member of the clinic team."),
    "no_progress": ("I don't seem to be understanding — sorry about that. "
                    "Let me pass you to a member of the clinic team who can help."),
}
