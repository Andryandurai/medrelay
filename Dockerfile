# MedRelay: one container (plan 14.2).
#   web     builds the React SPA (Node; discarded)
#   deps    installs the pinned Python wheels into /opt/venv (discarded except the venv)
#   runtime python:3.11-slim + the venv + the app + the SPA build + a pre-computed seed database.
# The runtime image has no compiler or Node toolchain, runs as an unprivileged user with uid 1000 (a Hugging
# Face Spaces requirement; also fine for Cloud Run), and writes only to /tmp (working DB copy, PDFs).

FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim AS deps
ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /opt/venv
COPY backend/requirements.txt /tmp/requirements.txt
RUN /opt/venv/bin/pip install -r /tmp/requirements.txt

FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH \
    DATABASE_URL=sqlite:////tmp/medrelay.db \
    SEED_DB_PATH=/app/seed.db \
    STATIC_DIR=/app/app/static \
    CORS_ORIGINS= \
    FORWARDED_FOR_HOPS=1 \
    PORT=8080
# JWT_SECRET (and optionally GEMINI_API_KEY) come from the platform's secret settings at run time; without
# JWT_SECRET the app generates a random per-process secret and logs a warning (sign-ins reset on restart).
RUN useradd --uid 1000 --create-home --shell /usr/sbin/nologin medrelay
WORKDIR /app
COPY --from=deps /opt/venv /opt/venv
COPY backend/app ./app
COPY --from=web /web/dist ./app/static
# Seed + run the whole engine pipeline at build time so the container starts instantly. Everything under
# /app stays root-owned and read-only for the runtime user; nothing is left behind in /tmp.
RUN python -m app.db.seed_demo --out /app/seed.db \
    && chmod -R a+rX,go-w /app \
    && rm -rf /tmp/medrelay.db* /tmp/requirements.txt
USER 1000
ENV HOME=/home/medrelay
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8080') + '/api/v1/health', timeout=4)"]
# Working copy in /tmp (world-writable, so uid 1000 can write it); "Reset demo" re-copies the seed.
CMD ["sh", "-c", "cp /app/seed.db /tmp/medrelay.db && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
