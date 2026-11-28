# Audarr — music collection manager for Usenet ("Lidarr, but working").
FROM python:3.13-alpine
LABEL org.opencontainers.image.title="Audarr" org.opencontainers.image.description="Music collection manager for Usenet" \
      org.opencontainers.image.version="0.9.0" org.opencontainers.image.licenses="GPL-3.0-only" org.opencontainers.image.source="https://github.com/apristel/audarr"
# 7zip: extracts .zip/.rar/.7z releases that the download client left packed
# flac: encodes CD rips
RUN apk add --no-cache 7zip flac tzdata
WORKDIR /app
COPY audarr ./audarr
COPY web ./web
ENV AUDARR_CONFIG=/config PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
VOLUME ["/config"]
EXPOSE 8690
HEALTHCHECK --interval=60s --timeout=5s --start-period=20s CMD wget -qO- http://127.0.0.1:${AUDARR_PORT:-8690}/ping || exit 1
CMD ["python", "-m", "audarr"]
