"""Build a portable provider zipapp, separate from the Audarr core distribution."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile
import zipapp

parser=argparse.ArgumentParser();parser.add_argument('--output',required=True);args=parser.parse_args()
root=Path(__file__).resolve().parents[1];output=Path(args.output).resolve();output.parent.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory(prefix='audarr-youtube-package-') as temporary:
    stage=Path(temporary)
    subprocess.run([sys.executable,'-m','pip','install','--no-compile','--target',str(stage),str(root/'plugins/youtube')],check=True)
    (stage/'__main__.py').write_text('from audarr_youtube import main\nraise SystemExit(main())\n')
    zipapp.create_archive(stage,output,interpreter='/usr/bin/env python3',compressed=True)
print(output.name,output.stat().st_size)
