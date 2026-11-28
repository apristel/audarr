#!/bin/sh
# Run as PUID:PGID (Unraid / linuxserver convention). When the container is already started as a non-root user
# (docker run --user), just run.
set -e
if [ "$(id -u)" = "0" ]; then
    PUID="${PUID:-1000}"; PGID="${PGID:-1000}"
    mkdir -p /config
    chown -R "$PUID:$PGID" /config 2>/dev/null || true
    [ -n "$UMASK" ] && umask "$UMASK"
    exec su-exec "$PUID:$PGID" "$@"
fi
exec "$@"
