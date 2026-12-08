# Stage 1: Build React + TypeScript Foundry UI
FROM node:22-alpine AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Stage 2: Python RSI Foundry runtime
FROM python:3.13-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    RSI_HOST=0.0.0.0 \
    RSI_PORT=8420

RUN pip install --no-cache-dir \
    fastapi \
    "uvicorn[standard]" \
    pydantic \
    pytest \
    httpx

COPY pyproject.toml README.md run_rsi.py ./
COPY src/ ./src/
COPY tests/ ./tests/
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

RUN mkdir -p /app/runs

EXPOSE 8420

CMD ["python", "-m", "rsi_demo.foundry_server"]
