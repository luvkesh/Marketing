# syntax=docker/dockerfile:1.7
# API image. Build from the repository root:
#   docker build -f apps/api/Dockerfile -t mos-api .
# Runs the API by default; run migrations with `alembic upgrade head` as a one-off task.

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
# Dependencies first, so code changes reuse the cached layer.
COPY pyproject.toml uv.lock ./
COPY apps/api/pyproject.toml apps/api/pyproject.toml
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mos-api --no-install-workspace
COPY apps/api/src apps/api/src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --package mos-api --no-editable

FROM python:3.12-slim AS runtime
# perl-base is only there for Debian's package tools; the API never runs Perl. Removing it
# drops critical findings that have no Debian fix yet (deploy gate, ECR scan).
# libfribidi0: Pillow's Raqm text layout loads it, and Hindi in brand templates needs Raqm to be
# shaped (mos.creative.fonts); without it those renders are refused.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libfribidi0 \
 && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid 10001 mos \
 && useradd --system --uid 10001 --gid mos --home-dir /app --shell /usr/sbin/nologin mos \
 && dpkg --purge --force-remove-essential --force-depends perl-base
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY apps/api/alembic.ini ./alembic.ini
COPY apps/api/migrations ./migrations
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MOS_ENVIRONMENT=production
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]
# Behind a load balancer, set FORWARDED_ALLOW_IPS to its address range so client IPs are trusted.
CMD ["uvicorn", "mos.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-server-header", "--proxy-headers", "--no-access-log"]
