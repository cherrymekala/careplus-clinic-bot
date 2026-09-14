# CarePlus Clinic Bot

CarePlus Clinic Bot is an AI-powered, multi-channel appointment booking system built with open-source tools.

It supports:
- Conversational booking with LangGraph + local Ollama model
- Calendar integration (Google Calendar with ICS fallback)
- Notifications and reminders (with customer preferences + quiet hours)
- Messaging platform integrations (Web, WhatsApp, Telegram, Slack)
- Streamlit chat UI and FastAPI webhook API

## Tech Stack

- Python
- LangGraph
- LangChain Ollama (`ChatOllama`)
- Ollama (`llama3.2:1b`)
- FastAPI + Uvicorn
- Streamlit
- APScheduler
- SQLite
- Google Calendar API (optional)

## Project Structure

```text
.
├── agents/
│   └── booking_agent.py
├── api/
│   └── webhook_api.py
├── data/
│   ├── db.py
│   └── clinic.db
├── services/
│   ├── booking_service.py
│   ├── calendar_service.py
│   ├── doctor_service.py
│   ├── i18n_service.py
│   ├── messaging_service.py
│   ├── notification_service.py
│   └── reminder_scheduler.py
├── test/
│   ├── test_agent.py
│   ├── test_new_features.py
│   ├── test_persistence_and_preferences.py
│   ├── test_service.py
│   └── test_webhook_scheduler.py
├── ui/
│   └── chat_ui.py
├── app.py
└── requirements.txt
```

## Key Features

### 1) AI Appointment Booking

- Stage-based conversation flow using LangGraph state machine
- Specialty, doctor, date, slot, confirmation, and customer details collection
- Local LLM invocation via Ollama (`llama3.2:1b`)

### 2) Multilingual Support

- Language detection from user text
- Translation utility for core bot prompts and responses
- UI language selector in Streamlit

### 3) Calendar Integration

- Tries Google Calendar event creation when credentials are configured
- Falls back to generating `.ics` file invites if Google setup is unavailable

### 4) Notifications + Reminders

- Booking confirmation notifications
- APScheduler job scans every 5 minutes for due reminders:
  - T-24H
  - T-1H
- Deduplication using `reminder_logs`
- Customer-specific preferred channels
- Quiet-hours-aware reminder suppression

### 5) Messaging Platform Integrations

- Normalized inbound/outbound payload adapters for:
  - Web
  - WhatsApp
  - Telegram
  - Slack
- Real provider senders implemented for:
  - WhatsApp Cloud API
  - Telegram Bot API
  - Slack Incoming Webhooks

### 6) Persistent Webhook Sessions

- Session state stored in SQLite (`webhook_sessions`) for continuity across requests/restarts

## Setup

## 1. Clone and enter project

```bash
git clone <your-repo-url>
cd "clinic bot"
```

## 2. Create and activate virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
```

> Note: The project uses `.venv` in the workspace. If you previously used `venv`, switch to `.venv`.

## 3. Install dependencies

```bash
python3 -m pip install --upgrade pip
python3 -m pip install -r requirements.txt
```

## 4. Start Ollama and pull model

```bash
ollama serve
ollama pull llama3.2:1b
```

## Environment Variables

Create a `.env` file in project root (or export variables in shell).

### Ollama

```env
OLLAMA_MODEL=llama3.2:1b
```

### Google Calendar (optional)

```env
GOOGLE_SERVICE_ACCOUNT_FILE=/absolute/path/to/service-account.json
GOOGLE_CALENDAR_ID=your_calendar_id@group.calendar.google.com
CLINIC_TIMEZONE=Asia/Kolkata
```

### WhatsApp Cloud API (optional)

```env
WHATSAPP_ACCESS_TOKEN=...
WHATSAPP_PHONE_NUMBER_ID=...
WHATSAPP_API_VERSION=v21.0
```

### Telegram (optional)

```env
TELEGRAM_BOT_TOKEN=...
```

### Slack (optional)

```env
SLACK_INCOMING_WEBHOOK_URL=https://hooks.slack.com/services/...
```

## Running the App

### Streamlit UI

```bash
streamlit run app.py
```

### FastAPI Webhook Service

```bash
uvicorn api.webhook_api:app --host 0.0.0.0 --port 8000 --reload
```

Health check:

```bash
curl http://localhost:8000/health
```

## API Endpoints

### Webhook

`POST /webhook/{platform}`

Platforms: `web`, `whatsapp`, `telegram`, `slack`

Example request (web):

```json
{
  "user_id": "user_123",
  "payload": {
    "text": "Hi",
    "user_id": "user_123"
  }
}
```

### Customer Preferences

- `GET /preferences/{customer_id}`
- `POST /preferences/{customer_id}`

Example POST body:

```json
{
  "preferred_channels": ["sms", "whatsapp", "telegram"],
  "quiet_start": "22:00",
  "quiet_end": "07:00",
  "timezone": "Asia/Kolkata",
  "telegram_chat_id": "123456789",
  "slack_webhook_url": "https://hooks.slack.com/services/...",
  "whatsapp_number": "919999999999"
}
```

## Database Tables

The app auto-creates and maintains the following SQLite tables:
- `doctors`
- `customers`
- `bookings`
- `reminder_logs`
- `customer_preferences`
- `webhook_sessions`

## Testing

Run all tests:

```bash
python3 -m pytest -q
```

Run selected scripts/tests:

```bash
python3 test/test_service.py
python3 test/test_agent.py
python3 -m pytest -q test/test_new_features.py
python3 -m pytest -q test/test_persistence_and_preferences.py
python3 -m pytest -q test/test_webhook_scheduler.py
```

If `pytest` is not found, install requirements in the active `.venv` and retry.

## Common Troubleshooting

### 1) `Connection refused` to Ollama

- Ensure `ollama serve` is running
- Verify with:

```bash
curl http://localhost:11434/api/tags
```

### 2) Virtual environment activation fails

- Activate `.venv` instead of `venv`:

```bash
source .venv/bin/activate
```

### 3) Google Calendar not creating events

- Confirm `GOOGLE_SERVICE_ACCOUNT_FILE` and `GOOGLE_CALENDAR_ID`
- Ensure service account has access to target calendar
- Without credentials, app falls back to ICS invites

### 4) Messaging provider sends fail

- Verify provider tokens/webhook URLs are set correctly
- Check `data/notifications.log` for failure details

## Open Source Notes

This project is designed as an open-source reference architecture combining:
- Local LLM orchestration
- Workflow agents
- Webhook integrations
- Scheduling and notifications
- Practical production concerns (state persistence, preferences, quiet hours)

Contributions and improvements are welcome.

## License

Add your preferred OSS license (for example MIT) in a `LICENSE` file.
