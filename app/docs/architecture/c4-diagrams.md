# CHA-BAGAN OPS AI — C4 Architecture Diagrams

This document provides the **C4 Context** and **C4 Container** diagrams required by Section 19, covering the single-instance and R17 High-Availability (HA) deployment topology for Kolapata Pay's Agentic AI Incident Commander.

---

## 1. C4 System Context Diagram

Shows how human operators, external telemetry/observability systems, local LLM runtimes, and GitOps/cluster control planes interact with **CHA-BAGAN OPS AI**.

```mermaid
flowchart LR
    subgraph Users["Human Operators (Kolapata Pay Ltd.)"]
        sre["SRE On Call\n(Triage, Approve, Close, Kill Switch)"]
        plat["Platform Engineer\n(Mesh / GitOps / Adapter Config)"]
        owner["Service Owner\n(Verify Service Impact & SLOs)"]
        mgr["Engineering Manager\n(Audit Trail & Escalations)"]
    end

    system["CHA-BAGAN OPS AI\nAgentic AI Incident Commander\n(Bounded, Human-Controlled\nObserve -> Attribute -> Decide -> Remediate -> Verify)"]

    subgraph External["External / Local Systems"]
        otel["Observability Stack\n(OTel Collector, Prometheus,\nLoki, Tempo, Grafana)"]
        ollama["Local LLM Runtime\n(Ollama / qwen2.5-coder:7b\nor Fault/Rules Adapter)"]
        gitops["Service Mesh & GitOps\n(Simulated Cluster / Git PRs\ninfra/mesh & infra/services)"]
        fixtures["Scenario Fixtures\n(Scenarios A-R & Variants)"]
    end

    sre -->|"Incident command, approvals,\nclosure, L0 kill switch"| system
    plat -->|"SLO & adapter config,\nGitOps self-heal coordination"| system
    owner -->|"Review blast radius & SLOs"| system
    mgr -->|"Inspect audit trail & alerts"| system

    system -->|"Query metrics, logs, traces;\nexport own /metrics & OTLP"| otel
    system -->|"Structured reasoning prompts\n(guarded by 5 code layers)"| ollama
    system -->|"Idempotent remediation actions\n& GitOps revert PR Sagas"| gitops
    fixtures -->|"Deterministic replay\n(fixture adapter mode)"| system
```

---

## 2. C4 Container Diagram (R17 HA + Observability Stack)

Shows the runtime containers, Hexagonal boundaries, shared persistence (Event Store + Transactional Outbox + Idempotency), load-balanced HA API tier, separate worker, and local observability stack.

```mermaid
flowchart TD
    operator["SRE / Platform Engineer\n(Browser)"]

    subgraph Frontend["Presentation Layer"]
        ui["Incident Commander UI\n(Svelte 5 + Vite + Tailwind)\nSSE live updates, UTC+6 BST"]
    end

    subgraph HAEdge["R17 HA Edge (app/infra/docker-compose.ha.yml)"]
        lb["Nginx Load Balancer\n(nginx:1.27-alpine :8080)\nstack/lb/nginx.conf\nPassive health checks + retry"]
    end

    subgraph Compute["Stateless Platform Compute (app/infra/run_ha.ps1)"]
        api1["Platform API Instance 1\n(FastAPI + Uvicorn :8001)\nDriving Port + Hexagonal Core\n(Pure Python stdlib app/core/)"]
        api2["Platform API Instance 2\n(FastAPI + Uvicorn :8002)\nDriving Port + Hexagonal Core\n(Pure Python stdlib app/core/)"]
        worker["Outbox & Remediation Worker\n(python -m app.api.worker)\nClaims outbox rows, runs Saga\nwith Circuit Breaker + Bulkhead"]
    end

    subgraph Data["Shared Persistence"]
        db[("PostgreSQL 16 (:5432)\n[HA Mode] or SQLite [Dev Mode]\nEvent Store + CQRS Projections\n+ Transactional Outbox\n+ Idempotency Keys")]
    end

    subgraph Adapters["Driven Adapters (Config-Only Swappable)"]
        llm["Reasoning Adapter\n(Ollama :11434 | Rules | Fault)\n+ 5-Layer Code Guardrails"]
        remed["Remediation Adapter\n(Simulated Mesh | Git PR Revert)\n+ Reverse Compensation Saga"]
        telem["Telemetry Adapter\n(Fixture JSON/JSONL | Live OTel)"]
    end

    subgraph ObsStack["Observability Stack (stack/docker-compose.yml)"]
        collector["OTel Collector\n(:4317 gRPC / :4318 HTTP / :8889)"]
        prom["Prometheus (:9090)\nScrapes Collector + API /metrics"]
        loki["Loki (:3100)\nLogs"]
        tempo["Tempo (:3200)\nTraces"]
        grafana["Grafana (:3000)\nDashboards"]
    end

    operator -->|"HTTPS / HTTP"| ui
    ui -->|"REST + SSE (:8080)"| lb
    lb -->|"proxy_pass (:8001)"| api1
    lb -->|"proxy_pass (:8002)"| api2

    api1 -->|"Append events, update projections,\nwrite outbox & idempotency"| db
    api2 -->|"Append events, update projections,\nwrite outbox & idempotency"| db
    worker -->|"Lock & claim pending outbox rows,\nrecord verification & audit events"| db

    api1 -->|"ReasoningPort / TelemetryPorts"| llm
    api2 -->|"ReasoningPort / TelemetryPorts"| llm
    api1 -->|"Metrics/Logs/Traces/Changes"| telem
    api2 -->|"Metrics/Logs/Traces/Changes"| telem
    worker -->|"RemediationPort"| remed

    api1 -->|"OTLP traces & logs"| collector
    api2 -->|"OTLP traces & logs"| collector
    worker -->|"OTLP traces & logs"| collector
    collector -->|"Traces"| tempo
    collector -->|"Logs"| loki
    prom -->|"Scrape :8889 & /metrics"| collector
    telem -->|"Live PromQL / LogQL / TraceQL"| prom
    telem -->|"Live LogQL"| loki
    telem -->|"Live TraceQL"| tempo
    grafana -->|"Visualize"| prom
    grafana -->|"Visualize"| loki
    grafana -->|"Visualize"| tempo
```

---

## 3. Hexagonal Dependency Boundary (Enforced by AST Test)

```mermaid
flowchart LR
    api["app/api/\n(FastAPI, Worker, SSE)"] --> core["app/core/\n(Pure Python Stdlib Only:\nSLO, Attribution, Safety,\nGuardrails, Lifecycle, Pipeline)"]
    adapters["app/adapters/\n(Fixture/Live Telemetry,\nOllama/Rules/Fault LLM,\nSimulated/GitPR Remediation,\nSQLite/Postgres Store)"] --> core
    core -.->|"Defines Ports (ABC/Protocol)\nZero external imports"| adapters
```
