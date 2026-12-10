# MedRelay — stop medicine stockouts before they happen

> **All data in this project is simulated.** Facilities, people, stock and consumption are fictional.
> No patient data, no real hospital records. Impact figures are simulated outcomes on simulated data.

MedRelay is an AI-powered medicine supply intelligence platform for a district health network. It
**predicts** which medicine will run out where and when (with a confidence range), **finds** surplus
and near-expiry stock, **proposes** safe transfers between facilities for human approval, **plans**
procurement for what remains short, and **explains** every recommendation in plain English or Tamil.

- **Live demo:** https://medrelay-4rir.onrender.com (one-click demo accounts and a 3-minute guided demo on the login page; the free server may take ~1 minute to wake up)
- **Challenge:** Essential Medicine Stockouts Before They Happen

## The problem

A patient needs an essential medicine and the pharmacy shelf is empty, while a health centre a few
kilometres away holds stock that will expire unused. Nobody can see it, predict it, or coordinate it.

## What it does

| Feature | How |
|---|---|
| Predictive stockout intelligence | Per facility × medicine demand forecast; Monte Carlo stockout date range (P10–P90); risk levels with lead-time-aware alerts |
| Expiry intelligence | First-expiry-first-out (FEFO) projection per batch: units and ₹ that will expire unused, with an action (use first / transfer / return / write off) |
| Smart redistribution | OR-Tools CP-SAT optimiser matches surplus to need under shelf-life, cold-chain, distance and donor-safety-stock constraints; a constraint checklist on every proposal |
| Procurement planning | Max–min inventory policy with safety stock, run after redistribution, with a VED/ABC-prioritised budget |
| AI decision intelligence | Facts → template → optional Gemini rewrite behind a numeric guard (the LLM cannot invent numbers); daily AI briefing |
| Human in the loop | Propose → approve/reject → dispatch → receive, with an audit log and printable transfer notes |
| Learn | Time machine, scenario lab (outbreak, supplier delay, flood, cold-chain failure, data gap), impact simulator |

**Scenario 0** reproduces the challenge's own example table (Facilities A/B/C × Medicines X/Y/Z):
A is critical on X and B is critical on Y; MedRelay proposes B→A for X (using B's soon-expiring
batch first), A→B for Y, and C's near-expiry Z to B, without any donor dropping below its safety stock.

## Technical depth

| Engine | Technique | Validation |
|---|---|---|
| Demand forecasting | ADI/CV² demand classification → Holt-Winters (smooth) or Croston-SBA / TSB (intermittent); seasonal-naïve baseline; empirical quantile bands | Rolling-origin backtest: MASE, WAPE, P90 coverage, share beating the baseline (Models page) |
| Stockout risk | Monte Carlo (1,000 demand paths × 60 days) including incoming stock | Monotonicity tests; the time machine shows predictions coming true |
| Expiry | FEFO consumption projection per batch | Property tests (never negative, never above on-hand) |
| Redistribution | CP-SAT constraint program: shortfall × VED, waste, trip cost; shelf-life, cold-chain, distance, donor-safety, min-quantity constraints; greedy fallback | Property tests; constraint checklist re-validated on approve and edit |
| Procurement | Max–min with safety stock z·σ·√L; budget filled V → E → D, then ABC | Purchase quantity falls when transfers cover the need (test) |
| Explanations | Facts JSON → Jinja templates (EN/TA) → optional Gemini rewrite with numeric guard and cache | Guard test with a fabricated number |
| Outbreak signal | Spike detection + spatial clustering (≥3 facilities within 15 km in 5 days) | Precision/recall against simulator ground truth |

## Architecture

```mermaid
flowchart LR
  U[Users: Drug Officer · Supply Officer · Pharmacists · Warehouse · Auditor] -->|HTTPS + JWT| SPA[React + TypeScript SPA]
  SPA -->|REST /api/v1| API[FastAPI · RBAC · audit]
  API --> ENG[Engine pipeline]
  subgraph ENG[Engine pipeline per simulated day]
    V[Validate] --> F[Forecast] --> R[Monte Carlo risk] --> E[FEFO expiry] --> S[Surplus] --> SP[Spikes] --> O[CP-SAT optimiser] --> P[Procurement] --> X[Explain] --> N[Notify]
  end
  API --> DB[(SQLite: seeded + pre-computed at image build)]
  API --> SIM[Simulator: network · demand · time machine · scenarios]
  X -. optional, guarded .-> G[Gemini API]
  subgraph CR[Google Cloud Run · one container]
    SPA
    API
    DB
  end
```

## Demo accounts (password `Demo@12345`, demo mode only)

| Login | Persona | Shows |
|---|---|---|
| admin@medrelay.demo | Dr. Kavya Raman, District Drug Officer | Everything; approvals above threshold; time machine; scenario lab; impact; audit |
| officer@medrelay.demo | Arun Prakash, District Supply Officer | Approves transfers under the threshold; procurement planner; AI briefing |
| pharmacist.a@medrelay.demo | Fathima S., Facility A (District HQ Hospital) | Medicine X critical; requests transfers; confirms receipt |
| pharmacist.b@medrelay.demo | Ravi K., Facility B (CHC) | Donor side: near-expiry X batch; dispatches; Y critical |
| warehouse@medrelay.demo | Selvi M., Warehouse Manager | Warehouse stock, lead times, PO fulfilment |
| auditor@medrelay.demo | N. Iyer, Auditor | Read-only everything + full audit log |

## Run locally (Windows, no Docker needed)

```powershell
copy .env.example .env          # DEMO_MODE=true; GEMINI_API_KEY optional
scripts\dev.ps1                 # venv, install, seed, API on :8000 + Vite on :5173
# open http://localhost:5173 and click a demo account
```

Tests: `scripts\test.ps1` (pytest + ruff, frontend build + Vitest). Smoke test: `python scripts/smoke.py <URL>`.

## Deploy (Google Cloud Run)

One container: Node builds the SPA, `python:3.11-slim` runs FastAPI, serves the SPA, and ships a seed
database pre-computed at build time. `scripts\deploy.ps1` runs:

```powershell
gcloud run deploy medrelay --source . --region asia-south1 --allow-unauthenticated `
  --port 8080 --memory 2Gi --cpu 2 --min-instances 1 --max-instances 1 --timeout 300 `
  --set-env-vars DEMO_MODE=true,SIM_SEED=42,JWT_SECRET=<generated>,GEMINI_MODEL=<model>
```

Secrets live only in `.env` (git-ignored) and Cloud Run environment variables.

## Future work

Copilot Q&A over read-only tools · CSV/Excel upload with a validation report · multi-stop route
bundling · Hindi UI strings · PostgreSQL · email/WhatsApp notifications · supplier reliability tracking.

## References

India NLEM 2022 (medicine catalogue); USAID | DELIVER *Logistics Handbook* (max–min inventory control);
Hyndman & Athanasopoulos, *Forecasting: Principles and Practice*; Google OR-Tools CP-SAT; WHO good
storage and distribution practices.

## License

MIT — see [LICENSE](LICENSE).
