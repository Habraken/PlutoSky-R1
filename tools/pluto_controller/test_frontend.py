"""Frontend capability validation, legacy compatibility and applied verification."""
import copy
import unittest
from unittest.mock import patch
from receiver import Receiver,frontend_feature,frontend_choice,verify_frontend

WIDE={'id':'wide','label':'Wide','modes':['nbfm','wbfm'],'phy_rate_hz':4000000,'rate_hz':1000000,'bandwidth_hz':1000000,'digital_cutoff_hz':500000}
VOICE={**WIDE,'id':'voice','label':'Voice','modes':['nbfm'],'rate_hz':500000,'bandwidth_hz':200000,'digital_cutoff_hz':175000}
FEATURE={'version':1,'default':'wide','restart_required':True,'profiles':[WIDE,VOICE]}
CAPS={'version':1,'available':True,'modes':['nbfm','wbfm'],'frequency_ranges_hz':[[70000000,5999750000]],'audio_rate_hz':48000,'audio_channels':1,'controls':['rx','frequency','mode','frontend_profiles'],'frontend_profiles':FEATURE}

class FrontendTests(unittest.TestCase):
 def test_validated_feature(self):
  self.assertEqual(frontend_feature(CAPS),FEATURE)
  for change in ({'version':2},{'version':True},{'restart_required':False},{'default':'missing'},{'profiles':[WIDE,WIDE]},{'profiles':[{**WIDE,'id':'wide; touch bad'}]},{'profiles':[{**WIDE,'rate_hz':True}]},{'profiles':[{**WIDE,'digital_cutoff_hz':900000}]}):
   self.assertIsNone(frontend_feature({**CAPS,'frontend_profiles':{**FEATURE,**change}}),change)
  self.assertIsNone(frontend_feature(None))
 def test_mode_validation_and_legacy(self):
  self.assertEqual(frontend_choice(None,'nbfm',FEATURE),WIDE)
  self.assertEqual(frontend_choice('voice','nbfm',FEATURE),VOICE)
  for key,mode in [('voice','wbfm'),('missing','nbfm'),('wide\nquit','nbfm')]:
   with self.assertRaises(ValueError):frontend_choice(key,mode,FEATURE)
  self.assertIsNone(frontend_choice(None,'nbfm',None))
  with self.assertRaises(ValueError):frontend_choice('voice','nbfm',None)
 def test_all_readbacks_required(self):
  actual={k:v for k,v in VOICE.items() if k not in ('label','modes')}
  verify_frontend({'frontend':{'applied':actual}},VOICE)
  for key in actual:
   with self.assertRaises(RuntimeError):verify_frontend({'frontend':{'applied':{**actual,key:None}}},VOICE)
 def fake(self,mismatch=False,legacy=False):
  calls=[]
  class FakeSession:
   def __init__(self,*args):
    self.latest={'state':'idle','receiver_control_version':1,'radio_type':'pluto'}
    if not legacy:self.latest['capabilities']=copy.deepcopy(CAPS)
   def command(self,text,**kwargs):
    calls.append(text)
    if text.startswith('configure '):
     fields=text.split();p=VOICE if fields[-1]=='voice' else WIDE
     actual={k:v for k,v in p.items() if k not in ('label','modes')}
     if mismatch:actual['bandwidth_hz']=123
     self.latest['frontend']={'requested':p['id'],'applied':actual}
     self.latest['mode']=fields[2]
    if text=='start':self.latest['state']='running'
    return copy.deepcopy(self.latest)
   def close(self):calls.append('close');return True
  return FakeSession,calls
 def test_atomic_station_and_profile_request(self):
  fake,calls=self.fake()
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    r.execute('start',{**r.defaults,'frontend':'voice'})
    self.assertIn('configure 430100000 nbfm voice',calls)
    self.assertEqual(r.snapshot()['backend']['frontend']['applied']['rate_hz'],500000)
    calls.clear()
    with self.assertRaises(ValueError):r.execute('tune',{'frequency_mhz':'92.6','mode':'wbfm','frontend':'voice'})
    self.assertEqual(calls,[]);self.assertTrue(r.snapshot()['connected'])
   finally:r.close()
 def test_bad_readback_disconnects(self):
  fake,calls=self.fake(mismatch=True)
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    with self.assertRaisesRegex(RuntimeError,'readback mismatch'):r.execute('start',{**r.defaults,'frontend':'voice'})
    self.assertFalse(r.snapshot()['connected']);self.assertIn('close',calls)
   finally:r.close()
 def test_http_applies_profile_and_rejects_bad_mode_before_reconfigure(self):
  import json,threading,urllib.request,urllib.error
  from ui import make_server
  fake,calls=self.fake()
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True);server,url=make_server(r)
   thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   def request(data):
    req=urllib.request.Request(url.split('/#')[0]+'/api/action',data=json.dumps(data).encode(),headers={'X-Receiver-Token':url.split('#')[1],'Content-Type':'application/json'})
    return urllib.request.urlopen(req)
   try:
    with request({'action':'start',**r.defaults,'frontend':'voice'}) as response:state=json.load(response)
    self.assertEqual(state['backend']['frontend']['applied']['rate_hz'],500000)
    calls.clear()
    try:
     request({'action':'tune','frequency_mhz':'92.6','mode':'wbfm','frontend':'voice'})
     self.fail('Invalid mode/profile accepted')
    except urllib.error.HTTPError as error:
     self.assertEqual(error.code,400);error.close()
    self.assertEqual(calls,[]);self.assertTrue(r.snapshot()['connected'])
   finally:server.shutdown();thread.join();server.server_close();r.close()
 def test_legacy_omits_profile_argument(self):
  fake,calls=self.fake(legacy=True)
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    r.execute('start',r.defaults);self.assertIn('configure 430100000 nbfm',calls)
    self.assertNotIn('configure 430100000 nbfm wide',calls)
   finally:r.close()

if __name__=='__main__':unittest.main()
