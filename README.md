# Local AI-Powered CRUD API (FastAPI + Ollama + systemd)

A Python backend that stores records (notes, tasks, and AI Q&A history) in SQLite, answers questions using a **local Llama model via Ollama** (no paid API keys), and runs continuously on Linux as a **systemd** background service with automatic crash recovery and `journalctl` logging.

## Architecture

```text
Client (curl / Swagger UI / frontend)
              │
              ▼
   FastAPI + Uvicorn (:8000)   ◄── managed by systemd (auto-restart + journalctl)
        │              │
        ▼              ▼
 SQLite (data/app.db)  Ollama (:11434) -> Local Llama model (e.g. llama3.2:3b)
```

## Project Layout

```text
local-ai-crud-api/
├── app/
│   ├── main.py              # FastAPI entrypoint, lifespan DB init, logging, /health
│   ├── config.py            # .env settings via pydantic-settings
│   ├── database.py          # SQLAlchemy 2.0 engine (SQLite WAL mode) & session dependency
│   ├── models.py            # Record ORM model (note | task | qa)
│   ├── schemas.py           # Pydantic v2 request/response schemas
│   ├── routers/
│   │   ├── records.py       # GET, POST, PUT, DELETE /records
│   │   └── ai.py            # POST /ai/ask & GET /ai/history
│   └── services/
│       └── ollama.py        # Async httpx client for local Ollama + health check
├── deploy/
│   ├── local-ai-crud-api.service
│   └── install-service.sh   # Generates & installs the unit file for your user/path
├── tests/
│   └── test_api.py          # End-to-end API tests (mocked Ollama + isolated SQLite DB)
├── .env.example
├── pyproject.toml
└── requirements.txt
```

## 1. Quickstart (Local Development)

```bash
cd local-ai-crud-api

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Interactive OpenAPI docs are available at `http://localhost:8000/docs`.

## 2. Set Up Local Llama with Ollama

1. Install Ollama (Linux):
   ```bash
   curl -fsSL https://ollama.com/install.sh | sh
   ```
2. Pull the default Llama model (configured in `.env` as `OLLAMA_MODEL`):
   ```bash
   ollama pull llama3.2:3b
   ```
3. Confirm Ollama is running:
   ```bash
   curl http://127.0.0.1:11434/api/tags
   ```
   You can also check readiness through this API:
   ```bash
   curl http://localhost:8000/health
   ```

## 3. API Endpoints & `curl` Examples

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Service metadata & route index |
| `GET` | `/health` | Checks SQLite database and Ollama model readiness |
| `GET` | `/records` | List records (filters: `record_type`, `is_completed`, `q`, `limit`, `offset`) |
| `GET` | `/records/{id}` | Fetch a single record |
| `POST` | `/records` | Create a `note`, `task`, or `qa` record |
| `PUT` | `/records/{id}` | Update one or more fields on a record |
| `DELETE` | `/records/{id}` | Delete a record (`204 No Content`) |
| `POST` | `/ai/ask` | Send a question to local Llama, save Q&A in DB, and return the answer |
| `GET` | `/ai/history` | List saved `qa` records (newest first) |

### Create a task
```bash
curl -X POST http://localhost:8000/records \
  -H "Content-Type: application/json" \
  -d '{"record_type":"task","title":"Deploy API","content":"Install systemd unit"}'
```

### List / filter / search records
```bash
curl "http://localhost:8000/records?record_type=task&is_completed=false&q=systemd"
```

### Update a record
```bash
curl -X PUT http://localhost:8000/records/1 \
  -H "Content-Type: application/json" \
  -d '{"is_completed":true}'
```

### Delete a record
```bash
curl -X DELETE http://localhost:8000/records/1 -i
```

### Ask the local Llama model (and save to DB)
```bash
curl -X POST http://localhost:8000/ai/ask \
  -H "Content-Type: application/json" \
  -d '{"question":"Explain systemd Restart=on-failure in 2 sentences."}'
```

Failed AI requests (for example, if Ollama is stopped or the model is not pulled) return `503`/`504` with an actionable error message and do **not** insert incomplete records into the database.

### View saved Q&A history
```bash
curl http://localhost:8000/ai/history
```

## 4. Run as a Linux Background Service (`systemd`)

Use the included helper script to generate the unit file for your current user and directory, install it into `/etc/systemd/system/`, enable it on boot, and start it:

```bash
# Preview the generated unit file first (no sudo needed)
./deploy/install-service.sh --dry-run

# Install, enable on boot, and start
./deploy/install-service.sh
```

Or install manually using [`deploy/local-ai-crud-api.service`](deploy/local-ai-crud-api.service) (adjust `User`, `Group`, `WorkingDirectory`, `EnvironmentFile`, and `ExecStart` to match your system):

```bash
sudo cp deploy/local-ai-crud-api.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now local-ai-crud-api
```

### Common `systemctl` & `journalctl` commands

```bash
# Check service status
sudo systemctl status local-ai-crud-api

# Follow live logs
sudo journalctl -u local-ai-crud-api -f

# View logs from the last 10 minutes
sudo journalctl -u local-ai-crud-api --since "10 minutes ago"

# Restart after editing .env or code
sudo systemctl restart local-ai-crud-api

# Stop / disable on boot
sudo systemctl stop local-ai-crud-api
sudo systemctl disable local-ai-crud-api
```

### Test crash auto-restart

```bash
PID=$(systemctl show -p MainPID --value local-ai-crud-api)
sudo kill -9 "$PID"
sleep 7
sudo systemctl status local-ai-crud-api --no-pager
```

Because `Restart=on-failure` and `RestartSec=5` are configured, systemd restarts the API automatically and records both the crash and recovery in `journalctl`.

## 5. Run Automated Tests

```bash
.venv/bin/pytest -v
```

Tests run against an isolated temporary SQLite database with a mocked Ollama client so they execute fast with no GPU or running LLM required.
