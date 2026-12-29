#!/usr/bin/env python3
"""Build against unchanged CaribouLite DSP sources; optionally cross-compile."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess

p = argparse.ArgumentParser()
p.add_argument('--cariboulite', type=Path, default=Path(__file__).resolve().parents[3] / 'cariboulite')
p.add_argument('--output', type=Path, required=True)
p.add_argument('--cc', default=os.environ.get('CC', 'cc'), help='Compiler command, e.g. "zig cc -target arm-linux-musleabihf -mcpu=cortex_a9"')
p.add_argument('--static', action='store_true')
a = p.parse_args()
src = a.cariboulite.resolve() / 'software/libcariboulite/src'
sources = [Path(__file__).with_name('bench.c').resolve()] + [src / n for n in (
    'nbfm_demod.c', 'nbfm_demod_dsp.c', 'wbfm_demod.c', 'am_demod.c')]
if any(not f.is_file() for f in sources):
    p.error('CaribouLite DSP source files missing')
a.output = a.output.resolve()
a.output.parent.mkdir(parents=True, exist_ok=True)
cmd = shlex.split(a.cc) + ['-std=c11', '-O3', '-DNDEBUG', '-D_DEFAULT_SOURCE',
    '-Wall', '-Wextra', '-I'+str(src)] + [str(f) for f in sources] + ['-lm', '-o', str(a.output)]
if a.static:
    cmd.append('-static')
subprocess.run(cmd, check=True)
revision = subprocess.check_output(['git', '-C', str(a.cariboulite), 'rev-parse', 'HEAD'], text=True).strip()
tracked = sorted(set(sources + list(src.glob('*.h'))))
manifest = {'command': cmd, 'compiler': subprocess.check_output(shlex.split(a.cc)+['--version'],text=True),
    'cariboulite_commit': revision,
    'source_sha256': {str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in tracked},
    'binary_sha256': hashlib.sha256(a.output.read_bytes()).hexdigest()}
a.output.with_suffix('.build.json').write_text(json.dumps(manifest, indent=2)+'\n')
print(a.output)
