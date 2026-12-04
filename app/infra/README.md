# CHA-BAGAN OPS AI — Infrastructure & Operations Guide

This directory contains the local High-Availability (R17) infrastructure configuration and launch scripts for **CHA-BAGAN OPS AI**.

## Files

| File | Purpose |
| --- | --- |
| `docker-compose.ha.yml` | Runs shared **PostgreSQL 16** (configured via `POSTGRES_USER` / `POSTGRES_PASSWORD` in `.env`) and **Nginx 1.27** load balancer (`:8080`) using `stack/lb/nginx.conf`. |
| `run_ha.ps1` | PowerShell launcher that starts `docker-compose.ha.yml`, launches API instance 1 (`:8001`), API instance 2 (`:8002`), and the separate outbox/remediation worker (`python -m app.api.worker`) against the shared PostgreSQL DB. |

## Prerequisites

- **Python 3.12+** with dependencies installed (`pip install -r app/requirements.txt`)
- **Docker Desktop** (for Postgres, Nginx LB, and the organizer OTel stack)
- **Ollama** (optional, for local LLM reasoning adapter; e.g., `qwen2.5-coder:7b` or `qwen2.5vl:7b`)

Copy `.env.example` to `.env` before starting if you want to customize provider or database settings.

---

## Mode 1: Single-Instance Dev Mode (SQLite)

Fastest setup for local development and running acceptance tests:

```powershell
# 1. Start the API server (defaults to SQLite at ./data/platform.db)
$env:DATABASE_URL = "sqlite:///./data/platform.db"
.\.venv\Scripts\python -m uvicorn app.api.app:app --reload --host 0.0.0.0 --port 8000

# 2. (Optional) Start the Svelte UI dev server in a second terminal
cd app/ui
npm install
npm run dev
```

API will be available at `http://localhost:8000` (health: `/healthz`, readiness: `/readyz`, metrics: `/metrics`).

---

## Mode 2: R17 High-Availability (HA) Mode (Postgres + 2x API + Worker + Nginx LB)

Implements R17: two stateless API instances behind a local load balancer (`stack/lb/nginx.conf`) sharing a PostgreSQL database (persistent state, transactional outbox, and idempotency keys) plus a separate background worker process.

```powershell
# Start Postgres + Nginx LB + API-1 (:8001) + API-2 (:8002) + worker
.\app\infra\run_ha.ps1
```

Endpoints in HA mode:
- **Load Balancer:** `http://localhost:8080` (LB health: `http://localhost:8080/healthz`)
- **API Instance 1:** `http://localhost:8001`
- **API Instance 2:** `http://localhost:8002`
- **PostgreSQL:** `postgresql+psycopg2://<POSTGRES_USER>:<POSTGRES_PASSWORD>@localhost:5432/<POSTGRES_DB>` (set `DATABASE_URL` in `.env`)
- **Process logs:** `data/logs/{api-1,api-2,worker-1}.{out,err}.log`

### Testing R17 Failover

`stack/lb/nginx.conf` configures passive health checks (`max_fails=2 fail_timeout=10s`) and automatic retry (`proxy_next_upstream error timeout http_502 http_503`).

1. Check PIDs in `data/ha-pids.json` and terminate `api-1`:
   ```powershell
   $pids = Get-Content data/ha-pids.json | ConvertFrom-Json
   Stop-Process -Id ($pids | Where-Object Name -eq "api-1").Pid -Force
   ```
2. Issue requests to the load balancer (`http://localhost:8080/incidents`) — Nginx automatically routes traffic to `api-2` (`:8002`) with zero lost state or duplicate actions.
3. Kill `worker-1` mid-remediation and restart `.\.venv\Scripts\python -m app.api.worker` — the PostgreSQL transactional outbox and idempotency keys guarantee at-most-once execution.

---

## Mode 3: Full Observability Stack (OTel + Prometheus + Loki + Tempo + Grafana)

To run the organizer's telemetry stack alongside HA mode:

```powershell
# Option A: Start both HA stack and OTel stack together
.\app\infra\run_ha.ps1 -WithOtelStack

# Option B: Start the OTel stack independently
docker compose -f stack/docker-compose.yml up -d
```

Replay a scenario's OTLP traces and logs into the Collector:

```powershell
python tools/replay_otlp.py I
```

Observability endpoints:
- **OTel Collector:** gRPC `localhost:4317`, HTTP `localhost:4318`, Prometheus exporter `localhost:8889`
- **Prometheus:** `http://localhost:9090`
- **Loki:** `http://localhost:3100`
- **Tempo:** `http://localhost:3200`
- **Grafana:** `http://localhost:3000` (anonymous admin enabled for local use)

---

## Stopping & Cleanup

```powershell
# Stop API-1, API-2, and worker-1
.\app\infra\run_ha.ps1 -Stop

# Stop HA Docker containers (add -v to wipe Postgres volume)
docker compose -f app/infra/docker-compose.ha.yml down

# Stop OTel observability stack (if running)
docker compose -f stack/docker-compose.yml down
```
