# syntax=docker/dockerfile:1
#
# Multi-stage build: stage 1 installs packages, stage 2 is the small image we run.
# Build:  docker build -t task-manager .
#
# ASSUMES: python:3.14-slim exists on Docker Hub and matches the dev Python (3.14).
#          If the tag is missing the build fails immediately at "FROM".

# ---------- Stage 1: builder ----------
FROM python:3.14-slim AS builder

# Don't write .pyc files, don't buffer output, don't keep pip's download cache.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install into a virtual environment so stage 2 can copy it as one folder.
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Copy ONLY the requirements first. Docker caches each step, so as long as
# requirements.txt is unchanged, code edits don't trigger a reinstall.
COPY requirements.txt .
RUN pip install -r requirements.txt

# ---------- Stage 2: runtime ----------
FROM python:3.14-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

# Run as an unprivileged user, not root.
RUN useradd --create-home --uid 10001 appuser

WORKDIR /app

# Bring over the installed packages from stage 1 (no pip, no build leftovers).
COPY --from=builder /opt/venv /opt/venv

# Only what the app needs at runtime. Tests, .env, .git, etc. are excluded
# by .dockerignore.
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser migrations ./migrations
COPY --chown=appuser:appuser scripts ./scripts
COPY --chown=appuser:appuser alembic.ini ./alembic.ini

USER appuser

EXPOSE 8000

# Python-based check, because the slim image has no curl.
HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3).status == 200 else 1)"

# Apply database migrations, then start the server (exec so uvicorn is PID 1
# and receives shutdown signals).
# This default suits `docker run` of a single container. docker-compose.yml
# overrides it: migrations run once in a separate "migrate" job and the replicas
# only start uvicorn, so several replicas starting together can't race.
# ASSUMES: Kubernetes (Step 6) will do the same (a Job/initContainer for migrations).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
