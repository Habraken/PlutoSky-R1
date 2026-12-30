#!/usr/bin/env python3
"""Build on the Linux CaribouLite host against its existing SDK/driver ABI."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

p=argparse.ArgumentParser(description=__doc__)
p.add_argument('--cariboulite',type=Path,default=Path.home()/'src/cariboulite')
p.add_argument('--library',type=Path,help='Existing libcariboulite.so (default CHECKOUT/build/libcariboulite.so)')
p.add_argument('--output',type=Path,required=True)
a=p.parse_args()
checkout=a.cariboulite.resolve();src=checkout/'software/libcariboulite/src'
library=(a.library or checkout/'build/libcariboulite.so').resolve()
if not library.is_file():p.error('Build the matching CaribouLite SDK first; no driver/firmware update is performed here')
here=Path(__file__).resolve().parent;shared=here.parent/'pluto_rx_backend'
sources=[shared/'backend.c',shared/'wire.c',shared/'squelch.c',shared/'gain.c',here/'source.c']+[src/n for n in ('radio_profile.c','noise_squelch.c','nbfm_demod.c','nbfm_demod_dsp.c','wbfm_demod.c','am_demod.c')]
output=a.output.resolve();output.parent.mkdir(parents=True,exist_ok=True)
command=['cc','-std=c11','-O3','-DNDEBUG','-D_DEFAULT_SOURCE','-Wall','-Wextra',
         '-I'+str(src),'-I'+str(shared)]+[str(f) for f in sources]+[
         str(library),'-Wl,-rpath,'+str(library.parent),'-lm','-pthread','-o',str(output)]
subprocess.run(command,check=True)
tracked=sources+[shared/'source.h',shared/'wire.h',shared/'squelch.h',shared/'gain.h']+list(src.glob('*.h'))
report={'command':command,'cariboulite_commit':subprocess.check_output(['git','-C',str(checkout),'rev-parse','HEAD'],text=True).strip(),
        'source_sha256':{str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in tracked},
        'library_sha256':hashlib.sha256(library.read_bytes()).hexdigest(),
        'binary_sha256':hashlib.sha256(output.read_bytes()).hexdigest()}
output.with_suffix('.build.json').write_text(json.dumps(report,indent=2)+'\n')
print(output)
