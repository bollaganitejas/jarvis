# Stage 1: Build React SPA bundle
FROM node:22-alpine AS ui-builder
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci || npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: Minimal Python 3.11 runtime serving API + SPA
FROM python:3.11-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JARVIS_HOME=/data/jarvis \
    JARVIS_HOST=0.0.0.0 \
    JARVIS_PORT=8000

RUN pip install --no-cache-dir uv

WORKDIR /app
COPY backend/ ./backend/
COPY components/ ./components/
COPY --from=ui-builder /build/frontend/dist ./backend/src/jarvis/static

RUN uv venv /app/backend/.venv \
    && uv pip install --python /app/backend/.venv/bin/python -e /app/backend \
    && groupadd -r jarvis && useradd -r -g jarvis -d /data jarvis \
    && mkdir -p /data/jarvis && chown -R jarvis:jarvis /data /app

USER jarvis
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["/app/backend/.venv/bin/jarvis", "serve"]
