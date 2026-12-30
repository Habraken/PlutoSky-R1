"""Gain capabilities, hardware-specific limits and verified non-retuning control."""
import copy
import unittest
from unittest.mock import patch
from receiver import Receiver, CommandRejected, gain_feature, gain_settings, gain_supported

FEATURE={'version':1,'modes':['auto','manual'],'default_mode':'auto','units':'milli_db',
         'live':True,'limits_scope':'running_station'}
CAPS={'version':1,'available':True,'modes':['nbfm','wbfm'],
      'frequency_ranges_hz':[[70000000,5999750000]],'audio_rate_hz':48000,'audio_channels':1,
      'controls':['rx','frequency','mode','rx_gain'],'rx_gain':FEATURE}
STATE={'available':True,'applied':{'mode':'auto','gain_mdb':21000},
       'limits':{'min_mdb':0,'max_mdb':69000,'step_mdb':3000},'limits_frequency_hz':430150000}


class GainTests(unittest.TestCase):
    def test_feature_optional_and_versioned(self):
        self.assertIsNone(gain_feature(None))
        for change in ({'version':2},{'units':'dbm'},{'live':False},{'default_mode':'manual'}):
            self.assertIsNone(gain_feature({**CAPS,'rx_gain':{**FEATURE,**change}}))
        self.assertEqual(gain_feature(CAPS),FEATURE)

    def test_integer_settings_and_device_specific_step(self):
        self.assertEqual(gain_settings({'mode':'auto'}),{'mode':'auto','gain_mdb':None})
        for bad in ({'mode':'auto','gain_mdb':0},{'mode':'manual','gain_mdb':True},
                    {'mode':'manual','gain_mdb':float('nan')},{'mode':'manual','gain_mdb':12.0}):
            with self.assertRaises(ValueError):gain_settings(bad)
        gain_supported({'mode':'manual','gain_mdb':12000},STATE)
        for level in (-3000,13000,72000):
            with self.assertRaises(ValueError):gain_supported({'mode':'manual','gain_mdb':level},STATE)
        pluto={**STATE,'limits':{'min_mdb':-3000,'max_mdb':71000,'step_mdb':1000}}
        gain_supported({'mode':'manual','gain_mdb':-3000},pluto)
        with self.assertRaises(ValueError):gain_supported({'mode':'manual','gain_mdb':-2500},pluto)
        gain_supported({'mode':'auto','gain_mdb':None},{**STATE,'limits':None})

    def fake(self, *, reject=False,mismatch=False,legacy=False):
        calls=[]
        class FakeSession:
            def __init__(self,*args):
                self.latest={'state':'idle','receiver_control_version':1,'radio_type':'pluto',
                             'gain':copy.deepcopy(STATE)}
                if not legacy:self.latest['capabilities']=copy.deepcopy(CAPS)
            def command(self,text,**kwargs):
                calls.append(text)
                if text=='start':self.latest['state']='running'
                if text.startswith('gain '):
                    if reject:return {'error':'Hardware gain rejected; previous setting restored'}
                    mode=text.split()[1]
                    level=int(text.split()[2]) if mode=='manual' else 24000
                    self.latest['gain']['applied']={'mode':mode,'gain_mdb':level+(3000 if mismatch else 0)}
                return copy.deepcopy(self.latest)
            def close(self):calls.append('close');return True
        return FakeSession,calls

    def test_live_gain_readback_without_reconfigure_or_restart(self):
        fake,calls=self.fake()
        with patch('receiver.Session',fake):
            r=Receiver(host='radio@host',discard=True)
            try:
                r.execute('start',r.defaults);calls.clear()
                state=r.execute('gain',{'gain':{'mode':'manual','gain_mdb':12000}})
                self.assertEqual(calls,['status','gain manual 12000'])
                self.assertEqual(state['backend']['gain']['applied'],{'mode':'manual','gain_mdb':12000})
                with self.assertRaises(ValueError):r.execute('gain',{'gain':{'mode':'manual','gain_mdb':13000}})
                self.assertTrue(r.snapshot()['connected'])
                self.assertEqual(calls,['status','gain manual 12000'])
                state=r.execute('gain',{'gain':{'mode':'auto'}})
                self.assertEqual(state['backend']['gain']['applied']['mode'],'auto')
            finally:r.close()

    def test_rejection_preserves_rx_but_bad_applied_readback_stops(self):
        for reject,mismatch in ((True,False),(False,True)):
            fake,calls=self.fake(reject=reject,mismatch=mismatch)
            with patch('receiver.Session',fake):
                r=Receiver(host='radio@host',discard=True)
                try:
                    r.execute('start',r.defaults);calls.clear()
                    with self.assertRaises(CommandRejected if reject else RuntimeError):
                        r.execute('gain',{'gain':{'mode':'manual','gain_mdb':12000}})
                    self.assertEqual(r.snapshot()['connected'],reject)
                    self.assertEqual('close' in calls,not reject)
                finally:r.close()

    def test_http_gain_contract(self):
        import json
        import threading
        import urllib.request
        from ui import make_server
        fake,calls=self.fake()
        with patch('receiver.Session',fake):
            r=Receiver(host='radio@host',discard=True)
            server,url=make_server(r)
            token=url.split("#",1)[1]
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                r.execute('start',r.defaults)
                request=urllib.request.Request(f'http://127.0.0.1:{server.server_port}/api/action',
                    data=json.dumps({'action':'gain','gain':{'mode':'manual','gain_mdb':12000}}).encode(),
                    headers={'X-Receiver-Token':token,'Content-Type':'application/json'})
                with urllib.request.urlopen(request) as response:state=json.load(response)
                self.assertEqual(state['backend']['gain']['applied'],{'mode':'manual','gain_mdb':12000})
            finally:
                server.shutdown();thread.join();server.server_close();r.close()

    def test_legacy_backend_has_no_gain_writes(self):
        fake,calls=self.fake(legacy=True)
        with patch('receiver.Session',fake):
            r=Receiver(host='radio@host',discard=True)
            try:
                r.execute('start',r.defaults);calls.clear()
                with self.assertRaises(ValueError):r.execute('gain',{'gain':{'mode':'auto'}})
                self.assertEqual(calls,[])
                self.assertTrue(r.snapshot()['connected'])
            finally:r.close()


if __name__=='__main__':unittest.main()
