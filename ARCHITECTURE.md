# Architecture

MedRelay is one deployable unit: a FastAPI backend that also serves the built React single-page app, with SQLite
storage. All data is simulated. This page describes how the code is organised and the contracts that keep it that
way; [`CONTRIBUTING.md`](CONTRIBUTING.md) has the commands and the rules for changes.

## Repository layout

```
backend/app/   api/v1 (HTTP routers) · core · services · engines · sim · db · tests (one folder per domain)
backend/tools/ standalone measurement scripts (python -m tools.<name>), not collected by pytest
frontend/src/  app (routes) · pages · components (one folder per feature, plus ui/ and layout/) · api (typed client
               and hooks) · i18n (English and Tamil) · stores · lib
e2e/           Playwright end-to-end tests
scripts/       dev, test, coverage, security scan, benchmark, problem-statement check, smoke test
docs/          problem-statement coverage, API, engine write-ups (engines/), evaluation evidence (evaluation/),
               deployment, decisions, change log
```

## Backend layers

| Layer | Folder | Responsibility |
|---|---|---|
| HTTP API | `app/api/v1/<name>.py` | One router per area. Thin: authentication and permission dependency, facility-scope check, a call to an engine or a service, serialisation |
| Core | `app/core/` | Settings from the environment (`config.py`), JWT and argon2 (`security.py`), roles and permissions (`rbac.py`), middleware (security headers, CSP, body limit), login rate limit |
| Services | `app/services/` | State-changing workflows with an audit trail: the transfer lifecycle, CSV uploads, the hash-chained audit log, PDFs |
| Engines | `app/engines/` | The analytics pipeline steps, plus route bundling, the copilot, explanations and forecast evaluation |
| Simulator | `app/sim/` | The deterministic simulated district: network, catalogue, 365-day history, time machine, scenarios, impact replay |
| Data | `app/db/` | SQLAlchemy models (the shared contract), sessions, the seed builder, demo accounts |

Dependencies point down the table. Routers call services, engines and the simulator; services, engines and the
simulator read and write through `app/db` and read settings from `app/core`. No engine, service or simulator module
imports a router.

## Request path

1. The browser calls `/api/v1/...` with a bearer token (the SPA is served from the same origin).
2. The middleware adds the security headers and the Content-Security-Policy, rejects bodies over the size limit and
   turns unhandled errors into `500 {"detail": "Internal error"}` without internals.
3. The route's dependencies decode the JWT (`get_current_user`) and check the permission or role the route
   needs; the handler then applies the pharmacist's facility scope.
4. The router calls an engine or a service. Every state change writes `audit_log` through `services/audit.py` (`write_audit`); multi-step workflows (transfer
   lifecycle, CSV uploads, PDFs) live in `services/`.

## Router registration

`app/main.py` imports every module named in `ROUTER_MODULES` and includes its `router` under `/api/v1`. A router
that fails to import is listed in `GET /api/v1/health` (`routers_failed`, exception type only) instead of taking the
API down. A new router is a new module `app/api/v1/<name>.py` with `router = APIRouter(prefix=...)`, added to
`ROUTER_MODULES` (append it: `/health` lists the routers in that order).

## Engine pipeline

`app/engines/pipeline.py` runs `STEPS` in order: validate, forecast, risk, expiry, surplus, spikes, optimise,
procure, explain, notify.

- **Contract.** Each step module exposes `run_step(ctx: PipelineContext) -> dict`. A step reads the database (and
  `ctx.cache`), writes its own tables tagged with `ctx.run_id`, and returns a small JSON summary.
- **Isolation.** Each step runs inside a SAVEPOINT. An exception is recorded as `status: "error"` and the later
  steps still run; the run then ends as `PARTIAL`.
- **Determinism.** Randomness comes only from `rng_for(...)`, seeded by name and simulated date, so the same inputs
  give the same outputs. Wall-clock times are reported as metadata only.
- **Retention.** Output tables keep the last `KEEP_RUNS = 3` runs.

Every number shown in the UI can be traced to the run that produced it (`GET /api/v1/trace/...`).

## Data model

- `app/db/models.py` is the shared contract and changes additively only: new tables and columns, never renames.
- Engine outputs are keyed by `run_id`.
- `transfer_proposals` holds a proposal and the transfer it becomes, as one state machine
  (`app/services/transfers.py`): PROPOSED → APPROVED → DISPATCHED → IN_TRANSIT → RECEIVED → CLOSED. A proposal can
  also end as REJECTED, CANCELLED, EXPIRED_PROPOSAL or SUPERSEDED, and an approved transfer can be CANCELLED.
- `stock_ledger` is the source of truth for stock: per batch, the ledger sum equals `batches.qty_on_hand`.
- Simulated dates (`*_date`) and wall-clock timestamps (`*_at`, `ts`) are kept apart.

## Frontend

- Vite, React and strict TypeScript. Routes are lazy-loaded (`src/app/routes.tsx`).
- `src/api/` holds the typed API client and the TanStack Query hooks; components never call `fetch` directly.
- Every number on screen comes from the API; the frontend computes no KPI of its own.
- UI strings live in i18next resources in English and Tamil, with the same keys in both languages.
- Shared building blocks live in `components/ui/` (buttons, cards, dialogs, tabs, states) and
  `components/layout/` (the app shell); the colour, spacing and motion tokens are CSS variables in `src/index.css`.

## Deployment

One Docker image (`Dockerfile`): Node builds the SPA, `python:3.11-slim` runs FastAPI as an unprivileged user, and
the seed database with a complete engine run is built into the image. The live demo runs on Render from
`render.yaml`; see [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).
