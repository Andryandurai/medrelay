# Deployment

MedRelay ships as **one Docker container** (`Dockerfile`): Node builds the React app, `python:3.11-slim` runs FastAPI,
serves the app and the API from the same URL, and builds a pre-computed demo database at image build time.

## Render (used for the live demo)
1. Render dashboard → **New → Blueprint** → select this repository → **Apply**. `render.yaml` defines a free Docker web
   service (`healthCheckPath: /api/v1/health`, `DEMO_MODE=true`, `SIM_SEED=42`, a generated `JWT_SECRET`).
2. Optional: set `GEMINI_API_KEY` in the service's Environment tab to enable AI-phrased explanations (the app works
   fully without it: template explanations).
3. Every push to `main` redeploys automatically (`autoDeploy: true`).

Notes: the free instance sleeps after ~15 minutes without traffic (first request then takes ~1 minute to wake), and it
has a small CPU share, so heavy actions (time machine, recompute, impact replications) take longer than locally.

## Local
`scripts/dev.ps1` (API on :8000 + Vite on :5173) or build the container: `docker build -t medrelay . && docker run -p 8080:8080 medrelay`.

## Other hosts
The same container runs on any Docker host (e.g. Google Cloud Run: `scripts/deploy.ps1`).
