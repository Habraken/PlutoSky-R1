"""Advanced frontend combinations, typed HTTP inputs and verified applied state."""
import copy
import unittest
from unittest.mock import patch
from receiver import Receiver,frontend_controls,frontend_choice
from test_frontend import CAPS as BASE,FEATURE

OPTIONS={'version':1,'restart_required':True,'options':[
 {'modes':['nbfm'],'phy_rate_hz':4000000,'rate_hz':1000000,'bandwidths_hz':[200000,250000,500000,800000,1000000],'digital_cutoffs_hz':[250000,375000,500000]},
 {'modes':['nbfm'],'phy_rate_hz':4000000,'rate_hz':500000,'bandwidths_hz':[200000,250000,500000,1000000],'digital_cutoffs_hz':[125000,175000]},
 {'modes':['wbfm'],'phy_rate_hz':4000000,'rate_hz':1000000,'bandwidths_hz':[800000,1000000],'digital_cutoffs_hz':[500000]}]}
CAPS={**BASE,'controls':[*BASE['controls'],'frontend_controls'],'frontend_controls':OPTIONS}
CUSTOM={'rate_hz':500000,'bandwidth_hz':250000,'digital_cutoff_hz':125000}

class AdvancedFrontendTests(unittest.TestCase):
 def test_optional_strict_versioned_metadata(self):
  self.assertEqual(frontend_controls(CAPS),OPTIONS)
  for change in ({'version':2},{'version':True},{'restart_required':False},{'options':[]},{'options':[OPTIONS['options'][0]]*2}):
   self.assertIsNone(frontend_controls({**CAPS,'frontend_controls':{**OPTIONS,**change}}))
  for change in ({'rate_hz':True},{'digital_cutoffs_hz':[500001]},{'bandwidths_hz':[250000,200000]},{'bandwidths_hz':[200000,200000]},{'modes':['am']}):
   bad={**OPTIONS,'options':[{**OPTIONS['options'][0],**change}]}
   self.assertIsNone(frontend_controls({**CAPS,'frontend_controls':bad}))
  self.assertIsNone(frontend_controls(BASE))
 def test_entire_combination_and_integer_units(self):
  good=frontend_choice(CUSTOM,'nbfm',FEATURE,OPTIONS)
  self.assertEqual(good,{'id':'custom','phy_rate_hz':4000000,**CUSTOM})
  for bad in ({**CUSTOM,'rate_hz':True},{**CUSTOM,'rate_hz':500000.0},{**CUSTOM,'bandwidth_hz':'250000'},{**CUSTOM,'digital_cutoff_hz':500000},{**CUSTOM,'digital_cutoff_hz':float('nan')},{**CUSTOM,'extra':1},{'rate_hz':500000}):
   with self.assertRaises(ValueError):frontend_choice(bad,'nbfm',FEATURE,OPTIONS)
  with self.assertRaises(ValueError):frontend_choice(CUSTOM,'wbfm',FEATURE,OPTIONS)
  with self.assertRaises(ValueError):frontend_choice(CUSTOM,'nbfm',FEATURE,None)
  # The same cutoff is valid on one device but not implicitly on another.
  caribou=copy.deepcopy(OPTIONS);caribou['options'][1]['digital_cutoffs_hz']=[93750,125000,187500,250000]
  with self.assertRaises(ValueError):frontend_choice({**CUSTOM,'digital_cutoff_hz':93750},'nbfm',FEATURE,OPTIONS)
  self.assertEqual(frontend_choice({**CUSTOM,'digital_cutoff_hz':93750},'nbfm',FEATURE,caribou)['digital_cutoff_hz'],93750)
 def fake(self,*,mismatch=False,legacy=False):
  calls=[]
  class FakeSession:
   def __init__(self,*args):self.latest={'state':'idle','receiver_control_version':1,'radio_type':'pluto','capabilities':copy.deepcopy(BASE if legacy else CAPS)}
   def command(self,text,**kwargs):
    calls.append(text)
    if text.startswith('configure '):
     fields=text.split()
     if len(fields)==7:
      actual={'id':'custom','phy_rate_hz':4000000,**dict(zip(('rate_hz','bandwidth_hz','digital_cutoff_hz'),map(int,fields[4:])))}
     else:actual={k:v for k,v in FEATURE['profiles'][0].items() if k not in ('label','modes')}
     if mismatch:actual['digital_cutoff_hz']+=1
     self.latest['frontend']={'requested':actual['id'],'configured':actual,'applied':actual}
    if text=='start':self.latest['state']='running'
    return copy.deepcopy(self.latest)
   def close(self):calls.append('close');return True
  return FakeSession,calls
 def test_custom_is_atomic_and_round_trips_defaults(self):
  fake,calls=self.fake()
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    r.execute('start',{**r.defaults,'frontend':CUSTOM})
    self.assertIn('configure 430100000 nbfm custom 500000 250000 125000',calls)
    self.assertEqual(r.defaults['frontend'],CUSTOM)
    calls.clear()
    with self.assertRaises(ValueError):r.execute('tune',{'frequency_mhz':'92.6','mode':'wbfm','frontend':CUSTOM})
    self.assertTrue(all(c=='status' for c in calls),calls);self.assertTrue(r.snapshot()['connected'])
    r.execute('stop',{});r.execute('start',r.defaults)
    self.assertTrue(r.snapshot()['connected'])
   finally:r.close()
 def test_mismatch_stops_and_preset_only_backend_rejects_custom(self):
  for kwargs in ({'mismatch':True},{'legacy':True}):
   fake,calls=self.fake(**kwargs)
   with patch('receiver.Session',fake):
    r=Receiver(host='radio@host',discard=True)
    try:
     with self.assertRaises(RuntimeError):r.execute('start',{**r.defaults,'frontend':CUSTOM})
     self.assertFalse(r.snapshot()['connected'])
     self.assertIn('close',calls)
     if kwargs.get('legacy'):self.assertFalse(any(c.startswith('configure ') for c in calls))
    finally:r.close()
 def test_http_custom_controls(self):
  import json,threading,urllib.request,urllib.error
  from ui import make_server
  fake,calls=self.fake()
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True);server,url=make_server(r)
   thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
   def request(data):return urllib.request.urlopen(urllib.request.Request(url.split('/#')[0]+'/api/action',data=json.dumps(data).encode(),headers={'X-Receiver-Token':url.split('#')[1],'Content-Type':'application/json'}))
   try:
    with request({'action':'start',**r.defaults,'frontend':CUSTOM}) as response:state=json.load(response)
    self.assertEqual(state['backend']['frontend']['applied']['digital_cutoff_hz'],125000)
    calls.clear()
    try:
     request({'action':'tune','frequency_mhz':'430.1','mode':'nbfm','frontend':{**CUSTOM,'digital_cutoff_hz':True}})
     self.fail('Accepted bool cutoff')
    except urllib.error.HTTPError as error:self.assertEqual(error.code,400);error.close()
    self.assertTrue(all(c=='status' for c in calls),calls);self.assertTrue(r.snapshot()['connected'])
   finally:server.shutdown();thread.join();server.server_close();r.close()

if __name__=='__main__':unittest.main()
