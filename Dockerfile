# syntax=docker/dockerfile:1

# ---- frontend build ------------------------------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json* ./
RUN npm install --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- python dependencies -------------------------------------------------
FROM python:3.12-slim AS deps
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
# build-essential is needed for argon2-cffi's C extension; it is dropped from the
# runtime image, which is why this is a separate stage.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libffi-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY pyproject.toml ./
COPY trove/__init__.py ./trove/__init__.py
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install .[postgres]

# ---- runtime -------------------------------------------------------------
FROM python:3.12-slim AS runtime

# PYTHONPATH: the deps stage installs the package to resolve dependencies, so a
# stale copy sits in site-packages. This puts the real source ahead of it.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app \
    TROVE_DATA_DIR=/data

# unar: CBR/CB7 extraction (used by rarfile once the RAR parser lands).
# tini: correct signal handling so docker stop is not a 10s wait.
# passwd/util-linux provide usermod/groupmod/setpriv, used by the entrypoint to
# match the host user's UID/GID.
RUN apt-get update && apt-get install -y --no-install-recommends \
        tini unar curl passwd util-linux \
    && rm -rf /var/lib/apt/lists/*

# kepubify converts EPUB -> KEPUB so Kobo devices report per-chapter progress.
ARG KEPUBIFY_VERSION=v4.0.4
ARG TARGETARCH=amd64
RUN curl -fsSL -o /usr/local/bin/kepubify \
      "https://github.com/pgaskin/kepubify/releases/download/${KEPUBIFY_VERSION}/kepubify-linux-${TARGETARCH}" \
    && chmod +x /usr/local/bin/kepubify \
    || echo "kepubify unavailable for ${TARGETARCH}; KEPUB conversion will be disabled"

# Runs as a non-root user. PUID/PGID are remapped by the entrypoint so the
# container can read library folders owned by the host user.
RUN groupadd -g 1000 trove && useradd -u 1000 -g trove -d /app -s /bin/false trove

COPY --from=deps /opt/venv /opt/venv
WORKDIR /app
COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY trove/ ./trove/
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
COPY --from=web /web/dist ./trove/static
RUN chmod +x /usr/local/bin/docker-entrypoint.sh && mkdir -p /data && chown -R trove:trove /app /data

VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8080/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/docker-entrypoint.sh"]
CMD ["uvicorn", "trove.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
