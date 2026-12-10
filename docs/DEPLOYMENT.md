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
The same image runs on any Docker host:

```sh
docker build -t medrelay .
docker run -p 8080:8080 -e JWT_SECRET=<64 random characters> medrelay
```

Environment variables (set secrets in the platform's secret store, never in the image or the repository):

| Variable | Default in the image | Purpose |
|---|---|---|
| `JWT_SECRET` | none: a random per-process secret is generated and a warning is logged (sign-ins reset on restart) | token signing key |
| `DEMO_MODE` | `true` | creates the six demo accounts and the one-click demo cards; with `false`, demo sign-in is refused |
| `SIM_SEED` | `42` | seed of the simulated district |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | unset, `gemini-flash-latest` | optional AI-phrased explanations; the app works fully without a key |
| `PORT` | `8080` | listening port |
| `FORWARDED_FOR_HOPS` | `1` | number of trusted reverse proxies in front of the app (client IP for the login rate limit) |
| `CORS_ORIGINS` | empty (same origin only) | extra allowed browser origins, comma-separated |
