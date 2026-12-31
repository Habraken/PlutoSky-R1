"""Read-only RSSI metadata, freshness and missing-reading compatibility."""
import copy
import unittest
from unittest.mock import patch
from receiver import Receiver,rssi_feature

PLUTO={'version':1,'unit':'dB','reference':'relative','calibrated':False,'decimal_places':2}
CARIBOU={'version':1,'unit':'dBm','reference':'nominal_input','calibrated':False,'decimal_places':0}
CAPS={'version':1,'available':True,'modes':['nbfm','wbfm'],'frequency_ranges_hz':[[70000000,5999750000]],'audio_rate_hz':48000,'audio_channels':1,'controls':['rx','frequency','mode'],'rssi':PLUTO}

class RssiTests(unittest.TestCase):
 def test_optional_version_and_explicit_units(self):
  self.assertIsNone(rssi_feature(None));self.assertIsNone(rssi_feature({}))
  self.assertEqual(rssi_feature(CAPS),PLUTO)
  self.assertEqual(rssi_feature({**CAPS,'rssi':CARIBOU}),CARIBOU)
  for change in ({'version':2},{'version':True},{'unit':'dBm'},{'reference':'absolute'},{'calibrated':True},{'calibrated':0},{'decimal_places':False},{'decimal_places':8},{'unit':[]}):
   self.assertIsNone(rssi_feature({**CAPS,'rssi':{**PLUTO,**change}}),change)
 def test_status_age_does_not_refresh_on_unrelated_changes(self):
  r=Receiver(discard=True)
  try:
   clock=[100.0]
   with patch('receiver.time.monotonic',side_effect=lambda:clock[0]):
    self.assertIsNone(r.snapshot()['backend_age_ms'])
    r._publish(backend={'state':'running','rssi':{'value':123.25}})
    clock[0]+=3;r._publish(busy=False)
    self.assertAlmostEqual(r.snapshot()['backend_age_ms'],3000)
    r._publish(backend={'state':'running','rssi':{'value':None}})
    self.assertEqual(r.snapshot()['backend_age_ms'],0)
  finally:r.close()
 def fake(self,legacy=False):
  calls=[]
  class FakeSession:
   def __init__(self,*args):
    self.value=123.25;self.latest={'state':'idle','receiver_control_version':1,'radio_type':'pluto','capabilities':copy.deepcopy(CAPS)}
    if legacy:del self.latest['capabilities']['rssi']
   def command(self,text,**kwargs):
    calls.append(text)
    if text=='start':self.latest['state']='running'
    if text=='stop':self.latest['state']='idle'
    self.latest['rssi']={'value':self.value if self.latest['state']=='running' else None}
    return copy.deepcopy(self.latest)
   def close(self):calls.append('close');return True
  return FakeSession,calls
 def test_missing_reading_keeps_rx_and_no_rssi_write_commands(self):
  fake,calls=self.fake()
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    s=r.execute('start',r.defaults);self.assertEqual(s['rssi_feature'],PLUTO)
    self.assertEqual(s['backend']['rssi']['value'],123.25)
    r.session.value=None;r._publish(backend=r._command('status'))
    self.assertTrue(r.snapshot()['connected']);self.assertIsNone(r.snapshot()['backend']['rssi']['value'])
    self.assertFalse(any('rssi' in c for c in calls));self.assertNotIn('close',calls)
   finally:r.close()
 def test_legacy_backend_still_receives(self):
  fake,calls=self.fake(legacy=True)
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    s=r.execute('start',r.defaults);self.assertIsNone(s['rssi_feature']);self.assertTrue(s['connected'])
   finally:r.close()
 def test_http_numeric_and_unit_metadata(self):
  import json,threading,urllib.request
  from ui import make_server
  fake,calls=self.fake()
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True);server,url=make_server(r);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   try:
    r.execute('start',r.defaults)
    req=urllib.request.Request(url.split('/#')[0]+'/api/state',headers={'X-Receiver-Token':url.split('#')[1]})
    with urllib.request.urlopen(req) as response:state=json.load(response)
    self.assertEqual(state['backend']['rssi']['value'],123.25);self.assertEqual(state['rssi_feature'],PLUTO)
    self.assertGreaterEqual(state['backend_age_ms'],0)
   finally:server.shutdown();thread.join();server.server_close();r.close()

if __name__=='__main__':unittest.main()
