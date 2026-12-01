#!/bin/sh
set -e

# Remap the container user to the host's UID/GID. Without this, a bind-mounted
# library owned by uid 1001 is unreadable and every scan silently finds nothing —
# the single most common problem with self-hosted media servers.
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"

if [ "$PUID" = "0" ] && [ "${TROVE_ALLOW_ROOT:-false}" != "true" ]; then
    echo "Refusing to run Trove as root (PUID=0). Use your media folders' owner, e.g. PUID=1000," >&2
    echo "or set TROVE_ALLOW_ROOT=true if you really mean it." >&2
    exit 1
fi

if [ "$(id -u)" = "0" ]; then
    current_gid="$(getent group trove | cut -d: -f3)"
    current_uid="$(id -u trove)"

    if [ "$current_gid" != "$PGID" ]; then
        groupmod -o -g "$PGID" trove
    fi
    if [ "$current_uid" != "$PUID" ]; then
        usermod -o -u "$PUID" trove
    fi

    # Only the data dir; library mounts are left alone on purpose so Trove never
    # modifies the user's media tree.
    chown -R trove:trove /data 2>/dev/null || true

    # stderr, not stdout: this must not contaminate the output of one-shot
    # commands like `docker run --rm trove trove keygen`, whose stdout an
    # operator will capture into a variable or an .env file.
    echo "Starting Trove as uid=${PUID} gid=${PGID}" >&2
    exec setpriv --reuid "$PUID" --regid "$PGID" --init-groups "$@"
fi

exec "$@"
