#!/usr/bin/env python3
"""Exercise the real socket/threads/queue/DSP with a paced file adapter."""
import argparse
import json
from pathlib import Path
import signal
import socket
import subprocess
import tempfile
import time
import numpy as np

p=argparse.ArgumentParser()
p.add_argument('binary',type=Path)
p.add_argument('--report',type=Path)
a=p.parse_args();binary=str(a.binary.resolve());results={}
with tempfile.TemporaryDirectory(prefix='pluto-rx-',dir='/tmp') as tmp:
    root=Path(tmp);root.chmod(0o700)
    source=root/'tone.iq';n=np.arange(3000000,dtype=np.float64)
    phase=2*np.pi*(-50000*n/1000000)+(2500/600)*np.sin(2*np.pi*600*n/1000000)
    np.column_stack((400*np.cos(phase),400*np.sin(phase))).round().astype('<i2').tofile(source)
    def launch(name,*extra,input_file=source):
        sock=root/(name+'.sock');pcm=root/(name+'.pcm')
        proc=subprocess.Popen([binary,'--socket',str(sock),'--input',str(input_file),
            '--pcm',str(pcm),*extra],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        deadline=time.monotonic()+5
        while not sock.exists():
            if proc.poll() is not None:raise AssertionError(proc.communicate())
            if time.monotonic()>deadline:proc.kill();raise AssertionError('socket startup timeout')
            time.sleep(.01)
        return proc,sock,pcm
    def command(sock,text):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
            s.settimeout(5);s.connect(str(sock));s.sendall((text+'\n').encode());reply=b''
            while chunk:=s.recv(4096):reply+=chunk
        return json.loads(reply)
    def completed(sock):
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            s=command(sock,'status')
            if s['state']!='running':return s
            time.sleep(.05)
        raise AssertionError('completion timeout')
    proc,sock,pcm=launch('normal','--seconds','2')
    try:
        assert command(sock,'status')['state']=='idle'
        assert command(sock,'nonsense')['error']=='unknown command'
        duplicate=subprocess.run([binary,'--socket',str(sock)],capture_output=True,timeout=5)
        assert duplicate.returncode and sock.exists()
        assert command(sock,'start')['state']=='running'
        for invalid in ('configure 1 wbfm', 'configure 999999999999999999999999 nbfm',
                        'configure 98100000 am', 'configure 98100000 wbfm trailing'):
            assert command(sock,invalid)['error']=='unknown command'
            current=command(sock,'status')
            assert current['state']=='running' and current['signal_hz']==430100000,current
        time.sleep(.15);before=command(sock,'status')['received_pairs']
        assert command(sock,'start')['received_pairs']>=before
        s=completed(sock)
        assert s['state']=='completed' and s['errors']==0,s
        assert s['received_pairs']==s['processed_pairs']==2000000,s
        assert s['queue_drops']==s['observed_gaps']==0,s
        assert s['muted_samples']==4800 and s['hardware_lost_pairs'] is None,s
        x=np.fromfile(pcm,dtype='<i2').astype(float)
        assert np.all(x[:4800]==0)
        x=x[4800:];f=np.fft.rfftfreq(len(x),1/48000)
        power=abs(np.fft.rfft((x-x.mean())*np.hanning(len(x))))**2
        hz=float(f[power.argmax()]);assert abs(hz-600)<2,hz
        results['normal']={**s,'tone_hz':hz}
        assert command(sock,'stop')['state']=='idle'
        assert command(sock,'start')['state']=='running'
        time.sleep(.15)
        assert command(sock,'stop')['state']=='idle'
        assert command(sock,'stop')['state']=='idle'
        assert command(sock,'start')['state']=='running'
        proc.send_signal(signal.SIGTERM);assert proc.wait(timeout=5)==0
        assert not sock.exists()
        results['restart_and_signal_shutdown']='passed'
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
    # Refuse aliasing output onto the source; a failed start must preserve IQ.
    same=root/'same.sock';size=source.stat().st_size
    proc=subprocess.Popen([binary,'--socket',str(same),'--input',str(source),'--pcm',str(source)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+5
        while not same.exists():
            assert proc.poll() is None
            assert time.monotonic()<deadline
            time.sleep(.01)
        assert command(same,'start')['state']=='fault'
        assert source.stat().st_size==size
        command(same,'quit');assert proc.wait(timeout=5)==1
        results['input_output_alias']='rejected without truncating input'
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
    proc,sock,pcm=launch('overload','--queue-blocks','2','--diagnostic-delay-ms','20')
    try:
        command(sock,'start');s=completed(sock)
        assert s['state']=='completed' and s['errors']==0,s
        assert s['queue_drops']>0 and s['observed_gaps']>0,s
        assert s['dsp_resets']==s['observed_gaps'],s
        assert s['queue_max']<=2,s
        assert s['processed_pairs']+s['dropped_pairs']==s['received_pairs']==3000000,s
        results['forced_overload']=s
        command(sock,'quit');assert proc.wait(timeout=5)==0
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
    bad=root/'bad.iq';bad.write_bytes(b'abc')
    proc,sock,pcm=launch('bad',input_file=bad)
    try:
        s=command(sock,'start');assert s['state']=='fault',s
        command(sock,'quit');assert proc.wait(timeout=5)==1
        results['truncated_input']='rejected without starting workers'
    finally:
        if proc.poll() is None:proc.kill();proc.wait()
text=json.dumps(results,indent=2)+'\n'
if a.report:a.report.write_text(text)
print(text,end='')
