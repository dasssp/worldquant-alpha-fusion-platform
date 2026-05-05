# Architecture

## Goal

Turn the current script-first workflow into a knowledge-driven web-operated system.

## Layers

1. Knowledge layer (`wiki/`)
- Research summaries
- Pattern knowledge
- Repair strategies
- Template expansion roadmap

2. Template layer (`alpha-fusion-platform/config`)
- Structured templates
- Dataset registry and semantic families

3. Validation layer (`backend/validator.py`)
- Field/type checks
- Region/universe/delay checks
- Unit safety checks (e.g. `log(volume)` block)
- Candidate gate before simulation

4. Domain and repository layer (`backend/domain/`, `backend/repositories/`)
- Centralized lifecycle statuses in `domain/statuses.py`
- SQL query/write boundaries in repositories
- Streamlit and API code do not issue direct SQL

5. Service layer (`backend/services/`, `backend/pipeline.py`)
- Generate and validate candidates
- Queue jobs
- Run simulation batches (dry mode now, live mode later)
- Stage pruning, round filtering, promotion, submission checks, reports
- `PipelineService` remains a compatibility facade over the split services

6. Fact layer (`backend/database.py`, sqlite)
- Candidate lifecycle states
- Simulation jobs
- Backtest metrics
- Repair queue and submission checks

7. API layer (`backend/api/`)
- FastAPI entrypoint: `backend.api.main:app`
- Dependency assembly in `backend/api/deps.py`
- Thin route modules call services/repositories only
- Provides `/health`, `/summary`, batches, generation, rounds, results, submission, and reports endpoints
- Auth/session routes keep BRAIN sessions in FastAPI process memory only

8. Web control layer (`apps/alpha_dashboard/app.py`)
- Bootstrap templates
- Generate/validate/store
- Queue and run
- Observe statuses and jobs
- Uses local services directly by default
- Optional HTTP mode reads selected dashboard data from FastAPI without moving write actions yet

## Auth/session model

`POST /auth/brain/login` creates a `BrainAPIClient` with the submitted credentials and, on success, stores the logged-in client in the FastAPI `AppContext`.

The password is not persisted to SQLite, not written to logs, and is discarded with process memory. `POST /auth/brain/logout` replaces the client with an empty unauthenticated client.

Live operations continue to check `ctx.brain_client.is_ready()` before running.

## Streamlit modes

Streamlit supports three modes:

- Local service mode: default, reads directly from local repositories/services.
- FastAPI HTTP mode: reads summary, templates, batches, results, round logs, repair queue, submission checks, jobs, recent errors, and candidate lists through the API.
- FastAPI full HTTP mode: routes the main control actions through FastAPI, including generation, queueing, backtests, round filters/promotions, threshold updates, repair queue building, submission checks, reports, and BRAIN login/logout.

The local mode remains available as a compatibility fallback while the API contract matures toward a React / Next.js frontend.

## React / Next.js frontend

The `frontend/` app is the API-first interface for the platform. It does not import backend Python modules and does not read SQLite directly.

Frontend responsibilities:

- Render dashboard metrics, status counts, results, candidates, jobs, repair queue, submission checks, and ranking.
- Trigger generation, queueing, backtests, round filters/promotions, threshold updates, repair queue building, submission checks, report generation, and BRAIN login/logout via FastAPI.
- Keep API base URL configurable from the sidebar.

Backend responsibilities remain in FastAPI services/repositories. Streamlit stays as a compatibility console until the React UI fully replaces daily operations.

## Candidate lifecycle

`generated -> queued -> check_ready / repair_needed`

Round flow adds:

`generated -> stage1_ready -> queued -> round_done -> round_promoted`

`rejected` is terminal unless regenerated via repair flow.

## API startup

```bash
cd /Users/zghangyu/Desktop/zy/alpha-fusion-platform
uvicorn backend.api.main:app --reload
```

The API keeps SQLite and the existing BRAIN client. It is an interface layer for future frontends; Streamlit can optionally read through HTTP but is not forced through HTTP.

## Why this design

- Keeps original project untouched
- Moves operational control to web
- Keeps scripts as execution engines
- Makes experiments auditable through database records
- Aligns with your AGENTS.md rule: knowledge and experiment layers stay separated
