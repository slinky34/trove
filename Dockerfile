# syntax=docker/dockerfile:1

# ---- frontend build ------------------------------------------------------
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
# Exact versions from the lockfile (reproducible, no surprise upgrades).
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---- dependency list, without the version number ---------------------------
# Every release bumps the version in pyproject.toml and trove/__init__.py. Fed
# straight into the deps stage, that rebuilt the whole venv (and with it every
# later layer), so each update re-downloaded ~270 MB. Here the version is
# blanked out: the files the deps stage copies stay byte-identical until the
# dependencies themselves change, and its layers come from the build cache.
FROM python:3.12-slim AS pyproj
COPY pyproject.toml /src/pyproject.toml
RUN sed -i 's/^version = .*/version = "0.0.0"/' /src/pyproject.toml \
    && mkdir -p /src/trove && echo '__version__ = "0.0.0"' > /src/trove/__init__.py

# ---- python dependencies -------------------------------------------------
FROM python:3.12-slim AS deps
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_NO_CACHE_DIR=1
# build-essential is needed for argon2-cffi's C extension; it is dropped from the
# runtime image, which is why this is a separate stage.
RUN apt-get update && apt-get install -y --no-install-recommends \
        build-essential libffi-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /build
COPY --from=pyproj /src/pyproject.toml ./pyproject.toml
COPY --from=pyproj /src/trove/__init__.py ./trove/__init__.py
RUN python -m venv /opt/venv && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install .[postgres] \
    && /opt/venv/bin/pip uninstall -y pip

# ---- manga extension engine (optional) -----------------------------------
# Mihon/Tachiyomi extensions are Android APKs that need a JVM, so the image
# carries a JRE and Suwayomi-Server, run privately by Trove when manga
# extensions are switched on. Build with --build-arg WITH_EXTENSIONS=false
# for a smaller image without them.
# A trimmed Java runtime with just the modules Suwayomi uses (from jdeps) plus
# the ones extensions reach at runtime (TLS, logging, XML, locales): about
# 70 MB smaller than the full JRE.
FROM eclipse-temurin:21-jdk AS jre
RUN jlink --add-modules java.base,java.desktop,java.instrument,java.naming,java.net.http,java.prefs,java.rmi,\
java.scripting,java.security.jgss,java.sql,jdk.attach,jdk.javadoc,jdk.jdi,jdk.jfr,jdk.management,jdk.net,\
jdk.unsupported,java.logging,java.xml,java.management,java.compiler,jdk.crypto.ec,jdk.crypto.cryptoki,\
jdk.localedata,jdk.charsets,jdk.zipfs,jdk.httpserver,java.transaction.xa,jdk.management.agent,jdk.naming.dns,\
jdk.unsupported.desktop,java.security.sasl,java.smartcardio,java.xml.crypto,jdk.xml.dom,jdk.dynalink,\
jdk.sctp,jdk.security.auth,jdk.security.jgss \
    --strip-debug --no-man-pages --no-header-files --compress=zip-6 --output /opt/java/openjdk-min \
    && rm -rf /opt/java/openjdk && mv /opt/java/openjdk-min /opt/java/openjdk

FROM python:3.12-slim AS suwayomi
ARG WITH_EXTENSIONS=true
ARG SUWAYOMI_VERSION=v2.4.2373
# Update together with SUWAYOMI_VERSION (sha256sum of the release jar).
ARG SUWAYOMI_SHA256=dd05d523cc785b7acf90c9feac0bc84c53d5fb3af5ab2a33653646e2076e5217
COPY --from=jre /opt/java/openjdk /opt/java/openjdk
RUN mkdir -p /opt/suwayomi && if [ "$WITH_EXTENSIONS" = "true" ]; then \
      python -c "import urllib.request; urllib.request.urlretrieve('https://github.com/Suwayomi/Suwayomi-Server/releases/download/${SUWAYOMI_VERSION}/Suwayomi-Server-${SUWAYOMI_VERSION}.jar', '/opt/suwayomi/Suwayomi-Server.jar')" \
      && echo "${SUWAYOMI_SHA256}  /opt/suwayomi/Suwayomi-Server.jar" | sha256sum -c -; \
    else rm -rf /opt/java/openjdk; mkdir -p /opt/java; fi
# Security fixes Suwayomi hasn't shipped yet: swap the Jackson and Guava copies
# bundled inside its jar for patched releases from Maven Central (same minor
# versions, so nothing else changes). Drop a line once Suwayomi ships the fix.
COPY docker/patch_jar.py /tmp/patch_jar.py
RUN if [ -f /opt/suwayomi/Suwayomi-Server.jar ]; then set -e; cd /tmp; \
      M=https://repo1.maven.org/maven2; \
      get() { python -c "import urllib.request,sys; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])" "$M/$1" "$(basename $1)" \
              && echo "$2  $(basename $1)" | sha256sum -c -; }; \
      get com/fasterxml/jackson/core/jackson-core/2.22.4/jackson-core-2.22.4.jar 2d30c375cddea9657a1e1ef97547a2694b663b355facb4de53a097782b312d1a; \
      get com/fasterxml/jackson/core/jackson-databind/2.22.4/jackson-databind-2.22.4.jar d4cbf8947087f305869826801913abdc50735a1fab2074a1993e7bc67ca974a3; \
      get tools/jackson/core/jackson-core/3.2.4/jackson-core-3.2.4.jar 494b9f5fccf008042d5a72c5bf00629b144c0ba7362a9864cbb02234c9772651; \
      get tools/jackson/core/jackson-databind/3.2.4/jackson-databind-3.2.4.jar c4af37223d5024f1294a5450598b01b65f30c53d9e906f02c3955ba1fb14a67d; \
      get com/google/guava/guava/33.7.2-jre/guava-33.7.2-jre.jar b530942257fb935f8b2cfaa5f8eb5bd59c555fd8e8d01b8ce98912e077ea606c; \
      python /tmp/patch_jar.py /opt/suwayomi/Suwayomi-Server.jar \
        jackson-core-2.22.4.jar:com/fasterxml/jackson/core/ \
        jackson-databind-2.22.4.jar:com/fasterxml/jackson/databind/ \
        jackson-core-3.2.4.jar:tools/jackson/core/ \
        jackson-databind-3.2.4.jar:tools/jackson/databind/ \
        guava-33.7.2-jre.jar:com/google/common/,com/google/thirdparty/; \
      rm -f /tmp/*.jar; \
    fi

# ---- runtime -------------------------------------------------------------
FROM python:3.12-slim AS runtime

# PYTHONPATH: the deps stage installs the package to resolve dependencies, so a
# stale copy sits in site-packages. This puts the real source ahead of it.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONPATH=/app \
    TROVE_DATA_DIR=/data

# tini: correct signal handling so docker stop is not a 10s wait.
# passwd/util-linux provide usermod/groupmod/setpriv, used by the entrypoint to
# match the host user's UID/GID.
RUN apt-get update && apt-get install -y --no-install-recommends \
        tini curl passwd util-linux \
    && rm -rf /var/lib/apt/lists/*
# ffmpeg (audiobook merge + chapters): a static build, ~550 MB smaller than
# Debian's ffmpeg package, which drags in X11, GPU and codec libraries.
COPY --from=mwader/static-ffmpeg:7.1 /ffmpeg /ffprobe /usr/local/bin/
ARG TARGETARCH
# Nothing installs packages at runtime: drop the base image's pip.
RUN python -m pip uninstall -y pip >/dev/null 2>&1 || true

# CBR (RAR) pages: the official static 7-Zip, which reads every RAR version,
# solid and multi-volume archives included (rarfile uses it as "7zz"). It
# replaces Debian's unar, which pulled in ~270 MB of GNUstep, Perl and
# image libraries.
ARG SEVENZIP_VERSION=2409
RUN case "${TARGETARCH:-$(dpkg --print-architecture)}" in \
        amd64) asset=linux-x64;   sum=914c7e20ad5ef8e4d3cf08620ff8894b28fe11b7eb99809d6930870fbe48a281 ;; \
        arm64) asset=linux-arm64; sum=fbe331697c9417bbc06fc92d3f4576dca6a5a1442fad7ae810304446a9153e2c ;; \
        *)     asset="" ;; \
    esac; \
    if [ -n "$asset" ]; then \
        curl -fsSL -o /tmp/7z.tar.xz \
          "https://github.com/ip7z/7zip/releases/download/24.09/7z${SEVENZIP_VERSION}-${asset}.tar.xz" \
        && echo "${sum}  /tmp/7z.tar.xz" | sha256sum -c - \
        && python -c "import tarfile; tarfile.open('/tmp/7z.tar.xz').extract('7zzs', '/tmp', filter='data')" \
        && install -m 0755 /tmp/7zzs /usr/local/bin/7zz && rm -f /tmp/7z.tar.xz /tmp/7zzs \
        && /usr/local/bin/7zz i >/dev/null; \
    else echo "no 7-Zip build for this platform; CBR files won't open"; fi

# kepubify converts EPUB -> KEPUB so Kobo devices report per-chapter progress.
ARG KEPUBIFY_VERSION=v5.1.0
# Set by BuildKit for the platform being built (no default: a default would
# override it and fetch the wrong binary on ARM).
ARG TARGETARCH
RUN case "${TARGETARCH:-$(dpkg --print-architecture)}" in \
        amd64) asset=kepubify-linux-64bit; sum=d66472624f07902b06cbf5ea6d92f23901171010586574ff11a58ba0436a0337 ;; \
        arm64) asset=kepubify-linux-arm64; sum=00d160e8601864c61bf8a951529790ad67adcc60fecf3cb3953fd004f33eafd2 ;; \
        arm*)  asset=kepubify-linux-arm;   sum=24df632adb0bfc5dffc674f5e0dc9987ee9d22d80db7f5ab68a01ac1d443b261 ;; \
        386)   asset=kepubify-linux-32bit; sum=30e0674a9fce2e3c6f96a4693b7c6f430be68e3e65eeb8675c084d9b8dc55722 ;; \
        *)     asset="" ;; \
    esac; \
    if [ -n "$asset" ]; then \
        curl -fsSL -o /usr/local/bin/kepubify \
          "https://github.com/pgaskin/kepubify/releases/download/${KEPUBIFY_VERSION}/${asset}" \
        && echo "${sum}  /usr/local/bin/kepubify" | sha256sum -c - \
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

# Biggest and least-changing first, so a dependency change doesn't re-ship Java.
COPY --from=suwayomi /opt/java /opt/java
COPY --from=suwayomi /opt/suwayomi /opt/suwayomi
COPY --from=deps /opt/venv /opt/venv
ENV JAVA_HOME=/opt/java/openjdk PATH="/opt/java/openjdk/bin:${PATH}"
WORKDIR /app
COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY trove/ ./trove/
COPY CHANGELOG.md ./CHANGELOG.md
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
COPY --from=web /web/dist ./trove/static
# Debian security fixes released since the base image was built. This runs on
# every release (after the app code), so it stays current while the big layers
# above stay cached; it only adds the few packages that changed.
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*
# App code stays root-owned (read-only to the app user), so nothing running as
# the app can rewrite Trove itself; only /data is writable.
RUN chmod +x /usr/local/bin/docker-entrypoint.sh && chmod -R a+rX,go-w /app \
    && mkdir -p /data && chown -R trove:trove /data

VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8080/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/usr/local/bin/docker-entrypoint.sh"]
CMD ["uvicorn", "trove.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers", "--timeout-graceful-shutdown", "5"]
