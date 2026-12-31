"""Optional hardware-rate extension and strict applied-rate verification."""
import copy
import unittest
from unittest.mock import patch
from receiver import Receiver,hardware_rate_feature,frontend_choice,frontend_command
from test_advanced_frontend import CAPS as BASE,OPTIONS,CUSTOM
from test_frontend import FEATURE
HW={'version':1,'default_hz':4000000,'rates_hz':[3000000,4000000]}
CAPS={**BASE,'hardware_iq_rates':HW}
RATE={**CUSTOM,'phy_rate_hz':3000000}
class HardwareRateTests(unittest.TestCase):
 def test_optional_validated_metadata(self):
  self.assertEqual(hardware_rate_feature(CAPS),HW)
  for change in ({'version':2},{'version':True},{'rates_hz':[4000000,3000000]},{'rates_hz':[3000000,3000000]},{'rates_hz':[True]},{'default_hz':3000001}):
   self.assertIsNone(hardware_rate_feature({**CAPS,'hardware_iq_rates':{**HW,**change}}))
  self.assertIsNone(hardware_rate_feature(BASE))
 def test_extended_and_legacy_serialization(self):
  selected=frontend_choice(RATE,'nbfm',FEATURE,OPTIONS,HW)
  self.assertEqual(frontend_command(selected),' custom 500000 250000 125000 3000000')
  default=frontend_choice({**CUSTOM,'phy_rate_hz':4000000},'nbfm',FEATURE,OPTIONS,None)
  self.assertEqual(frontend_command(default),' custom 500000 250000 125000')
  for bad in ({**RATE,'phy_rate_hz':True},{**RATE,'phy_rate_hz':3000000.0},{**RATE,'phy_rate_hz':2000000}):
   with self.assertRaises(ValueError):frontend_choice(bad,'nbfm',FEATURE,OPTIONS,HW)
  with self.assertRaises(ValueError):frontend_choice(RATE,'nbfm',FEATURE,OPTIONS,None)
 def fake(self,mismatch=False):
  calls=[]
  class FakeSession:
   def __init__(self,*args):self.latest={'state':'idle','receiver_control_version':1,'radio_type':'pluto','capabilities':copy.deepcopy(CAPS)}
   def command(self,text,**kwargs):
    calls.append(text)
    if text.startswith('configure '):
     fields=text.split();actual={'id':'custom',**dict(zip(('rate_hz','bandwidth_hz','digital_cutoff_hz'),map(int,fields[4:7]))),'phy_rate_hz':int(fields[7]) if len(fields)==8 else 4000000}
     if mismatch:actual['phy_rate_hz']=4000000
     self.latest['frontend']={'requested':'custom','applied':actual,'configured':actual}
    if text=='start':self.latest['state']='running'
    return copy.deepcopy(self.latest)
   def close(self):calls.append('close');return True
  return FakeSession,calls
 def test_roundtrip_and_prevalidation(self):
  fake,calls=self.fake()
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    r.execute('start',{**r.defaults,'frontend':RATE});self.assertEqual(r.defaults['frontend'],RATE)
    self.assertIn('configure 430100000 nbfm custom 500000 250000 125000 3000000',calls)
    calls.clear()
    with self.assertRaises(ValueError):r.execute('tune',{'frequency_mhz':'430.1','mode':'nbfm','frontend':{**RATE,'phy_rate_hz':2000000}})
    self.assertTrue(all(c=='status' for c in calls));self.assertTrue(r.snapshot()['connected'])
   finally:r.close()
 def test_wrong_hardware_readback_faults(self):
  fake,calls=self.fake(mismatch=True)
  with patch('receiver.Session',fake):
   r=Receiver(host='radio@host',discard=True)
   try:
    with self.assertRaisesRegex(RuntimeError,'readback mismatch'):r.execute('start',{**r.defaults,'frontend':RATE})
    self.assertFalse(r.snapshot()['connected']);self.assertIn('close',calls)
   finally:r.close()

if __name__=='__main__':unittest.main()
