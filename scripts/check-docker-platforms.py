"""Require usable AMD64 and ARM64 entries in a registry image index."""
import json
import subprocess
import sys

image=sys.argv[1]
manifest=json.loads(subprocess.check_output(['docker','buildx','imagetools','inspect','--raw',image],text=True))
platforms={(p.get('platform',{}).get('os'),p.get('platform',{}).get('architecture')) for p in manifest.get('manifests',[])}
assert {('linux','amd64'),('linux','arm64')}<=platforms,platforms
if len(sys.argv)>2:
    amd64=[p['digest'] for p in manifest['manifests'] if p.get('platform',{}).get('architecture')=='amd64' and p.get('platform',{}).get('os')=='linux']
    assert amd64==[sys.argv[2]],'Existing AMD64 image changed: '+str(amd64)
print(image+': linux/amd64 and linux/arm64 verified')
