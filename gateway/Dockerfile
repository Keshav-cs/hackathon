# Build from repository root:
#   docker build -f gateway/Dockerfile -t rta-gateway .

FROM python:3.12-slim@sha256:5e2bdb1b0d542d5039cffb8181c65930093949194a65c365dfb1b0fe13a4fa5b

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PORT=8080

WORKDIR /app

# Install uv binary
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv

# Install the exact, hash-verified runtime dependency set. Regenerate after changing pyproject.toml:
#   uv lock && uv export --frozen --no-dev --no-emit-project -o requirements.lock
COPY requirements.lock ./
RUN uv pip install --system --no-cache --require-hashes -r requirements.lock

# Copy application code, campaign config, and fixtures (never .env)
COPY gateway/ ./gateway/
COPY campaign/ ./campaign/
COPY fixtures/ ./fixtures/

# Run as non-root user
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/recordings \
    && chown -R appuser:appuser /app/recordings
USER appuser

EXPOSE 8080

CMD ["sh", "-c", "exec uvicorn gateway.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*' --ws-ping-interval 25 --ws-ping-timeout 25"]
