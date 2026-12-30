"""Capability negotiation, command verification and non-disruptive rejections."""
import copy
import unittest
from unittest.mock import patch

from receiver import Receiver, CommandRejected, squelch_feature, squelch_settings


FEATURE={'version':1,'modes':['nbfm'],'default_enabled':False,'default_open_milli':200,
         'default_close_milli':300,'min_milli':1,'max_milli':8000,'step_milli':1}
CAPS={'version':1,'available':True,'modes':['nbfm','wbfm'],
      'frequency_ranges_hz':[[70000000,5999750000]],'audio_rate_hz':48000,'audio_channels':1,
      'controls':['rx','frequency','mode','noise_squelch'],'noise_squelch':FEATURE}
OFF={'enabled':False,'open_milli':200,'close_milli':300}
ON={**OFF,'enabled':True}


class SquelchTests(unittest.TestCase):
    def test_feature_optional_and_versioned(self):
        self.assertIsNone(squelch_feature(None))
        self.assertIsNone(squelch_feature({'controls':['rx','frequency','mode']}))
        for change in ({'version':2},{'max_milli':100000},{'default_open_milli':400}):
            self.assertIsNone(squelch_feature({**CAPS,'noise_squelch':{**FEATURE,**change}}))
        self.assertEqual(squelch_feature(CAPS),FEATURE)

    def test_strict_settings_validation(self):
        self.assertEqual(squelch_settings(ON),ON)
        for change in ({'enabled':1},{'open_milli':0},{'close_milli':8001},
                       {'open_milli':300},{'open_milli':float('nan')},
                       {'open_milli':200.0},{'enabled':'on'}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                squelch_settings({**ON,**change})

    def fake_session(self, *, reject=False, legacy=False, mismatch=False):
        calls=[]
        class FakeSession:
            def __init__(self,*args):
                self.latest={'state':'idle','receiver_control_version':1,'radio_type':'pluto',
                             'mode':'nbfm','squelch':{'requested':dict(OFF),'applied':None,'pending':False}}
                if not legacy:self.latest['capabilities']=copy.deepcopy(CAPS)
            def command(self,text,**kwargs):
                calls.append(text)
                if text.startswith('configure '):self.latest['mode']=text.split()[-1]
                if text=='start':self.latest['state']='running'
                if text.startswith('squelch '):
                    if reject:return {'error':'unsupported command'}
                    _,enabled,opening,closing=text.split()
                    value={'enabled':enabled=='1','open_milli':int(opening),'close_milli':int(closing)}
                    actual={**value,'enabled':not value['enabled']} if mismatch else value
                    self.latest['squelch']={'requested':value,'applied':actual if self.latest['state']=='running' else None,'pending':False}
                return copy.deepcopy(self.latest)
            def close(self):calls.append('close');return True
        return FakeSession,calls

    def test_live_update_verified_without_reconfigure_or_restart(self):
        fake,calls=self.fake_session()
        with patch('receiver.Session',fake):
            r=Receiver(host='radio@host',discard=True)
            try:
                r.execute('start',r.defaults);calls.clear()
                state=r.execute('squelch',{'squelch':ON})
                self.assertEqual(calls,['squelch 1 200 300'])
                self.assertEqual(state['backend']['squelch']['applied'],ON)
                self.assertTrue(state['connected'])
                with self.assertRaises(ValueError):
                    r.execute('squelch',{'squelch':{**ON,'close_milli':100}})
                self.assertTrue(r.snapshot()['connected'])
                self.assertEqual(calls,['squelch 1 200 300'])
            finally:r.close()

    def test_backend_rejection_keeps_current_receiver_connected(self):
        fake,calls=self.fake_session(reject=True)
        with patch('receiver.Session',fake):
            r=Receiver(host='radio@host',discard=True)
            try:
                r.execute('start',{k:v for k,v in r.defaults.items() if k!='squelch'});calls.clear()
                with self.assertRaises(CommandRejected):r.execute('squelch',{'squelch':ON})
                self.assertTrue(r.snapshot()['connected'])
                self.assertNotIn('close',calls)
            finally:r.close()

    def test_requested_echo_alone_does_not_pass_applied_verification(self):
        fake,calls=self.fake_session(mismatch=True)
        with patch('receiver.Session',fake):
            r=Receiver(host='radio@host',discard=True)
            try:
                r.execute('start',r.defaults)
                with self.assertRaisesRegex(RuntimeError,'readback mismatch'):
                    r.execute('squelch',{'squelch':ON})
                self.assertFalse(r.snapshot()['connected'])
                self.assertIn('close',calls)
            finally:r.close()

    def test_legacy_backend_works_without_squelch_rpc(self):
        fake,calls=self.fake_session(legacy=True)
        with patch('receiver.Session',fake):
            r=Receiver(host='radio@host',discard=True)
            try:
                r.execute('start',r.defaults)
                self.assertFalse(any(c.startswith('squelch ') for c in calls))
                with self.assertRaises(ValueError):r.execute('squelch',{'squelch':ON})
                self.assertTrue(r.snapshot()['connected'])
            finally:r.close()

    def test_wbfm_enable_rejected_before_connection(self):
        with patch('receiver.Session') as connect:
            r=Receiver(host='radio@host',discard=True)
            try:
                with self.assertRaises(ValueError):
                    r.execute('start',{**r.defaults,'mode':'wbfm','squelch':ON})
                connect.assert_not_called()
            finally:r.close()


if __name__=='__main__':unittest.main()
