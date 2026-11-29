#!/usr/bin/env bash
# Set up a local MusicBrainz mirror for Audarr — instant, unlimited artist/album lookups.
#
# Uses the official metabrainz/musicbrainz-docker project and starts only what Audarr needs: the database, its cache
# and the web service (/ws/2). The large search index is skipped; Audarr keeps using the public server for artist
# search, which is only a few requests when you add an artist.
#
# NOTHING big is downloaded until you confirm. Run with --dry-run first to see every step.
#
#   ./musicbrainz-mirror.sh                 check this machine, explain, ask, then set up
#   ./musicbrainz-mirror.sh --dry-run       only print what would happen
#   ./musicbrainz-mirror.sh --status        is the mirror running and answering?
#   ./musicbrainz-mirror.sh --audarr http://audarr-host:8690 --api-key KEY
#                                           when done, switch Audarr to the mirror (Settings > General > API key)
#   options: --dir PATH (default ~/musicbrainz-docker)  --port N (default 5000)  --yes (no questions)
#            --reimport (download and import the database again)
#
# Part of Audarr (https://github.com/apristel/audarr) — GPL-3.0.
set -euo pipefail

DIR="$HOME/musicbrainz-docker"; PORT=5000; DRY=0; YES=0; STATUS=0; REIMPORT=0; AUDARR=""; APIKEY=""
NEED_GB=120                       # database import + working space; the finished database is ~70-100 GB
REPO=https://github.com/metabrainz/musicbrainz-docker.git
BEATLES=b10bbbfc-cf9e-42e0-be17-e2c3e1d2600d

while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --yes|-y) YES=1; shift ;;
    --status) STATUS=1; shift ;;
    --reimport) REIMPORT=1; shift ;;
    --audarr) AUDARR="${2%/}"; shift 2 ;;
    --api-key) APIKEY="$2"; shift 2 ;;
    -h|--help) sed -n '2,19p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1 (see --help)"; exit 2 ;;
  esac
done

say()  { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31mxx\033[0m %s\n' "$*"; exit 1; }
run()  { if [ "$DRY" = 1 ]; then printf '   would run: %s\n' "$*"; else "$@"; fi; }

ws_ok() { curl -fsS -m 10 "http://localhost:$PORT/ws/2/artist/$BEATLES?fmt=json" 2>/dev/null | grep -q '"The Beatles"'; }

if [ "$STATUS" = 1 ]; then
  if ws_ok; then say "Mirror is answering at http://$(hostname -I 2>/dev/null | awk '{print $1}'):$PORT/ws/2"; exit 0; fi
  warn "No MusicBrainz web service on port $PORT."
  [ -d "$DIR" ] && (cd "$DIR" && docker compose ps 2>/dev/null) || true
  exit 1
fi

# ---------------------------------------------------------------- 1) can this machine run it?
say "Checking this machine"
command -v docker >/dev/null || die "Docker is not installed (https://docs.docker.com/engine/install/)"
docker compose version >/dev/null 2>&1 || die "'docker compose' is missing (install the Docker Compose plugin)"
command -v git >/dev/null || die "git is not installed"
command -v curl >/dev/null || die "curl is not installed"
ROOT=$(docker info --format '{{.DockerRootDir}}' 2>/dev/null || echo /var/lib/docker)
FREE_GB=$(df -P -BG "$ROOT" 2>/dev/null | awk 'NR==2{gsub("G","",$4); print $4}')
MEM_GB=$(awk '/MemTotal/{printf "%d", $2/1048576}' /proc/meminfo 2>/dev/null || echo 0)
echo "   Docker data: $ROOT — ${FREE_GB:-?} GB free (need about $NEED_GB GB)"
echo "   Memory: ${MEM_GB} GB (8 GB or more recommended)"
if [ -n "${FREE_GB:-}" ] && [ "$FREE_GB" -lt "$NEED_GB" ]; then
  die "Not enough disk space for the MusicBrainz database. Free up space or move Docker's data directory first."
fi
[ "$MEM_GB" -ge 8 ] || warn "Less than 8 GB of memory: the import will be slow, but it works."
if ws_ok; then
  say "A MusicBrainz web service is already answering on port $PORT — nothing to set up."
  SKIP_SETUP=1
else
  SKIP_SETUP=0
fi

# ---------------------------------------------------------------- 2) explain and ask
if [ "$SKIP_SETUP" = 0 ]; then
  cat <<EOF

  This will:
    1. clone $REPO into $DIR
    2. build the MusicBrainz containers (a few minutes)
    3. DOWNLOAD the MusicBrainz database dump (several GB) and import it — this takes HOURS
       and the database grows to roughly 70-100 GB on disk
    4. start the database, cache and web service on port $PORT (no search index)

  Run it on an always-on machine with a wired connection. You can stop and re-run this script safely.

EOF
  if [ "$DRY" = 0 ] && [ "$YES" = 0 ]; then
    read -r -p "Type 'yes' to start the download and import: " ans
    [ "$ans" = "yes" ] || die "Nothing downloaded. Run again when you're ready."
  fi

  # -------------------------------------------------------------- 3) set up
  if [ -d "$DIR/.git" ]; then
    say "Using the existing checkout in $DIR"; run git -C "$DIR" pull --ff-only
  else
    say "Cloning musicbrainz-docker"; run git clone --depth 1 "$REPO" "$DIR"
  fi
  [ "$DRY" = 1 ] || cd "$DIR"
  if [ "$PORT" != 5000 ]; then
    say "Web service on port $PORT"; run sh -c "echo MUSICBRAINZ_WEB_SERVER_PORT=$PORT >> .env"
  fi
  say "Building containers"; run docker compose build
  PGVOL="$(basename "$DIR" | tr -cd 'a-z0-9_-')_pgdata"
  if [ "$REIMPORT" = 0 ] && docker volume inspect "$PGVOL" >/dev/null 2>&1; then
    say "Database volume $PGVOL already exists — skipping the download (use --reimport to start over)"
  else
    say "Downloading and importing the database (this is the long part — hours)"
    run docker compose run --rm musicbrainz createdb.sh -fetch
  fi
  say "Starting the database, cache and web service"
  run docker compose up -d db valkey musicbrainz

  if [ "$DRY" = 0 ]; then
    say "Waiting for the web service to answer"
    for i in $(seq 1 60); do ws_ok && break; sleep 10; done
    ws_ok || die "The web service did not come up — check: cd $DIR && docker compose logs musicbrainz"
  fi
fi

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
[ "$DRY" = 1 ] && say "(dry run — nothing was changed or downloaded)" || say "Mirror ready: http://${IP:-this-host}:$PORT"

# ---------------------------------------------------------------- 4) tell Audarr (optional)
if [ -n "$AUDARR" ]; then
  [ -n "$APIKEY" ] || die "--audarr needs --api-key (Audarr > Settings > General > API key)"
  say "Switching Audarr at $AUDARR to the mirror"
  if [ "$DRY" = 1 ]; then
    echo "   would POST $AUDARR/api/v1/metadata/check {url: http://$IP:$PORT, use: true}"
  else
    curl -fsS -m 30 -X POST -H "X-Api-Key: $APIKEY" -H 'Content-Type: application/json' \
      -d "{\"url\": \"http://$IP:$PORT\", \"use\": true}" "$AUDARR/api/v1/metadata/check" >/dev/null \
      && say "Audarr now uses your mirror" || warn "Audarr could not reach the mirror — set it in Settings > Metadata"
  fi
else
  echo "   In Audarr: Settings > Metadata > 'My own MusicBrainz mirror' > http://${IP:-this-host}:$PORT > Use this mirror"
fi

cat <<EOF

  Keeping it current (optional, recommended): MusicBrainz publishes hourly updates ("replication").
  Get a free access token at https://metabrainz.org/profile, then follow "Enable replication" in
  $DIR/README.md. Without it the mirror keeps working, but new releases appear only after you re-import.
EOF
