# MedRelay — rules for every session

**Goal:** AI medicine-supply intelligence platform (predict stockouts, expiry, propose transfers for
human approval, plan procurement, explain why). Spec: the implementation plan `docs/MedRelay-Plan.pdf` (local only, not published; refer to its section
numbers). API contract: `docs/API.md`. Progress: `docs/PROGRESS.md`. Decisions: `docs/DECISIONS.md`.

**Deadline:** **10 Dec 2026, 17:00 IST** (event page "Ending Date 10/12/2026 05:00 PM IST"). Target: deployed + public repo by ~14:00, submitted by ~16:30.
Needs: a public GitHub repo, a deployed link (organisers confirmed Vercel + Render/Netlify is fine: frontend on Vercel, backend Docker on Render free), and the user's LinkedIn PROFILE link (post optional).
Scoring (official): HIGH impact = Code Quality (structure, readability, maintainability) and Problem Statement Alignment (root challenge, user needs, core objectives); MEDIUM = Security, Efficiency; LOW = Testing, Accessibility. README must explain: chosen vertical, approach and logic, how the solution works, assumptions. Shortlisting: innovation, functionality, creativity, problem-solving approach, overall execution.
A working deployed demo beats an unfinished feature.

**New session? Get context first:** read `.claude-history/SESSION-NOTES.md` (local only, git-ignored: the
user's preferences, timeline, current state, how to resume), then `docs/PROGRESS.md` and `docs/CHANGELOG.md`.
The full chat is in `.claude-history/CHAT-HISTORY.md`; refresh it with
`python -I .claude-history/tools/export_history.py`. Never commit or publish `.claude-history/`.

## Hard rules (plan Section 12)
1. Simulated data only; fictional people/facility names; "SIMULATED DATA" ribbon on every page.
2. Every UI number is computed by the backend; no hard-coded KPIs; impact page says "simulation".
3. Human in the loop: engines propose; only authorised roles approve; every action audited.
4. Never drop a donor below its safety stock; never send stock that expires before use; cold-chain
   rules enforced; no clinical advice or therapeutic substitution.
5. Works with NO API keys (template explanations). Gemini optional behind the numeric guard.
6. argon2 hashing, JWT expiry, RBAC on every endpoint; demo accounts only when DEMO_MODE=true;
   secrets only in `.env` / Cloud Run env vars — never committed, never printed.
7. Windows-first (PowerShell, pathlib), pinned versions (`backend/requirements*.txt`), seeded sim.
8. Tests with every step; do not move on with failing tests; report skipped tests honestly.
9. Commit locally per step; push only after the user's one-time "go-ahead to publish".
10. Record EVERY change in `docs/CHANGELOG.md` (newest first, IST time, what changed and where);
    keep `docs/PROGRESS.md` (status) and `docs/DECISIONS.md` (why) current. The project lives
    only in `C:\Users\Andry\Projects\medrelay` (F:\MedRelay is an empty pointer folder).

## Layout and commands
- Backend: `backend/` (FastAPI, SQLAlchemy 2, SQLite). Python: `backend\.venv\Scripts\python.exe`.
  Tests: `cd backend; .venv\Scripts\python.exe -m pytest app/tests/<area> -q`.
  Shared contract files: `app/db/models.py` (additive changes only), `app/engines/pipeline.py`
  (step modules expose `run_step(ctx) -> dict`), `app/engines/common.py`, `app/engines/params.py`,
  `app/core/rbac.py`. Routers live in `app/api/v1/<name>.py` with `router = APIRouter(prefix=...)`
  and are auto-registered by `app/main.py` (ROUTER_MODULES).
- Frontend: `frontend/` (Vite + React + TS + Tailwind). Dev proxy `/api` -> `http://127.0.0.1:8000`.
- Seed: `python -m app.db.seed_demo --out data/seed.db` (also runs the pipeline).
- gcloud: `C:\Users\Andry\AppData\Local\Google\Cloud SDK\google-cloud-sdk\bin\gcloud.cmd` (full path).
