#!/usr/bin/env python3
"""Check a conducted 600 Hz test tone after the backend's settling mute."""
import argparse
import json
from pathlib import Path
import numpy as np

p=argparse.ArgumentParser()
p.add_argument('pcm',type=Path)
p.add_argument('--report',type=Path,required=True)
a=p.parse_args()
if a.pcm.stat().st_size%2:p.error('incomplete S16 sample')
x=np.fromfile(a.pcm,dtype='<i2').astype(float)
if len(x)<9600:p.error('at least 200 ms of audio required')
windows=[]
for j in range(4800,len(x)-4800+1,4800):
    y=x[j:j+4800];f=np.fft.rfftfreq(len(y),1/48000)
    power=abs(np.fft.rfft((y-y.mean())*np.hanning(len(y))))**2
    denominator=power[(f>=100)&(f<=5000)].sum()
    windows.append({'start_seconds':j/48000,'tone_hz':float(f[power.argmax()]),
        'tone_fraction':float(power[(f>=590)&(f<=610)].sum()/denominator) if denominator else 0,
        'rms':float(np.sqrt(np.mean(y*y)))})
report={'samples':len(x),'duration_seconds':len(x)/48000,
    'startup_100ms_silent':bool(np.all(x[:4800]==0)),
    'clipped_samples':int(np.sum(abs(x)>=32767)),
    'windows_checked':len(windows),'tone_hz_values':sorted(set(v['tone_hz'] for v in windows)),
    'minimum_tone_fraction':min(v['tone_fraction'] for v in windows),
    'rms_min':min(v['rms'] for v in windows),'rms_max':max(v['rms'] for v in windows)}
report['passed']=report['startup_100ms_silent'] and report['clipped_samples']==0 and \
    report['tone_hz_values']==[600.0] and report['minimum_tone_fraction']>.98
a.report.write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report,indent=2))
raise SystemExit(0 if report['passed'] else 1)
