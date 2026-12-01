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

# ---- manga extension engine (optional) -----------------------------------
# Mihon/Tachiyomi extensions are Android APKs that need a JVM, so the image
# carries a JRE and Suwayomi-Server, run privately by Trove when manga
# extensions are switched on. Build with --build-arg WITH_EXTENSIONS=false
# for a smaller image without them.
FROM eclipse-temurin:21-jre AS jre

FROM python:3.12-slim AS suwayomi
ARG WITH_EXTENSIONS=true
ARG SUWAYOMI_VERSION=v2.4.2373
COPY --from=jre /opt/java/openjdk /opt/java/openjdk
RUN mkdir -p /opt/suwayomi && if [ "$WITH_EXTENSIONS" = "true" ]; then \
      python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/Suwayomi/Suwayomi-Server/releases/download/${SUWAYOMI_VERSION}/Suwayomi-Server-${SUWAYOMI_VERSION}.jar', '/opt/suwayomi/Suwayomi-Server.jar')"; \
    else rm -rf /opt/java/openjdk; mkdir -p /opt/java; fi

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
# Set by BuildKit for the platform being built (no default: a default would
# override it and fetch the wrong binary on ARM).
ARG TARGETARCH
RUN case "${TARGETARCH:-$(dpkg --print-architecture)}" in \
        amd64) asset=kepubify-linux-64bit ;; \
        arm64) asset=kepubify-linux-arm64 ;; \
        arm*)  asset=kepubify-linux-arm ;; \
        386)   asset=kepubify-linux-32bit ;; \
        *)     asset="" ;; \
    esac; \
    if [ -n "$asset" ]; then \
        curl -fsSL -o /usr/local/bin/kepubify \
          "https://github.com/pgaskin/kepubify/releases/download/${KEPUBIFY_VERSION}/${asset}" \
        && chmod +x /usr/local/bin/kepubify && /usr/local/bin/kepubify --version; \
    else echo "no kepubify build for this platform; KEPUB conversion disabled"; fi

# Optional Calibre (ebook-convert) for converting MOBI/AZW3/FB2/PDF/DOCX → EPUB.
# Large (~600 MB), so it's a separate image tag: ghcr.io/<owner>/trove:latest-calibre
ARG WITH_CALIBRE=false
RUN if [ "$WITH_CALIBRE" = "true" ]; then \
        apt-get update && apt-get install -y --no-install-recommends calibre \
        && rm -rf /var/lib/apt/lists/*; \
    fi
ENV QT_QPA_PLATFORM=offscreen

# Runs as a non-root user. PUID/PGID are remapped by the entrypoint so the
# container can read library folders owned by the host user.
RUN groupadd -g 1000 trove && useradd -u 1000 -g trove -d /app -s /bin/false trove

COPY --from=deps /opt/venv /opt/venv
COPY --from=suwayomi /opt/suwayomi /opt/suwayomi
COPY --from=suwayomi /opt/java /opt/java
ENV JAVA_HOME=/opt/java/openjdk PATH="/opt/java/openjdk/bin:${PATH}"
WORKDIR /app
COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY trove/ ./trove/
COPY CHANGELOG.md ./CHANGELOG.md
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
COPY --from=web /web/dist ./trove/static
RUN chmod +x /usr/local/bin/docker-entrypoint.sh && mkdir -p /data && chown -R trove:trove /app /data

VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8080/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/docker-entrypoint.sh"]
CMD ["uvicorn", "trove.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
