# MedRelay: one container (plan 14.2). Stage 1 builds the React SPA; stage 2 runs FastAPI,
# serves the SPA, and ships a pre-computed seed database (pipeline already run at build time).

FROM node:24-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATABASE_URL=sqlite:////tmp/medrelay.db \
    SEED_DB_PATH=/app/seed.db \
    STATIC_DIR=/app/app/static \
    PORT=8080
WORKDIR /app
COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt
COPY backend/app ./app
COPY --from=web /web/dist ./app/static
# Seed + run the whole engine pipeline at build time so the container starts instantly.
RUN python -m app.db.seed_demo --out /app/seed.db
EXPOSE 8080
# Working copy in /tmp (writable on Cloud Run); "Reset demo" re-copies the seed.
CMD ["sh", "-c", "cp /app/seed.db /tmp/medrelay.db && exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
