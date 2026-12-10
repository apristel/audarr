#!/usr/bin/env bash
# Run the actual packaged application and native dependencies, without music/network providers.
set -euo pipefail
IMAGE=${1:?Usage: smoke-docker.sh IMAGE amd64-or-arm64}
ARCH=${2:?Expected image architecture is required}
test "$(docker image inspect --format '{{.Architecture}}' "$IMAGE")" = "$ARCH"
docker run --rm -i "$IMAGE" python - <<'PY'
import io,json,math,platform,struct,subprocess,tempfile,wave
from pathlib import Path
import mutagen,qrcode,ytmusicapi,websocket
from PIL import Image
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from audarr import artwork,recognition,youtube_oauth,youtube_readonly
from audarr.config import VERSION
assert all(recognition.tools())
qr=io.BytesIO();qrcode.make('Audarr ARM64 smoke test').save(qr,format='PNG')
assert qr.getvalue().startswith(bytes.fromhex('89504e470d0a1a0a'))
picture=io.BytesIO();Image.new('RGB',(10,10)).save(picture,format='PNG')
assert artwork.normalize(picture.getvalue())[1]==(10,10)
a,b=X25519PrivateKey.generate(),X25519PrivateKey.generate()
assert a.exchange(b.public_key())==b.exchange(a.public_key())
cipher=AESGCM(AESGCM.generate_key(bit_length=256));nonce=b'0'*12
assert cipher.decrypt(nonce,cipher.encrypt(nonce,b'buddy smoke test',None),None)==b'buddy smoke test'
assert Path('web/AudarrSyncSetup.exe').stat().st_size>1000000
assert Path('web/audarrsync-0.1.0-py3-none-any.whl').stat().st_size>10000
for command in (['7z','i'],['flac','--version'],['ffmpeg','-version'],['songrec','audio-file-to-recognized-song','--help']):
 subprocess.run(command,check=True,capture_output=True,timeout=30)
with tempfile.TemporaryDirectory() as folder:
 sample=Path(folder)/'synthetic.wav'
 with wave.open(str(sample),'wb') as output:
  output.setparams((1,2,16000,0,'NONE','not compressed'))
  output.writeframes(b''.join(struct.pack('<h',int(8000*math.sin(2*math.pi*440*i/16000))) for i in range(48000)))
 assert abs(mutagen.File(sample).info.length-3)<0.01
 audio=subprocess.run(['ffmpeg','-nostdin','-v','error','-i',str(sample),'-ac','1','-ar','16000','-f','s16le','pipe:1'],check=True,capture_output=True,timeout=20)
 assert len(audio.stdout)==96000
 fingerprint=subprocess.run(['songrec','audio-file-to-fingerprint',str(sample)],check=True,capture_output=True,timeout=30)
 assert len(fingerprint.stdout.strip())>20
print(json.dumps({'version':VERSION,'native_machine':platform.machine(),'audio_decode_and_fingerprint':True,'artwork_qr_crypto':True}))
PY
NAME="audarr-smoke-$ARCH-$$"
docker run -d --name "$NAME" -p 127.0.0.1:18690:8690 "$IMAGE" python -m audarr --no-jobs
trap 'docker logs "$NAME"; docker rm -fv "$NAME"' EXIT
for attempt in $(seq 1 40); do
  if curl --fail --silent http://127.0.0.1:18690/ping; then
    docker exec "$NAME" python -c 'import os; assert os.stat("/proc/1").st_uid == 1000'
    exit 0
  fi
  sleep 1
done
exit 1
