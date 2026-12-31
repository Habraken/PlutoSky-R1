#!/usr/bin/env python3
"""Verify native replay exposes RSSI capability but never invents a measurement."""
import argparse,json,tempfile,time
from pathlib import Path
from controller import Session
from jitter import JitterBuffer
from receiver import rssi_feature
p=argparse.ArgumentParser(description=__doc__);p.add_argument('binary',type=Path);p.add_argument('--report',type=Path);a=p.parse_args()
with tempfile.TemporaryDirectory() as tmp:
 iq=Path(tmp)/'silence.iq';iq.write_bytes(bytes(4000000))
 s=Session([str(a.binary.resolve()),'--stdio','--input',str(iq)],JitterBuffer())
 try:
  first=s.command('status');feature=rssi_feature(first['capabilities']);assert feature['reference']=='relative'
  assert first['rssi']['value'] is None
  s.command('start');time.sleep(.1);epoch=s.epoch
  sizes=[]
  for _ in range(3):
   r=s.command('status');assert r['state']=='running' and r['rssi']['value'] is None and s.epoch==epoch,r
   sizes.append(len(json.dumps(r,separators=(',',':'))));time.sleep(.05)
  assert s.command('stop')['rssi']['value'] is None
 finally:s.close()
 report={'file_rssi_value_always_null':True,'capability':feature,'reads_preserve_epoch':True,'max_status_bytes':max(sizes),'audio':'zero IQ; discarded'}
 if a.report:a.report.write_text(json.dumps(report,indent=2)+'\n')
 print(json.dumps(report,indent=2))
