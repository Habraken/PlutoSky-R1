#!/usr/bin/env python3
"""Exercise delayed JFFS2 space reporting and persistent low-space failure."""
from pathlib import Path
import subprocess,tempfile
source=Path(__file__).with_name('upgrade.sh').read_text()
block=source.split('# BEGIN bounded flash-space check\n',1)[1].split('# END bounded flash-space check',1)[0]
functions='''set -eu
sync() { :; }
sleep() { :; }
df() {
 n=$(cat "$SPACE_COUNTER"); n=$((n+1)); printf '%s\\n' "$n" > "$SPACE_COUNTER"
 free=224
 if test "$SPACE_CASE" = ready; then free=312; fi
 if test "$SPACE_CASE" = delayed && test "$n" -ge 3; then free=312; fi
 printf 'Filesystem 1K-blocks Used Available Use%% Mounted\\n'
 printf 'mtd2 896 584 %s 65%% /mnt/jffs2\\n' "$free"
}
'''
with tempfile.TemporaryDirectory() as tmp:
 counter=Path(tmp)/'counter'
 for case,expected,count in [('ready',0,1),('delayed',0,3),('low',1,10)]:
  counter.write_text('0\n')
  import os
  result=subprocess.run(['sh','-c',functions+block],env={**os.environ,'SPACE_COUNTER':str(counter),'SPACE_CASE':case},capture_output=True,text=True)
  assert result.returncode==expected,(case,result)
  assert int(counter.read_text())==count,(case,counter.read_text())
  if case=='low':assert 'Insufficient flash space' in result.stderr
print('Flash-space checks passed: ready, delayed reclamation, bounded low-space failure.')
