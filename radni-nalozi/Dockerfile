# --- 1. Build frontenda (PWA) ---
FROM node:22-alpine AS frontend
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci || npm install
COPY frontend/ ./
# Živi portal: build. DEMO instanca (fly.demo.toml): build:demo — neutralan naziv i logo.
ARG FRONTEND_BUILD=build
RUN npm run ${FRONTEND_BUILD}

# --- 2. Backend + posluživanje frontenda ---
FROM python:3.11-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY backend/app ./app
# Skripta za računalo s Cartec valjcima — portal je poslužuje za samoažuriranje.
COPY cartec_skripta ./cartec_skripta
COPY --from=frontend /fe/dist ./static

ENV FRONTEND_DIST=/app/static \
    UPLOAD_DIR=/app/data/uploads

EXPOSE 8080
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
