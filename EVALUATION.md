# Router evaluation — what measurement found

The booking flow is a LangGraph state machine whose transitions are chosen by
`llm_router`, an LLM call. **That router was completely unmeasured.** It is the
same gap as shipping a RAG system without measuring retrieval: routing accuracy
caps everything downstream, because a mis-route puts the user in the wrong part
of the conversation and nothing later can recover.

So I built a 20-case golden set — `evaluation/router_golden.jsonl` — tagging each
case by what it asks the router to do, and measured.

```bash
python evaluation/eval_router.py --repeats 3     # live, against Ollama
python evaluation/eval_router.py --scripted      # offline, CI-safe
python -m pytest tests_new/ -q                   # 39 tests, 0.02s, no model
```

---

## The headline

| | before | after |
|---|---:|---:|
| **Router accuracy** | 0.633 | **0.800** |
| latency p50 | 1008 ms | **263 ms** |
| run-to-run instability | 1/20 cases | **0/20** |
| tests with assertions | **0** | **39** |

Measured over 60 routing decisions (20 cases × 3 runs) against `llama3.2:1b`.

---

## Finding 1 — the off-topic guardrail was blocking the happy path

The first measurement looked almost reasonable at 0.633. The breakdown did not:

| query type | accuracy |
|---|---:|
| clear-intent ("book me in for dermatology") | **0.000** |
| implicit ("can I see a doctor about my knee") | **0.000** |
| cancel ("no, cancel it") | **0.000** |
| backtrack ("can I pick a different time") | **0.000** |
| ambiguous ("hello", "hmm") | 1.000 |
| off-topic / guardrail | 1.000 |

**The router was 100% accurate at staying put and 0% accurate at moving
forward.** Every single failure was the conversation refusing to advance.

The cause was `is_message_on_topic`. Testing it directly:

```
stage       on-topic?   message
greeting     ** NO **   "hi, I'd like to book an appointment"
greeting     ** NO **   'book me in for dermatology'
confirm      ** NO **   'no, cancel it'
greeting     ** NO **   'what is the capital of France?'
```

It returned **False for everything**, including the most on-topic sentence a
booking bot can receive. The router's off-topic branch returns `current_stage`,
so the conversation could never progress.

And it wasn't a parsing bug — the raw model output for *"book me in for
dermatology"* was literally `'no'`. **`llama3.2:1b` cannot do this
classification.** The scores of 1.000 on ambiguous and off-topic cases were
accidental: right answers for entirely the wrong reason.

**Fix** (`carekit/intent.py`): decide the certain cases in code — clinic
vocabulary, time expressions, clearly-unrelated topics, injection attempts — and
only ask the model about the genuinely ambiguous middle. Parse leniently
(`startswith`, not `== "yes"`). And **fail open**: for a booking bot, a stray
off-topic message costs a sentence, a blocked booking costs the patient.

## Finding 2 — which exposed a second bug the first had been masking

After fixing the classifier, aggregate accuracy went 0.633 → **0.600**. It got
slightly worse — and that was progress, because the composition had flipped.
Forward movement started working, and the model's raw routing output became
visible for the first time:

```
'-greeting'
'- select_speciality'
'-greeting\n-consultation\n-select_speciality'
'cancel'
```

Markdown bullets and multi-line lists. The original parser was:

```python
route = response.strip().lower().replace("'", "").replace('"', "").strip()
```

Quotes stripped; bullets, multi-line answers and synonyms not. Every one of the
above failed the exact-match check and silently defaulted to "stay put".

**Fix** (`carekit/routing.py`): **parse leniently, validate strictly.** Strip
bullets and numbering, take the first line, look for any legal route as a whole
word, normalise separators, map synonyms — then check the result against the
state machine's own `VALID_ROUTES_PER_STAGE`. The validation is exactly as
strict as before; only the extraction got generous.

*(The real answer for a provider with structured output is to constrain
generation to the enum and never write this function. This is the fallback for
a local model with no such mode.)*

## Finding 3 — cancellation must never be left to the model

Even after both fixes, `cancel` scored **0.000**. `llama3.2:1b` routed
*"no, cancel it"* to `collect_details` — **it booked the appointment the user
had just declined.**

That is not acceptable at any accuracy, and it does not need a model. A user
saying "cancel" is unambiguous.

**Fix**: `deterministic_intent()` checks cancellation and backtracking with
regex before any LLM call. Backtrack is checked first, because *"cancel this
slot and pick another"* contains both and means rebook, not abandon.

## Finding 4 — my own fix had an ordering bug

That took cancellation from 0.000 to 0.667, not 1.000. `"never mind, forget it"`
still failed, because I had put the deterministic override **after** the
off-topic guardrail — and the guardrail returns `current_stage`, swallowing it.

**A cancellation is not off-topic.** Moving the override above the guardrail took
cancellation to 1.000 and the overall score from 0.750 to **0.800**.

**Ordering inside a guard chain is load-bearing**, and only the eval showed it.

---

## Where it stands

| query type | n | accuracy |
|---|---:|---:|
| clear-intent, implicit, cancel, backtrack | 24 | **1.000** |
| confirm, off-topic, guardrail, injection | 30 | **1.000** |
| bypass, slot-filled | 18 | **1.000** |
| **ambiguous** | 15 | **0.200** |

All four remaining failures are one clean pattern — **the router over-advances
on ambiguous input**:

```
'hello'                    greeting          -> select_speciality  (should stay)
"I'm not sure which one"   select_speciality -> select_doctor      (should stay)
'what dates do you have'   select_date       -> select_slot        (should stay)
'is there anything earlier' select_slot      -> confirm            (should stay)
```

The failure mode has **inverted**: from never advancing to advancing too eagerly.
That is the precision/recall trade in a new costume, and the aggregate score of
0.600 → 0.800 hides the fact that these are three completely different systems.

**The honest fix** is not a better prompt. The model cannot reliably tell
"I answered your question" from "I asked you one back", so the next step is a
slot-filled precondition — refuse to advance out of `select_date` unless a date
was actually parsed — which is deterministic and needs no model at all.

---

## Limitations

- **20 cases.** A 0.167 improvement is ~3 decisions per run. Directional, not precise.
- **One model.** Everything here is `llama3.2:1b`; a larger model would change
  the balance between the code layer and the model layer.
- **Single-turn.** Each case gives the router one message. Real conversations
  carry context that changes routing, and that isn't measured yet.
- **No end-to-end task-completion metric.** Routing accuracy is the upstream
  cap, not the outcome. Booking-completion rate over replayed conversations is
  the next thing to build.
- **Regex PII redaction** catches structured identifiers and misses free-text
  names. A floor, not a ceiling.
