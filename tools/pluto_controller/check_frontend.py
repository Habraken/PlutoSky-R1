#!/usr/bin/env python3
"""Generated nonmusical FM checks for frontend rates, offsets and transitions."""
import argparse,json,tempfile,time
from pathlib import Path
import numpy as np
from controller import Session
from jitter import JitterBuffer

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('binary',type=Path);p.add_argument('--report',type=Path);a=p.parse_args();report={}
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp)
  for profile,mode,offset,dev,rate in [('wide','nbfm',50000,2500,1000000),('voice','nbfm',50000,2500,1000000),('broadcast','wbfm',250000,50000,1000000),('voice','nbfm',50000,2500,4000000)]:
   n=np.arange(rate*3//2,dtype=float)
   iq=root/(profile+'.iq');pcm=root/(profile+'.pcm')
   phase=-2*np.pi*offset*n/rate+dev/1000*np.sin(2*np.pi*1000*n/rate)
   z=1000*np.exp(1j*phase);np.column_stack((z.real,z.imag)).round().astype('<i2').tofile(iq)
   s=Session([str(a.binary.resolve()),'--stdio','--input',str(iq),'--input-rate',str(rate),'--pcm',str(pcm)],JitterBuffer())
   try:
    caps=s.command('status')['capabilities']['frontend_profiles'];assert len(caps['profiles'])==3
    r=s.command(f'configure 430275000 {mode} {profile}');assert not r.get('error'),r
    r=s.command('start');assert r['state']=='running',r
    expected=500000 if profile=='voice' else 1000000
    assert r['rate_hz']==expected,r
    time.sleep(.2);epoch=s.epoch
    bad=s.command('configure 430275000 '+('wbfm voice' if mode=='nbfm' else 'nbfm broadcast'))
    assert bad.get('error'),bad
    running=s.command('status');assert running['state']=='running' and s.epoch==epoch
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
     final=s.command('status')
     if final['state']=='completed':break
     time.sleep(.03)
    assert final['state']=='completed' and final['errors']==0,final
    assert final['processed_pairs']==int(len(n)*expected/rate),final
    assert abs(final['pcm_samples']-72000)<100,final
   finally:s.close()
   data=np.fromfile(pcm,dtype='<i2').astype(float)[12000:60000]
   t=np.arange(len(data));carrier=np.exp(-2j*np.pi*1000*t/48000)
   power=np.mean(data**2);tone=2*abs(np.mean(data*carrier))**2
   assert power>100000 and tone/power>.97,(profile,power,tone/power)
   report[profile+('_4m' if rate==4000000 else '')]={'mode':mode,'dsp_rate_hz':expected,'pcm_samples':final['pcm_samples'],'tone_power_fraction':tone/power,'invalid_preserves_stream':True,'audio':'generated 1kHz FM only; discarded'}
 if a.report:a.report.write_text(json.dumps(report,indent=2)+'\n')
 print(json.dumps(report,indent=2))
if __name__=='__main__':main()
