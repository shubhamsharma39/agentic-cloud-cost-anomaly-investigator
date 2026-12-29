<div align="center">

<img src="docs/images/overview.png" alt="Agentic Cloud Cost Anomaly Investigator dashboard showing AWS, Azure and GCP spend monitoring, server CPU usage and Prometheus-style logs" width="100%">

# Agentic Cloud Cost Anomaly Investigator

### Multi-Cloud Billing, Server CPU Monitoring & Prometheus Log Intelligence Platform

**Investigate. Correlate. Monitor. Explain. Protect Cloud Spend Safely.**

A DevOps & FinOps observability platform that combines **multi-agent AI investigation**, **AWS / Azure / GCP billing & usage tracking**, **server CPU/RAM/disk monitoring**, **Prometheus-style alert logs**, and a **deterministic safety engine** that prevents unsafe automated cloud actions.

![Docker](https://img.shields.io/badge/Docker-Compose-2563eb?logo=docker&logoColor=white)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-0f766e?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Frontend-Next.js%2016-0b1220?logo=next.js&logoColor=white)
![Prometheus](https://img.shields.io/badge/Logs-Prometheus%20%2F%20PromQL-e6522c?logo=prometheus&logoColor=white)
![Clouds](https://img.shields.io/badge/Cloud-AWS%20%7C%20Azure%20%7C%20GCP-38bdf8)
![License](https://img.shields.io/badge/License-MIT-475569)

</div>

---

## Why this project?

When cloud spend spikes suddenly, engineers often don't know whether it came from:
- A runaway **AWS EC2 Auto Scaling** group or **NAT Gateway** egress,
- An **Azure AKS** pod memory leak triggering repeated node scale-ups, or
- An unpartitioned **GCP BigQuery** full-table scan running in staging.

Taking the wrong automated action (like killing a production node during an open incident) can cause an outage. **Agentic Cloud Cost Anomaly Investigator** gives DevOps & FinOps engineers one place to see spend anomalies, inspect server hardware/utilization, filter Prometheus-style logs, and verify every recommended action against hard deterministic policy rules.

> **Read-only safety guarantee:** AI agents investigate and explain. Deterministic code enforces the final verdict. No cloud resource is modified automatically.

---

## Key Features

- **Multi-Cloud Billing & Budget Tracking (`AWS`, `Azure`, `GCP`)** — Monthly spend vs budget, forecasts, active anomaly counts, idle resource counts, and top cost drivers per provider.
- **Server CPU, RAM & Disk Monitoring (`/servers`)** — Full instance specs (`vCPU`, `RAM GB`, `Disk GB/Type`, `OS`, `Region`, `Instance Type`, hourly/monthly USD burn) with color-coded utilization bars, cloud provider filters, and click-to-inspect Prometheus scrape targets + PromQL checks.
- **Prometheus-Style Metrics & Logs Explorer (`/logs`)** — Dark terminal log stream with severity filters (`ALL`, `ERROR`, `WARN`, `INFO`), cloud filters, live search, and one-click copyable PromQL query presets.
- **Multi-Agent Root-Cause Investigation** — Streams correlation, timeline reconstruction, failure analysis, reconciliation, read-only evidence search, competing hypotheses, and a code-based evidence critic that rejects hallucinated IDs or unsupported claims.
- **Deterministic Safety Engine** — Evaluates 7 policy checks before recommending `Auto-scale`, `Reconcile bill`, `Hold & inspect`, `Escalate FinOps`, or `No action`.
- **Role-Based Access Control (RBAC)** — Individual `Viewer`, `Operator`, `Admin`, and `Auditor` accounts with local demo sign-in or OpenID Connect (OIDC) SSO.
- **Observability Stack Ready** — Optional Prometheus, Grafana, Jaeger, and Kafka profiles included in `docker-compose.yml`.

---

## Screenshots

> Run `cd frontend && node ../scripts/capture_screenshots.mjs --clean` while the app is running at `http://localhost:3000` to automatically capture and replace all 22 images in `docs/images/`.

### Sign-in & Multi-Cloud Overview

| Structured Sign-in by Role | Overview Hero (Multi-Cloud Spend & Actions) |
| --- | --- |
| ![Sign-in page with role cards](docs/images/sign-in.png) | ![Overview hero showing anomalies and actions](docs/images/overview.png) |

| Cloud Billing & Budget (AWS / Azure / GCP) | Server CPU & Monitoring Preview |
| --- | --- |
| ![AWS Azure GCP cloud billing cards](docs/images/cloud-billing.png) | ![Server CPU and RAM preview on overview](docs/images/overview-monitoring.png) |

| Prometheus-Style Log Preview | Priority Anomalies Queue |
| --- | --- |
| ![Prometheus log preview on overview](docs/images/overview-logs.png) | ![Priority anomalies queue](docs/images/queue.png) |

| Usage Spike Volume & Sync Batches | Spend Flow Map (`/flow`) |
| --- | --- |
| ![Usage spike volume chart and batches](docs/images/volume.png) | ![Cloud spend flow visualization](docs/images/flow.png) |

### Server Monitoring & Prometheus Logs

| Server CPU, RAM & Disk Fleet (`/servers`) | Node Exporter Target & PromQL Detail |
| --- | --- |
| ![Server fleet monitoring with CPU RAM disk](docs/images/servers.png) | ![Selected server Prometheus scrape target](docs/images/server-detail.png) |

| PromQL Preset Cards (`/logs`) | Prometheus Terminal Stream (Filtered `ERROR`) |
| --- | --- |
| ![Copyable PromQL query presets](docs/images/logs.png) | ![Filtered Prometheus ERROR log stream](docs/images/logs-stream.png) |

### Anomalies, Incidents & Case Investigation

| Cost Anomalies Table (`/transactions`) | Shared Infrastructure Incidents (`/incidents`) |
| --- | --- |
| ![Cost anomalies list with AWS Azure GCP badges](docs/images/anomalies.png) | ![Shared infrastructure incidents](docs/images/incidents.png) |

| Single Anomaly Case Investigation | Cross-Service Event Timeline |
| --- | --- |
| ![Single anomaly case investigation](docs/images/case.png) | ![Cross-service event timeline](docs/images/timeline.png) |

### Safety Simulator, Evaluation, Audit & Roles

| Policy Safety Simulator (`/simulator`) | Scorecard & Red-Team Evaluation (`/evaluation`) |
| --- | --- |
| ![Safety policy simulator](docs/images/simulator.png) | ![Evaluation scorecard and attack checks](docs/images/evaluation.png) |

| Log Importer (`/import`) | Security Audit Log (`/audit`) |
| --- | --- |
| ![Synthetic log import page](docs/images/import.png) | ![Audit log showing role-attributed actions](docs/images/audit.png) |

| Read-Only Viewer Access | Mobile Responsive View |
| --- | --- |
| ![Viewer role read-only case view](docs/images/viewer.png) | ![Mobile sign-in view](docs/images/phone.png) |

---

## Quick Start (Docker Compose)

Each service has its own Dockerfile (`backend/Dockerfile` and `frontend/Dockerfile`).

```bash
git clone https://github.com/shubhamsharma39/agentic-cloud-cost-anomaly-investigator.git
cd agentic-cloud-cost-anomaly-investigator
docker compose up --build
```

| Service | URL | Default Port | Override Env Var |
| --- | --- | --- | --- |
| **Frontend Dashboard** | http://localhost:3000 | `3000` | `DASHBOARD_PORT` |
| **Backend API** | http://localhost:8000 | `8000` | `API_PORT` |
| **API Docs (Swagger)** | http://localhost:8000/docs | `8000` | `API_PORT` |
| **Health Check** | http://localhost:8000/health | `8000` | `API_PORT` |

Optional observability & streaming services:

```bash
docker compose --profile observability --profile streaming up --build
```

- **Grafana:** http://localhost:3001
- **Prometheus:** http://localhost:9090
- **Jaeger:** http://localhost:16686

---

## Run Without Docker (Local Dev)

Requires **Python 3.11+** and **Node.js 22+**.

**Terminal 1 — Backend API**

```bash
cp .env.example .env
uv venv --python 3.11 .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
uv pip install -r requirements.txt
uvicorn backend.main:app
```

**Terminal 2 — Frontend Dashboard**

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:3000**, select **Admin** (or any role), and explore:
1. **`/`** — Multi-cloud billing overview, server preview, Prometheus log tail, and live anomaly investigation.
2. **`/servers`** — AWS, Azure & GCP server CPU/RAM/disk configs and click-to-inspect PromQL targets.
3. **`/logs`** — Prometheus-style logs, level/cloud filters, search, and copyable PromQL presets.
4. **`/transactions`** — Filterable cost & usage anomalies with cloud provider badges.
5. **`/simulator`** — Test whether unsafe automated actions can bypass the deterministic safety engine.

---

## Architecture

```mermaid
flowchart LR
    L[Cloud Billing &<br/>Exporter Logs] --> C[Event Correlation]
    C --> F[Timeline, Failure &<br/>Reconciliation Agents]
    F --> E[Read-Only<br/>Evidence Search]
    E --> R[Root-Cause<br/>Hypotheses]
    R --> K{Evidence Critic}
    K -- rejected --> R
    K -- approved --> S[[Deterministic<br/>Safety Engine]]
    S --> H[DevOps / FinOps<br/>Engineer Decision]
```

- **Backend:** FastAPI, SQLAlchemy (async), SQLite (local default) / PostgreSQL 17, Redis 8 (optional), LangGraph / Pydantic AI, optional Google Gemini (`GEMINI_API_KEY`).
- **Frontend:** Next.js 16 (App Router, Turbopack), React 19, TypeScript, Tailwind CSS v4, Motion, WebGL background.
- **Safety:** 7 mandatory checks enforce `policy_version` from `data/policies/recovery_policy.json`.

---

## Roles & Permissions

| Role | Access |
| --- | --- |
| **Viewer** | View cloud spend, server monitoring, Prometheus logs, flow map, and anomalies |
| **Operator** | Everything in Viewer + run investigations and record FinOps decisions |
| **Admin** | Everything in Operator + import logs, reload datasets, live outage simulations, and evaluations |
| **Auditor** | Read and export the security audit log only |

---

## Configuration (`.env`)

Everything is optional — with defaults, the app runs on **SQLite**, **in-memory locks**, **rule-based reasoning**, and **local demo accounts**.

| Variable | Default / Behavior |
| --- | --- |
| `DEMO_ACCOUNTS` | `true` in Docker Compose & `.env.example` for local sign-in |
| `GEMINI_API_KEY` | Optional — when unset, deterministic rules handle reasoning |
| `WORKFLOW_ENGINE` | `langgraph` (default) or `pydantic_ai` |
| `DATABASE_URL` | Defaults to local SQLite; set PostgreSQL URL for multi-service mode |
| `REDIS_URL` | Optional — enables distributed locks & cache |
| `KAFKA_BOOTSTRAP_SERVERS` | Optional — enables streaming event ingestion |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | Optional — exports OpenTelemetry traces to Jaeger |
| `OIDC_ISSUER` / `OIDC_CLIENT_ID` | Optional — enables SSO (set `DEMO_ACCOUNTS=false`) |

---

## Capture Fresh Screenshots

With the app running at `http://localhost:3000`:

```bash
cd frontend
npx playwright install chromium   # first time only
node ../scripts/capture_screenshots.mjs
```

This removes outdated images in `docs/images/` (when `--clean` is passed) and saves fresh high-resolution screenshots for every section directly into `docs/images/`:

```bash
node ../scripts/capture_screenshots.mjs --clean
```

---

## Project Structure

```text
agentic-cloud-cost-anomaly-investigator/
├── backend/
│   ├── Dockerfile            # Standalone backend image
│   ├── agents/               # Multi-agent investigation, critic & copilot
│   ├── correlation/          # Union-Find event correlation & incident grouping
│   ├── reconciliation/       # Usage vs billing consistency checks
│   ├── safety/               # Deterministic 7-check policy engine
│   ├── workflows/            # LangGraph & Pydantic AI orchestration
│   ├── auth/                 # Demo accounts, OIDC SSO & RBAC
│   ├── services/             # Database, Redis, Kafka, telemetry, LLM
│   └── api/                  # REST & streaming endpoints
├── frontend/
│   ├── Dockerfile            # Standalone Next.js production image
│   ├── app/                  # App Router pages (/servers, /logs, /flow, etc.)
│   ├── components/           # Dashboard UI, ServerFleet, PrometheusLogs, Hero
│   └── lib/                  # Cloud domain model, formatting, API client & types
├── data/                     # Recovery policy, event schema & synthetic generator
├── observability/            # Prometheus & Grafana provisioning
├── scripts/
│   └── capture_screenshots.mjs
├── tests/                    # Pytest unit, API, auth & safety tests
├── docker-compose.yml        # Full stack orchestration
└── README.md
```

---

## Tests & Evaluation

```bash
pytest                                                # Unit, API, auth & safety tests
python -m backend.evaluation                          # Accuracy, missing-log & attack scorecard
python -m data.synthetic.generator --dataset batch    # Generate synthetic log files
```

---

## License

[MIT](LICENSE)
