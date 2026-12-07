#!/bin/bash
# Build AudarrSetup-<version>.exe on Linux. Needs Docker and internet access (downloads are cached in windows/cache).
set -euo pipefail
cd "$(dirname "$0")"
ROOT=$(cd .. && pwd)
VERSION=$(python3 -c "import re;print(re.search(r\"VERSION = '([^']+)'\", open('$ROOT/audarr/config.py').read()).group(1))")
PY=3.13.1
FLAC=1.4.3
SEVENZIP=2409
WINSW=2.12.0
SONGREC=0.8.4
SONGREC_SHA256=7d69637adacf1f3d0fdb374b0423f84c2a12a9e5329672712ec399606f074c58
mkdir -p cache dist
fetch() { [ -s "cache/$2" ] || curl -fsSL --retry 4 -o "cache/$2" "$1"; }
fetch "https://www.python.org/ftp/python/$PY/python-$PY-embed-amd64.zip" "python-embed.zip"
fetch "https://ftp.osuosl.org/pub/xiph/releases/flac/flac-$FLAC-win.zip" "flac.zip"
fetch "https://www.7-zip.org/a/7z$SEVENZIP-x64.exe" "7zip.exe"
fetch "https://github.com/winsw/winsw/releases/download/v$WINSW/WinSW-x64.exe" "winsw.exe"
fetch "https://github.com/marin-m/SongRec/releases/download/$SONGREC/SongRec-$SONGREC-standalone.exe" "SongRec-$SONGREC-standalone.exe"
echo "$SONGREC_SHA256  cache/SongRec-$SONGREC-standalone.exe" | sha256sum -c -

rm -rf stage && mkdir -p stage/app stage/tools
cp -r "$ROOT/audarr" "$ROOT/audarr_protocol" "$ROOT/web" stage/app/
python3 -m pip install --target stage/app --no-compile --only-binary=:all: \
  --platform win_amd64 --python-version 3.13 --implementation cp --abi cp313 -r "$ROOT/requirements.txt"
find stage/app -name __pycache__ -prune -exec rm -rf {} +
cp "$ROOT/LICENSE" stage/LICENSE.txt
cp cache/winsw.exe stage/AudarrService.exe
cp AudarrService.xml stage/
ffmpeg -v error -y -i "$ROOT/web/icons/icon-512.png" -vf scale=48:48 stage/audarr.ico

docker build -q -t audarr-winbuilder -f builder.Dockerfile . >/dev/null
docker run --rm -u "$(id -u):$(id -g)" -v "$PWD:/work" audarr-winbuilder bash -euc "
  mkdir -p stage/python && unzip -q -o cache/python-embed.zip -d stage/python
  # the embedded Python only imports from listed paths: add the app folder
  pth=\$(ls stage/python/python*._pth) && printf '..\\\\app\n' >> \"\$pth\"
  unzip -q -o cache/flac.zip -d /tmp/flac && cp /tmp/flac/*/Win64/flac.exe stage/tools/
  7z x -y -o/tmp/7z cache/7zip.exe 7z.exe 7z.dll >/dev/null && cp /tmp/7z/7z.exe /tmp/7z/7z.dll stage/tools/
  mkdir -p stage/tools/songrec
  7z x -y -ostage/tools/songrec cache/SongRec-$SONGREC-standalone.exe >/dev/null
  test -s stage/tools/songrec/songrec.exe && test -s stage/tools/songrec/ffmpeg.exe
  cp stage/LICENSE.txt stage/tools/songrec/LICENSE-GPL-3.0.txt
  cp recognition-NOTICES.txt stage/tools/songrec/THIRD-PARTY-NOTICES.txt
  makensis -V2 -WX -DVERSION=$VERSION audarr.nsi
"
ls -l "dist/AudarrSetup-$VERSION.exe"
