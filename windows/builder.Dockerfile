# Tools to build the Windows installer on Linux (no Windows or Wine needed).
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends nsis p7zip-full unzip curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /work
