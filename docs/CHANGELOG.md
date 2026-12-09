# Changelog

Every change to MedRelay, newest first. Times are IST on 9 Dec 2026. Status lives in
`PROGRESS.md`, the reasons behind choices in `DECISIONS.md`.

## 13:05 — Change log started
- Added this file and a rule in `CLAUDE.md`: every change is recorded here.

## 13:00 — Google Cloud project created; billing deferred
- Created GCP project `medrelay-dada` (display name "MedRelay - DADA"); gcloud config set to
  this project and region `asia-south1`.
- Enabling Cloud Run / Cloud Build / Artifact Registry failed: Google requires a billing account
  ("Billing must be enabled for activation of service(s)").
- The user declined to set up billing (UPI Autopay mandate). No billing account was created and
  nothing was charged. Decision: finish the app first, choose hosting later (Cloud Run if billing or
  credits become available; otherwise a no-billing host).

## 12:55 — Build agents restarted on C:
- Relaunched the wave-1 multi-agent build (workflow `medrelay-build-wave1b`): backend slices
  `sim`, `engines-1`, `engines-2`, `insights` (each built, then independently reviewed) and the
  frontend chain (`fe-core` → `fe-command`, `fe-workflow`, `fe-insight` → `fe-verify`).
  Agents continue from the partial files of the interrupted 10:04 run.

## 12:45 — Project moved from `F:\MedRelay` to `C:\Users\Andry\Projects\medrelay`
- Copied all files and git history (F: is exFAT: git ownership errors and slow tooling).
- Recreated the Python 3.11.9 venv from `backend/requirements*.txt`; installed frontend packages
  (234 packages) and generated `frontend/package-lock.json`.
- Verified: all backend code compiles; foundation tests pass; git history intact.
- Commits `b1e51ab` (platform files + partial slice work) and `452b610` (move recorded in
  `DECISIONS.md` D1; added `.gitattributes` to keep LF line endings).
- Emptied `F:\MedRelay`, leaving only a `CLAUDE.md` / `MOVED-TO-C.md` pointer to the new folder.

## 10:20 — Build agents interrupted
- The Claude Code session ended at about 10:20, stopping the 10:04 build agents mid-task. Their
  partial files were kept: `backend/app/engines/{validate,forecast,risk,expiry,surplus,spikes,redistribute}.py`,
  `backend/app/engines/explain/{facts,numeric_guard,render}.py` + EN templates,
  `backend/app/services/transfers.py`, `backend/app/sim/{catalogue,demand,network,stock}.py`,
  `backend/app/tests/engines1/synth.py`, and the frontend scaffold (`frontend/`: package.json,
  vite config, `src/api/{client,hooks,types}.ts`, `src/stores/{auth,ui}.ts`, `src/lib/*`, `src/index.css`).

## 10:05–10:15 — Platform and deployment files
- `Dockerfile` (multi-stage: Node 24 builds the SPA; python:3.11-slim runs FastAPI, serves the SPA,
  and seeds + pre-computes the database at build time), `.dockerignore`, `.gcloudignore`.
- `.env.example`, MIT `LICENSE`, `README.md` draft (features, technical depth, architecture
  diagram, demo accounts, run/deploy, future work, simulated-data disclaimer).
- `scripts/dev.ps1` (local dev), `scripts/deploy.ps1` (Cloud Run deploy; generates JWT_SECRET
  without printing it), `scripts/test.ps1` (quality gate), `scripts/smoke.py` (plan 14.4 smoke test).
- gcloud CLI signed in; no billing account found on the Google account.

## 10:04 — First multi-agent build launched (interrupted at 10:20, see above)

## 09:50–10:02 — Foundation (commit `3ccdedc`)
- Read the plan; created `CLAUDE.md`, `docs/PROGRESS.md`, `docs/DECISIONS.md` (D1–D8),
  `docs/API.md` (API contract shared by all slices and the frontend), copied the plan to
  `docs/MedRelay-Plan.pdf`.
- Backend: pinned dependencies (`uv pip compile` → `requirements.txt`, `requirements-dev.txt`),
  `pyproject.toml` (pytest/ruff/mypy config).
- `app/db/models.py`: full data model (plan 5.1) incl. incoming shipments, signals, outbreak ground
  truth, settings. `app/db/session.py`: engine, sessions, seed copy and "Reset demo".
- `app/core/config.py` (settings), `security.py` (argon2 + JWT), `rbac.py` (roles, permissions,
  facility scope, auth dependencies).
- `app/db/demo_accounts.py`: the six fictional demo accounts (plan 9).
- `app/engines/pipeline.py` (10-step pipeline with run_id, graceful skip/error, pruning),
  `params.py` (plan 12.3 defaults, DB overrides), `common.py` (sim date, deterministic RNG, lead times).
- `app/services/audit.py`; routers `auth`, `engine`, `settings`; `app/api/v1/refs.py` serializers;
  `app/main.py` (auto-registered routers, health, SPA serving with client-route fallback).
- Tests: `app/tests/conftest.py` (isolated temp DBs), `test_foundation.py` (3 passing).
