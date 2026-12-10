# Audarr — music collection manager for Usenet ("Lidarr, but working").
FROM python:3.13-alpine
LABEL org.opencontainers.image.title="Audarr" org.opencontainers.image.description="Music collection manager for Usenet" \
      org.opencontainers.image.version="0.9.20" org.opencontainers.image.licenses="GPL-3.0-only" org.opencontainers.image.source="https://github.com/apristel/audarr"
# 7zip: extracts .zip/.rar/.7z releases that the download client left packed
# flac: encodes CD rips
# ffmpeg and songrec: identify songs from short microphone samples
RUN apk add --no-cache 7zip flac tzdata su-exec ffmpeg songrec
WORKDIR /app
COPY requirements.txt requirements-youtube.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY audarr ./audarr
COPY audarr_protocol ./audarr_protocol
COPY web ./web
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh
ENV AUDARR_CONFIG=/config PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PUID=1000 PGID=1000
VOLUME ["/config"]
EXPOSE 8690
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s CMD wget -qO- http://127.0.0.1:${AUDARR_PORT:-8690}/ping || exit 1
ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
CMD ["python", "-m", "audarr"]
