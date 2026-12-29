#!/usr/bin/env python3
"""Native backend integration; portable-core tests do not require this binary."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import time
import numpy as np
from controller import Session
from jitter import JitterBuffer

p=argparse.ArgumentParser();p.add_argument('binary',type=Path);p.add_argument('--report',type=Path)
a=p.parse_args();binary=str(a.binary.resolve());results={}
with tempfile.TemporaryDirectory(prefix='pluto-stdio-') as tmp:
    path=Path(tmp)/'tone.iq';n=np.arange(1000000,dtype=np.float64)
    phase=-2*np.pi*50000*n/1000000+(2500/600)*np.sin(2*np.pi*600*n/1000000)
    data=np.column_stack((400*np.cos(phase),400*np.sin(phase))).round().astype('<i2').tobytes()
    path.write_bytes(data*3)
    session=Session([binary,'--stdio','--input',str(path)],JitterBuffer())
    try:
        assert session.command('start')['state']=='running'
        time.sleep(.2)
        assert session.command('status')['received_pairs']>0
        assert session.command('stop')['state']=='idle'
        assert session.command('start')['state']=='running'
        assert session.close()
        assert session.samples>0 and session.gaps==0
        results['stream_start_stop_restart']='passed'
    finally:
        if session.process.poll() is None:session.close()
    session=Session([binary,'--stdio','--input',str(path)],JitterBuffer())
    assert session.command('start')['state']=='running'
    session.process.stdin.close()
    assert session.process.wait(timeout=5)==0
    session.reader.join(timeout=2);session.close()
    results['stdin_disconnect_cleanup']='passed'
    blocked=subprocess.Popen([binary,'--stdio','--input',str(path)],stdin=subprocess.PIPE,stdout=subprocess.PIPE)
    begin=time.monotonic()
    try:
        blocked.stdin.write(b'start\n');blocked.stdin.flush()
        assert blocked.wait(timeout=8)==0
        results['blocked_output_shutdown_seconds']=time.monotonic()-begin
    finally:
        if blocked.poll() is None:blocked.kill();blocked.wait()
        blocked.stdin.close();blocked.stdout.close()
text=json.dumps(results,indent=2)+'\n'
if a.report:a.report.write_text(text)
print(text,end='')
