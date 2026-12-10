# MedRelay: notes for coding assistants

Read these first: [`README.md`](README.md) (what MedRelay does and why), [`ARCHITECTURE.md`](ARCHITECTURE.md)
(layers, request path, pipeline contract, data model) and [`CONTRIBUTING.md`](CONTRIBUTING.md) (setup, commands,
extension contracts, product rules, quality gates). The API contract is [`docs/API.md`](docs/API.md).

## Rules that always apply

1. **Simulated data only.** Fictional people and facilities; every page shows the "SIMULATED DATA" ribbon.
2. **Every number on screen comes from the backend.** No hard-coded KPIs; the impact page says "simulation".
3. **People decide.** Engines propose, authorised roles approve, and every action is written to the audit log.
4. **Safety first.** Never take a donor below its safety stock, never send stock that expires before use, enforce
   the cold-chain rules, and give no clinical advice or therapeutic substitution.
5. **No API key needed.** Explanations fall back to templates; Gemini is optional and sits behind the numeric guard.
6. **Secrets stay out of the repository.** They live in `.env` or the host's environment variables, and are never
   committed or printed. Demo accounts work only when `DEMO_MODE=true`.
7. **Reproducible.** Versions are pinned (`backend/requirements*.txt`, `frontend/package-lock.json`), the simulation
   is seeded, and paths use `pathlib`.
8. **Tested.** Every change comes with tests and passes the gates in `CONTRIBUTING.md` (`scripts/test.ps1` runs them
   all); skipped tests are reported, not hidden.
9. **Logged.** Every change gets an entry in `docs/CHANGELOG.md` (newest first, IST); `docs/PROGRESS.md` (status) and
   `docs/DECISIONS.md` (reasons) stay current. Public docs contain no local paths or secrets.

## Where things live

- `backend/app/api/v1/<name>.py`: thin routers, registered through `ROUTER_MODULES` in `backend/app/main.py`.
- `backend/app/services/`: multi-step workflows (transfer lifecycle, CSV uploads, PDFs) and `write_audit`, which
  every audited state change calls.
- `backend/app/engines/`: pipeline steps exposing `run_step(ctx) -> dict`, listed in `STEPS` in
  `backend/app/engines/pipeline.py`.
- `backend/app/db/models.py`: the data model; additive changes only.
- `backend/app/core/`: configuration, security, access control and HTTP middleware.
- `backend/app/sim/`: the seeded district simulator.
- `backend/app/tests/<domain>/`: backend tests, grouped by domain.
- `frontend/src/`: React + TypeScript + Tailwind; every string through i18next (English and Tamil).
- `e2e/`: Playwright end-to-end tests.
