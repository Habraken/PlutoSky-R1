#!/usr/bin/env python3
"""Build the RX backend; --arm links a private local-only libiio statically."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess

p=argparse.ArgumentParser()
p.add_argument('--arm',action='store_true')
p.add_argument('--strip',action='store_true',help='Strip symbols from the ARM deployment binary')
p.add_argument('--output',type=Path,required=True)
p.add_argument('--cariboulite',type=Path,default=Path(__file__).resolve().parents[3]/'cariboulite')
a=p.parse_args()
if a.strip and not a.arm:p.error('--strip is supported for the ARM deployment build')
here=Path(__file__).resolve().parent
root=here.parents[1]
src=a.cariboulite.resolve()/'software/libcariboulite/src'
sources=[here/'backend.c',here/'source.c',here/'wire.c',here/'squelch.c',here/'gain.c']+[src/n for n in ('noise_squelch.c','nbfm_demod.c','nbfm_demod_dsp.c','wbfm_demod.c','am_demod.c')]
cmd=['cc']
libiio=[]
if a.arm:
    tool=root/'local/toolchains/zig-aarch64-macos-0.15.2/zig'
    iio=root/'local/toolchains/libiio-0.26'
    build=root/'local/pluto-rx-backend/libiio-build'
    if not tool.is_file() or not (iio/'CMakeLists.txt').is_file():
        p.error('Verified Zig 0.15.2 and libiio v0.26 sources are required under local/toolchains')
    compiler=here/'arm-cc.sh'
    subprocess.run(['cmake','-S',str(iio),'-B',str(build),'-DCMAKE_SYSTEM_NAME=Linux',
        '-DCMAKE_SYSTEM_PROCESSOR=arm','-DCMAKE_C_COMPILER='+str(compiler),
        '-DCMAKE_AR='+str(here/'arm-ar.sh'),'-DCMAKE_RANLIB='+str(here/'arm-ranlib.sh'),
        '-DCMAKE_BUILD_TYPE=Release','-DBUILD_SHARED_LIBS=OFF','-DWITH_LOCAL_BACKEND=ON',
        '-DWITH_LOCAL_MMAP_API=ON']+
        ['-D'+option+'=OFF' for option in ('WITH_LOCAL_CONFIG','WITH_HWMON',
        'WITH_IIOD','WITH_NETWORK_BACKEND','WITH_USB_BACKEND','WITH_SERIAL_BACKEND',
        'WITH_XML_BACKEND','WITH_TESTS','WITH_EXAMPLES','WITH_DOC','WITH_MAN','HAVE_DNS_SD')],check=True)
    subprocess.run(['cmake','--build',str(build),'--target','iio','-j','4'],check=True)
    # Repack with the target-aware archiver even if an existing CMake cache
    # retained Apple's host ar/ranlib commands from an earlier configuration.
    lib=build/'libiio-arm.a'
    objects=sorted((build/'CMakeFiles/iio.dir').glob('*.o'))
    if not objects:p.error('libiio objects missing')
    if lib.exists():lib.unlink()
    subprocess.run([str(tool),'ar','rcs',str(lib)]+[str(f) for f in objects],check=True)
    libiio=[lib]
    cmd=[str(compiler),'-DWITH_IIO','-I'+str(iio),'-static']
a.output=a.output.resolve();a.output.parent.mkdir(parents=True,exist_ok=True)
cmd+=['-std=c11','-O3','-DNDEBUG','-D_DEFAULT_SOURCE','-Wall','-Wextra','-I'+str(src)]
if a.strip:cmd+=['-s']
cmd += [str(f) for f in sources+libiio]+['-lm','-pthread','-o',str(a.output)]
subprocess.run(cmd,check=True)
tracked=sorted(set(sources+[here/'source.h',here/'wire.h',here/'squelch.h',here/'gain.h',here/'decimator.h',here/'readback.h']+list(src.glob('*.h'))))
data={'command':cmd,'compiler':subprocess.check_output([cmd[0],'--version'],text=True),
      'cariboulite_commit':subprocess.check_output(['git','-C',str(a.cariboulite),'rev-parse','HEAD'],text=True).strip(),
      'source_sha256':{str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in tracked},
      'libraries_sha256':{str(f):hashlib.sha256(f.read_bytes()).hexdigest() for f in libiio},
      'binary_sha256':hashlib.sha256(a.output.read_bytes()).hexdigest()}
a.output.with_suffix('.build.json').write_text(json.dumps(data,indent=2)+'\n')
print(a.output)
