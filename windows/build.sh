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
mkdir -p cache dist
fetch() { [ -s "cache/$2" ] || curl -fsSL --retry 4 -o "cache/$2" "$1"; }
fetch "https://www.python.org/ftp/python/$PY/python-$PY-embed-amd64.zip" "python-embed.zip"
fetch "https://ftp.osuosl.org/pub/xiph/releases/flac/flac-$FLAC-win.zip" "flac.zip"
fetch "https://www.7-zip.org/a/7z$SEVENZIP-x64.exe" "7zip.exe"
fetch "https://github.com/winsw/winsw/releases/download/v$WINSW/WinSW-x64.exe" "winsw.exe"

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
  makensis -V2 -WX -DVERSION=$VERSION audarr.nsi
"
ls -l "dist/AudarrSetup-$VERSION.exe"
