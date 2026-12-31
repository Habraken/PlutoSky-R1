#!/usr/bin/env python3
"""Generated FM and parser checks for every Pluto software-filter choice."""
import argparse,json,tempfile,time
from pathlib import Path
import numpy as np
from controller import Session
from jitter import JitterBuffer

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('binary',type=Path);p.add_argument('--report',type=Path);p.add_argument('--hardware-rate',type=int,choices=(3000000,4000000),default=4000000);a=p.parse_args();report={}
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp);rate=a.hardware_rate;n=np.arange(rate,dtype=float)
  for mode,offset,dev in [('nbfm',50000,2500),('wbfm',250000,50000)]:
   phase=-2*np.pi*offset*n/rate+dev/1000*np.sin(2*np.pi*1000*n/rate)
   z=1000*np.exp(1j*phase);np.column_stack((z.real,z.imag)).round().astype('<i2').tofile(root/(mode+'.iq'))
  del phase,z,n
  cases=[('nbfm',1000000,200000,250000),('nbfm',1000000,350000,375000),('nbfm',1000000,1000000,500000),('nbfm',500000,200000,125000),('nbfm',500000,500000,175000),('wbfm',1000000,800000,500000),('wbfm',1000000,900000,500000),('wbfm',1000000,1000000,500000)]
  for mode,dsp,bw,cut in cases:
   pcm=root/'audio.pcm';s=Session([str(a.binary.resolve()),'--stdio','--input',str(root/(mode+'.iq')),'--input-rate',str(rate),'--pcm',str(pcm)],JitterBuffer())
   try:
    command=f'configure 430275000 {mode} custom {dsp} {bw} {cut} {rate}'
    r=s.command(command);assert not r.get('error'),r
    assert r['frontend']['configured']['digital_cutoff_hz']==cut,r
    r=s.command('start');assert r['state']=='running',r
    time.sleep(.15);epoch=s.epoch
    bad=['configure 430275000 wbfm custom 500000 200000 125000','configure 430275000 nbfm custom 500000 200000 500000','configure 430275000 nbfm custom 500000 -1 125000','configure 430275000 nbfm custom 500000 200000 125000 trailing','configure 430275000 nbfm custom 500000 184467440737095516160 125000','configure 430275000 nbfm custom 500000 200000 nan','configure 430275000 nbfm custom 500000 200000']
    for c in bad:
     with s.command_lock:
      s.process.stdin.write((c+'\n').encode());s.process.stdin.flush();assert s.responses.get(timeout=2).get('error'),c
    assert s.command('status')['state']=='running' and s.epoch==epoch
    deadline=time.monotonic()+5
    while time.monotonic()<deadline:
     final=s.command('status')
     if final['state']=='completed':break
     time.sleep(.025)
    assert final['state']=='completed' and final['errors']==0,final
    assert final['processed_pairs']==dsp and abs(final['pcm_samples']-48000)<100,final
   finally:s.close()
   data=np.fromfile(pcm,dtype='<i2').astype(float)[12000:40000];t=np.arange(len(data));carrier=np.exp(-2j*np.pi*1000*t/48000)
   # Use a least-squares sine/cosine fit to avoid leakage from a non-integer window.
   design=np.column_stack((carrier.real,-carrier.imag,np.ones(len(data))))
   fitted=design@np.linalg.lstsq(design,data,rcond=None)[0];fraction=1-np.mean((data-fitted)**2)/np.mean(data**2)
   assert fraction>.98,(mode,dsp,cut,fraction)
   report[f'{mode}-{dsp}-{bw}-{cut}']={'tone_power_fraction':fraction,'pcm_samples':final['pcm_samples'],'malformed_rejected':len(bad),'audio':'generated 1kHz FM only; discarded'}
 if a.report:a.report.write_text(json.dumps(report,indent=2)+'\n')
 print(json.dumps(report,indent=2))
if __name__=='__main__':main()
