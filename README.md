# CarePlus Clinic Bot

A clinic appointment-booking assistant on a **local LLM** (Ollama, `llama3.2:1b`), driven by a LangGraph state machine and reachable over web, WhatsApp, Telegram and Slack.

The interesting part isn't the bot, it's what **measuring it** found. The router that moves the conversation between stages had never been tested. A 20-case golden set showed it was 100% accurate at staying put and 0% accurate at moving forward, and that it would book an appointment the user had just cancelled.

| | before | after |
|---|---:|---:|
| Router accuracy (20 cases × 3 runs) | 0.633 | **0.800** |
| Latency p50 | 1008 ms | **263 ms** |
| Run-to-run instability | 1/20 cases | **0/20** |
| Tests with assertions | 0 | **39** |

The full write-up, with each bug and fix, is in **[EVALUATION.md](EVALUATION.md)**.

## What measurement found

1. **The off-topic guardrail blocked everything.** The 1B model answered "no" to "book me in for dermatology". Fix: decide the certain cases in code, ask the model only about the ambiguous middle, and fail open.
2. **The route parser was too strict.** The model returned `- select_speciality` and multi-line lists, which silently fell back to "stay put". Fix: parse leniently, validate strictly against the state machine's legal routes.
3. **Cancellation was left to the model.** "no, cancel it" was routed to `collect_details`. Fix: cancel and backtrack are detected deterministically before any LLM call.
4. **My own fix had an ordering bug.** The override ran after the guardrail, which swallowed it. Moving it first took cancellation from 0.667 to 1.000.

What's left: the router over-advances on ambiguous input ("hello", "what dates do you have"). The next step is a slot-filled precondition, which needs no model.

## How it's built

![LangGraph booking flow](agents/langgraph_flow.png)

- **`agents/booking_agent.py`**: LangGraph state machine (greeting → speciality → doctor → date → slot → confirm → details), with an LLM router choosing each transition.
- **`carekit/`**: the reliability layer that the evaluation produced.
  - `intent.py`: layered on-topic and intent detection (rules first, model for the ambiguous rest)
  - `routing.py`: lenient parsing and strict validation of the router's output
  - `guards.py`: turn cap and no-progress detection, so a confused user can't loop forever on LLM calls
  - `llm.py`: injectable client with timeouts, retries and typed failures, plus a scripted client for offline tests
  - `privacy.py`: PII redaction before logs or model calls, a content-free audit trail, and conversation minimisation
- **`services/`**: bookings, doctors, Google Calendar (with `.ics` fallback), reminders 24 h and 1 h before (APScheduler, deduplicated, quiet hours), and notifications per the patient's preferred channel.
- **`api/webhook_api.py`**: FastAPI webhooks for web, WhatsApp Cloud API, Telegram and Slack, with sessions persisted in SQLite.
- **`ui/chat_ui.py`**: Streamlit chat UI with a language selector.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
ollama serve & ollama pull llama3.2:1b

streamlit run app.py                                  # chat UI
uvicorn api.webhook_api:app --port 8000 --reload      # webhook API, GET /health
```

Optional settings go in `.env`: `OLLAMA_MODEL`, `GOOGLE_SERVICE_ACCOUNT_FILE` / `GOOGLE_CALENDAR_ID` / `CLINIC_TIMEZONE`, `WHATSAPP_ACCESS_TOKEN` / `WHATSAPP_PHONE_NUMBER_ID`, `TELEGRAM_BOT_TOKEN`, `SLACK_INCOMING_WEBHOOK_URL`. Without calendar credentials the bot sends `.ics` invites instead.

## Test and evaluate

```bash
python -m pytest tests_new/ -q                    # deterministic, no model, runs in CI
python evaluation/eval_router.py --scripted       # router eval offline
python evaluation/eval_router.py --repeats 3      # router eval against live Ollama
```

CI (`.github/workflows/ci.yml`) runs the deterministic tests on every push; the live router eval runs on demand.

## Limitations

20 cases, one model, single-turn routing, and no end-to-end booking-completion metric yet. Regex PII redaction catches structured identifiers but not free-text names. Details in [EVALUATION.md](EVALUATION.md#limitations).
