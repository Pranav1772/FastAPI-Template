# syntax=docker/dockerfile:1.7
# One image for every role (api, worker, beat, migrate, test); compose picks the command.
#   target dev  → all deps incl. dev group, code bind-mounted, hot reload
#   target prod → runtime deps only, code baked in, non-root user

ARG PYTHON_VERSION=3.13

# ── base ────────────────────────────────────────────────────────────────
FROM python:${PYTHON_VERSION}-slim AS base

COPY --from=ghcr.io/astral-sh/uv:0.10.12 /uv /uvx /bin/

# Optional extra root CAs (e.g. a corporate TLS-inspecting proxy): drop *.crt
# (PEM) files into docker/certs/. With none present this is a no-op.
COPY docker/certs/ /usr/local/share/ca-certificates/extra/
RUN update-ca-certificates

ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    UV_NATIVE_TLS=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"

WORKDIR /app

# ── deps: runtime dependencies only (cached until uv.lock changes) ──────
FROM base AS deps
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-dev

# ── dev ─────────────────────────────────────────────────────────────────
FROM deps AS dev
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project
COPY . .
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload", "--reload-dir", "app"]

# ── prod ────────────────────────────────────────────────────────────────
FROM deps AS prod
RUN groupadd --system app && useradd --system --gid app --no-create-home app
COPY --chown=app:app pyproject.toml alembic.ini ./
COPY --chown=app:app app ./app
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health/live', timeout=2)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "4", "--proxy-headers", "--forwarded-allow-ips", "*"]
