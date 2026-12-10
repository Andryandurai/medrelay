# Contributing to MedRelay

Thank you for helping. This guide covers the setup, the commands, the contracts that keep the code base modular,
the product rules every change must respect, and the checks a change has to pass. How the code is organised is
described in [`ARCHITECTURE.md`](ARCHITECTURE.md).

## Set up

Requirements: Python 3.11, Node 20.19 or later. Dependencies are pinned (`backend/requirements*.txt`,
`frontend/package-lock.json`); do not change a version in a feature change.

Windows (PowerShell):

```powershell
copy .env.example .env      # DEMO_MODE=true; GEMINI_API_KEY is optional
scripts\dev.ps1             # venv and dependencies, seed if missing, API on :8000 and Vite on :5173
```

Linux or macOS:

```sh
cp .env.example .env
cd backend
python3.11 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python -m app.db.seed_demo --out data/seed.db    # simulated district plus a full engine run
uvicorn app.main:app --port 8000 --reload        # API; copies the seed to the working database on first start
# in a second terminal, from the repository root:
cd frontend && npm ci && npm run dev             # http://localhost:5173, proxies /api to :8000
```

## Commands

| Task | Command (from the folder shown) |
|---|---|
| Every CI gate locally (Windows) | `scripts\test.ps1` (add `-E2E` for Playwright, `-SkipFrontend` for the backend only) |
| Backend tests | `backend/`: `python -m pytest app/tests -q` (one domain: `app/tests/<folder>`) |
| Backend branch coverage | `scripts\coverage.ps1`, or `backend/`: `python -m pytest app/tests --cov --cov-config=.coveragerc` |
| Lint, types and security lint | `backend/`: `python -m ruff check app`, `python -m mypy app`, `python -m bandit -ll -q -r app -x app/tests` |
| Backend format check | `backend/`: `python -m ruff format --check app` (`python -m ruff format app` applies it) |
| Frontend lint and format | `frontend/`: `npm run lint`, `npm run format:check` (`npm run format` applies it) |
| Frontend types, tests and build | `frontend/`: `npm run typecheck`, `npx vitest run --coverage` (as in CI; fails below 86 % of lines), `npm run build` |
| End-to-end tests | `e2e/`: `npx playwright test`, with the backend serving the built app on :8000 (see `e2e/README.md`) |
| Rebuild the seed database | `backend/`: `python -m app.db.seed_demo --out data/seed.db` |
| Problem-statement matrix | repository root: `python scripts/verify_problem_statement.py` |
| Security scans (Windows) | `scripts\security_scan.ps1` |
| Smoke test of a deployment | `python scripts/smoke.py https://<your-app>.onrender.com` |

Optional: `pre-commit install` runs the lint and format checks before each commit (`.pre-commit-config.yaml`; the
hooks only check, they never rewrite files). Editor settings are in `.editorconfig`.

## Extension contracts

- **Pipeline steps.** A new engine step is a module with `run_step(ctx: PipelineContext) -> dict`, listed in
  `STEPS` in `backend/app/engines/pipeline.py`. It writes only its own tables, tags every row with `ctx.run_id`,
  takes randomness only from `rng_for(...)`, and returns a small JSON summary.
- **Routers.** A new API area is a module `backend/app/api/v1/<name>.py` with `router = APIRouter(prefix=...)`,
  appended to `ROUTER_MODULES` in `backend/app/main.py`. Every route declares who may call it (the signed-in-user
  dependency, plus a permission or role dependency where needed) and applies the facility scope for pharmacists; the access-control matrix test fails for a route
  without a policy entry. Document the route in `docs/API.md`.
- **Data model.** `backend/app/db/models.py` changes additively only: new tables and columns, never renames or
  type changes. Stock changes go through `stock_ledger`.
- **State changes.** Every state change writes `audit_log` through `write_audit` (`backend/app/services/audit.py`);
  multi-step workflows (transfer lifecycle, CSV uploads, PDFs) live in `backend/app/services/`; routers stay thin.
- **UI strings.** Every visible string goes through i18next, in English and Tamil with the same keys. Every number
  on screen comes from the API.

## Product rules

These rules are part of the product, not preferences. A change that breaks one is not merged.

1. **Simulated data only.** Facilities, people, stock and consumption are fictional, and every page shows the
   "SIMULATED DATA" ribbon. Never add real patient or hospital data.
2. **People decide.** Engines only propose. Authorised roles approve, every action is written to the audit log, and
   the time machine never approves on anyone's behalf.
3. **Never below safety stock.** A transfer never takes a donor below its own safety stock and never sends stock
   that expires before it can be used.
4. **Cold chain.** Cold-chain medicines move only on cold-chain routes within the transit limit.
5. **No clinical advice.** No dosing advice and no therapeutic substitution, in the UI, the explanations or the
   copilot.
6. **Works without API keys.** Explanations fall back to templates and the copilot to rule-based understanding. An
   optional LLM only phrases the text, behind the numeric guard that rejects any number not present in the facts or
   the tool results.
7. **Secrets stay out of the repository.** Use `.env` locally and the platform's secret store in deployment; never
   log or print a secret. Demo accounts work only while `DEMO_MODE=true`.

## Quality gates

CI (`.github/workflows/ci.yml`) runs on every push and pull request, and a change is ready when all of these pass:

- **Backend:** `ruff check` and `ruff format --check`, `mypy` (configuration in `backend/pyproject.toml`), `bandit`
  on application code, and the full pytest suite.
- **Coverage:** the suite under branch coverage; CI fails below 90 % (`--cov-fail-under=90`).
- **Frontend:** ESLint (with the jsx-a11y rules) and Prettier checks, `tsc`, Vitest with its line-coverage gate
  (86 %, set in `frontend/vite.config.ts`) and the production build.

The Playwright end-to-end tests, including the axe-core accessibility sweep, are not in CI: they drive the
installed Microsoft Edge against a served build. Run them locally with `scripts\test.ps1 -E2E` or as described in
`e2e/README.md`.

Rules for tests:

- Add or update tests with every change; a bug fix comes with a test that fails without it.
- Tests are grouped by domain under `backend/app/tests/<domain>/`. A new test goes into the folder of the behaviour
  it checks.
- Never weaken an assertion to make a test pass, and report skipped tests honestly.
- Engine results are deterministic: the same seed must give the same outputs.

## Documentation and change log

- `docs/CHANGELOG.md`: every change, newest first, with the date and time and what changed where.
- `docs/DECISIONS.md`: why a design choice was made.
- `docs/PROGRESS.md`: the current status.
- `docs/API.md`: the endpoints, with the permission each one requires.

Commit messages are short and imperative and name the area: `<type>(<area>): <summary>`, where the type is one of
`feat`, `fix`, `refactor`, `test`, `docs`, `style` or `chore`.
