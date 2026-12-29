# Local AI-Powered CRUD API (FastAPI + Ollama + systemd)

**Author:** Samyak Bhandari  
**Course:** EWB Courses — Python With AI Internship, Batch 4 (Mini Project)

A Python backend that stores records (notes, tasks, and AI Q&A history) in SQLite using SQLAlchemy ORM, answers questions with a **local Llama model via Ollama** (no paid API keys required), and runs continuously on Linux as a **systemd** background service with automatic crash recovery and `journalctl` logging.

## Architecture

```text
Client (curl / Swagger UI / browser)
              │
              ▼
   FastAPI + Uvicorn (:8000)   ◄── managed by systemd (auto-restart + journalctl)
        │              │
        ▼              ▼
 SQLite (data/app.db)  Ollama (:11434) -> Local Llama model (llama3.2:3b)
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
├── screenshots/             # 5 proof screenshots for submission
├── tests/
│   └── test_api.py          # End-to-end API tests (mocked Ollama + isolated SQLite DB)
├── .env.example
├── pyproject.toml
└── requirements.txt
```

## Model Used & Why

- **Model:** `llama3.2:3b` (2.0 GB download, served locally via Ollama)
- **Why:** Runs completely offline on CPU/RAM with zero paid API keys or data leaving the machine. At ~2.0 GB it fits comfortably on our Linux system while producing noticeably more accurate and coherent answers than `llama3.2:1b` (1.3 GB) or `tinyllama` (~637 MB). You can swap models anytime by changing `OLLAMA_MODEL` in `.env` after running `ollama pull <model>`.

## Problem Faced & How I Solved It

1. **`Errno 98: address already in use` when starting the `systemd` service**
   - *Problem:* After installing and enabling `local-ai-crud-api.service`, `systemctl status` initially showed `active (running)`, then immediately flipped to `failed` after hitting `StartLimitBurst=5`. Checking `journalctl -u local-ai-crud-api` revealed repeated crashes with `ERROR: [Errno 98] error while attempting to bind on address ('0.0.0.0', 8000): address already in use` because the earlier foreground `uvicorn --reload` dev process (PID `5610`) was still holding port `8000`.
   - *Solution:* Stopped the old foreground process (`kill 5610`), cleared the failed counter (`sudo systemctl reset-failed local-ai-crud-api`), and restarted the service (`sudo systemctl restart local-ai-crud-api`). It then stayed `active (running)` and passed `GET /health` with `"status": "ok"`.
2. **`ollama serve` failing with `address already in use` on port `11434`**
   - *Problem:* Running `ollama serve` manually returned `bind: address already in use`.
   - *Solution:* Verified with `ollama list` and `curl http://127.0.0.1:11434/api/tags` that Ollama was already running in the background as a service with `llama3.2:3b` ready, so no second server process was needed.

## 1. Quickstart (Local Development)

```bash
git clone https://github.com/Samyak728/local-ai-crud-api.git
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
   ollama list
   ```
3. Confirm Ollama and the API are ready:
   ```bash
   curl http://127.0.0.1:11434/api/tags
   curl http://localhost:8000/health
   ```

## 3. API Endpoints & `curl` Examples

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Service metadata & route index |
| `GET` | `/health` | Checks SQLite database and Ollama model readiness |
| `GET` | `/records` | List records (filters: `record_type`, `is_completed`, `q`, `limit`, `offset`) |
| `GET` | `/records/{id}` | Fetch a single record (`404` if missing) |
| `POST` | `/records` | Create a `note`, `task`, or `qa` record (`201 Created`) |
| `PUT` | `/records/{id}` | Update one or more fields on a record (`404` if missing) |
| `DELETE` | `/records/{id}` | Delete a record (`204 No Content`, `404` if missing) |
| `POST` | `/ai/ask` | Send a question to local Llama, save Q&A in DB, and return the answer (`503` if Ollama is stopped) |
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
  -d '{"question":"What is systemd in Linux? Answer in 2 sentences."}'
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
sudo systemctl status local-ai-crud-api
sudo journalctl -u local-ai-crud-api -f
sudo journalctl -u local-ai-crud-api -n 30 --no-pager
sudo systemctl restart local-ai-crud-api
sudo systemctl stop local-ai-crud-api
```

### Test crash auto-restart

```bash
PID=$(systemctl show -p MainPID --value local-ai-crud-api)
sudo kill -9 "$PID"
sleep 7
sudo systemctl status local-ai-crud-api --no-pager
```

Because `Restart=on-failure` and `RestartSec=5` are configured, systemd restarts the API automatically with a new `Main PID` and records both the crash and recovery in `journalctl`.

## 5. Run Automated Tests

```bash
.venv/bin/pytest -v
```

Tests run against an isolated temporary SQLite database with a mocked Ollama client (`9 passed`).

## 6. Proof Screenshots

### Screenshot 1: `ollama list` and local Llama API reply
![Ollama list and generate reply](screenshots/01_ollama_list_and_reply.png)

### Screenshot 2: FastAPI `/docs` (all endpoints & successful `201` request)
![Swagger UI all endpoints](screenshots/02b_swagger_all_endpoints.png)
![Swagger UI POST /records 201 response](screenshots/02_swagger_docs.png)

### Screenshot 3: `POST /ai/ask` response and saved row in `GET /ai/history`
![AI ask and history](screenshots/03_ai_ask_and_history.png)

### Screenshot 4: `systemd` auto-restart after `SIGKILL` (`PID 8358` -> `PID 11569`)
![systemd auto-restart after SIGKILL](screenshots/04_systemd_autorestart.png)

### Screenshot 5: `journalctl` request and restart logs
![journalctl logs](screenshots/05_journalctl_logs.png)
