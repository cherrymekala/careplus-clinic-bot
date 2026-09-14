#!/usr/bin/env python3
"""Evaluate the router — the thing that decides every state transition.

    python evaluation/eval_router.py              # live, against Ollama
    python evaluation/eval_router.py --repeats 3  # measure run-to-run variance
    python evaluation/eval_router.py --scripted   # offline, CI-safe

Why this is the most important thing in the project: `llm_router` is an LLM
deciding which node runs next. If it mis-routes, the user lands in the wrong
part of the conversation and nothing downstream can recover. It was completely
unmeasured — the same gap as shipping a RAG system without measuring retrieval.

Routing accuracy here is the exact analogue of recall@k: everything downstream
is capped by it.
"""
from __future__ import annotations

import argparse
import copy
import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agents.booking_agent import create_initial_state, llm_router   # noqa: E402
from carekit.llm import ScriptedClient, set_client                  # noqa: E402

GOLDEN = ROOT / "evaluation" / "router_golden.jsonl"


def load_cases(path: Path) -> list[dict]:
    return [json.loads(l) for l in path.read_text().splitlines() if l.strip()]


def build_state(case: dict) -> dict:
    state = create_initial_state()
    state["stage"] = case["stage"]
    state["messages"] = [{"role": "user", "content": case["user"]}]
    state.update(case.get("state") or {})
    return state


def run_once(cases: list[dict]) -> list[dict]:
    rows = []
    for c in cases:
        state = build_state(c)                      # fresh state: llm_router mutates it
        t0 = time.perf_counter()
        try:
            got = llm_router(copy.deepcopy(state))
            err = None
        except Exception as exc:
            got, err = f"<{type(exc).__name__}>", str(exc)
        rows.append({
            "id": c["id"], "stage": c["stage"], "user": c["user"],
            "expected": c["expected"], "got": got,
            "correct": got == c["expected"], "tags": c.get("tags", []),
            "ms": (time.perf_counter() - t0) * 1000, "error": err,
        })
    return rows


def report(all_runs: list[list[dict]]) -> dict:
    n_runs = len(all_runs)
    flat = [r for run in all_runs for r in run]
    acc = statistics.mean(r["correct"] for r in flat)

    by_stage: dict[str, list[bool]] = defaultdict(list)
    by_tag: dict[str, list[bool]] = defaultdict(list)
    for r in flat:
        by_stage[r["stage"]].append(r["correct"])
        for t in r["tags"]:
            by_tag[t].append(r["correct"])

    # consistency: for each case, did every run agree with itself?
    per_case: dict[str, list[bool]] = defaultdict(list)
    for run in all_runs:
        for r in run:
            per_case[r["id"]].append(r["correct"])
    unstable = [cid for cid, v in per_case.items() if len(set(v)) > 1]

    print(f"\n{'='*74}")
    print(f"ROUTER ACCURACY   {acc:.3f}   ({len(flat)} decisions over {n_runs} run(s))")
    print('='*74)

    print(f"\n  {'stage':<20}{'n':>4}{'accuracy':>11}")
    for s, v in sorted(by_stage.items()):
        print(f"  {s:<20}{len(v):>4}{statistics.mean(v):>11.3f}")

    print(f"\n  {'query type':<20}{'n':>4}{'accuracy':>11}")
    for t, v in sorted(by_tag.items(), key=lambda kv: statistics.mean(kv[1])):
        print(f"  {t:<20}{len(v):>4}{statistics.mean(v):>11.3f}")

    lat = sorted(r["ms"] for r in flat)
    print(f"\n  latency p50 {statistics.median(lat):.0f}ms   "
          f"p95 {lat[min(int(.95*len(lat)), len(lat)-1)]:.0f}ms")

    if n_runs > 1:
        print(f"\n  run-to-run instability: {len(unstable)}/{len(per_case)} cases "
              f"gave different answers across runs {sorted(unstable) if unstable else ''}")
        print("  ^ the router is non-deterministic even at low temperature. A single")
        print("    run is an estimate, not a measurement.")

    wrong = [r for r in all_runs[0] if not r["correct"]]
    if wrong:
        print(f"\n  {len(wrong)} FAILURES in run 1:")
        for r in wrong:
            print(f"    {r['id']}  stage={r['stage']:<18} expected={r['expected']:<18} got={r['got']}")
            print(f"          user: {r['user'][:66]!r}")
    return {"accuracy": acc, "by_stage": {k: statistics.mean(v) for k, v in by_stage.items()},
            "by_tag": {k: statistics.mean(v) for k, v in by_tag.items()},
            "unstable": unstable, "rows": all_runs[0]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=1)
    ap.add_argument("--scripted", action="store_true",
                    help="offline mode: deterministic client, exercises the guardrails only")
    ap.add_argument("--golden", default=str(GOLDEN))
    ap.add_argument("--json", default=None)
    args = ap.parse_args()

    if args.scripted:
        # Deliberately returns a WRONG-but-plausible route every time. This does
        # not measure the model; it checks that the router's own validation
        # refuses an illegal transition and falls back to the current stage.
        set_client(ScriptedClient(default="completed"))
        print("\n[scripted mode] client always returns 'completed' — an illegal")
        print("transition from every stage. Any case that still lands on a legal")
        print("stage proves the router's validation is doing its job.")

    cases = load_cases(Path(args.golden))
    runs = [run_once(cases) for _ in range(args.repeats)]
    out = report(runs)

    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=2, default=str))
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
