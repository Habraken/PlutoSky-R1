"""Persist connection targets without binding a board to a Raspberry Pi."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from profiles import ProfileStore
from receiver import Receiver, capabilities, supported


class ProfileTests(unittest.TestCase):
    def test_roundtrip_edit_address_and_distinct_cariboulite_hosts(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'profiles.json'
            store = ProfileStore(path)
            first = store.save({'name':'Pi Zero A','radio':'cariboulite','host':'radio@192.0.2.1',
                                'backend':'/opt/radio/rx','board_id':'not-a-binding','password':'not-stored'})
            second = store.save({'name':'Pi 4 F','radio':'cariboulite','host':'pi@192.0.2.2'})
            loaded = ProfileStore(path).list()
            self.assertEqual(len(loaded),2)
            self.assertNotEqual(first['id'],second['id'])
            self.assertNotIn('password',path.read_text())
            self.assertNotIn('board_id',path.read_text())
            changed = store.save({**first,'host':'radio@192.0.2.3'})
            self.assertEqual(changed['id'],first['id'])
            self.assertEqual(len(store.list()),2)
            store.delete(second['id'])
            self.assertEqual(store.list(),[changed])

    def test_failed_replace_preserves_previous_profiles(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'profiles.json';store = ProfileStore(path)
            first = store.save({'name':'One','radio':'pluto','host':'radio@192.0.2.1'})
            with patch('profiles.os.replace',side_effect=OSError('disk error')):
                with self.assertRaises(OSError):store.save({**first,'host':'radio@192.0.2.2'})
            self.assertEqual(ProfileStore(path).list(),[first])
            self.assertEqual(list(Path(tmp).iterdir()),[path])

    def test_invalid_profiles_do_not_replace_saved_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'profiles.json';store = ProfileStore(path)
            store.save({'name':'Valid','host':'radio@192.0.2.1'})
            before = path.read_bytes()
            for bad in ({'host':'-Fbad'},{'host':'two hosts'},{'backend':'relative'},
                        {'radio':'unknown'},{'identity_file':'key\npath'}):
                with self.subTest(bad=bad),self.assertRaises(ValueError):
                    store.save({'name':'Bad','host':'radio@192.0.2.2',**bad})
            self.assertEqual(path.read_bytes(),before)


class CapabilityTests(unittest.TestCase):
    def caps(self, **changes):
        return {'version':1,'available':True,'model':'CaribouLite 6G','device_id':'board-one',
                'host':'any-pi','channel':'HiF','modes':['nbfm'],
                'audio_rate_hz':48000,'audio_channels':1,
                'frequency_ranges_hz':[[400000000,450000000]],**changes}

    def test_version_ranges_and_supported_modes(self):
        self.assertIsNone(capabilities({}))
        for bad in ({'version':2},{'available':False},{'frequency_ranges_hz':[[450,400]]},{'audio_channels':2}):
            with self.subTest(bad=bad),self.assertRaises(RuntimeError):
                capabilities({'capabilities':self.caps(**bad)})
        supported((430125000,'nbfm'),self.caps())
        for setting in ((92600000,'nbfm'),(430125000,'wbfm')):
            with self.assertRaises(ValueError):supported(setting,self.caps())

    def test_inspect_rediscover_board_on_same_host_without_capture(self):
        identities = iter(('original-board','reconstruction-board'))
        commands = []
        case = self
        class FakeSession:
            def __init__(self,*args):
                self.latest={'state':'idle','receiver_control_version':1,'radio_type':'cariboulite',
                             'capabilities':case.caps(device_id=next(identities))}
            def command(self,text,**kwargs):commands.append(text);return self.latest
            def close(self):return True
        with patch('receiver.Session',FakeSession),patch('receiver.Playback') as output:
            receiver = Receiver(host='radio@192.0.2.1',radio='cariboulite',discard=True)
            try:
                a = receiver.execute('inspect',receiver.defaults)
                b = receiver.execute('inspect',receiver.defaults)
                self.assertEqual(a['backend']['capabilities']['device_id'],'original-board')
                self.assertEqual(b['backend']['capabilities']['device_id'],'reconstruction-board')
                self.assertEqual(commands,['status','status'])
                output.assert_not_called()
                self.assertFalse(b['connected'])
            finally:receiver.close()

    def test_unsupported_station_does_not_configure_capture(self):
        commands=[];case=self
        class FakeSession:
            def __init__(self,*args):
                self.latest={'state':'idle','receiver_control_version':1,'radio_type':'cariboulite',
                             'capabilities':case.caps()}
            def command(self,text,**kwargs):commands.append(text);return self.latest
            def close(self):return True
        with patch('receiver.Session',FakeSession):
            receiver=Receiver(host='radio@192.0.2.1',radio='cariboulite',discard=True)
            try:
                with self.assertRaisesRegex(RuntimeError,'outside'):
                    receiver.execute('start',{**receiver.defaults,'frequency_mhz':'92.6'})
                self.assertEqual(commands,['status'])
            finally:receiver.close()

    def test_unsupported_retune_preserves_working_session(self):
        commands=[];case=self
        class FakeSession:
            def __init__(self,*args):
                self.latest={'state':'idle','receiver_control_version':1,'radio_type':'cariboulite',
                             'capabilities':case.caps()}
            def command(self,text,**kwargs):
                commands.append(text)
                if text=='start':self.latest={**self.latest,'state':'running'}
                return self.latest
            def close(self):return True
        with patch('receiver.Session',FakeSession):
            receiver=Receiver(host='radio@192.0.2.1',radio='cariboulite',discard=True)
            try:
                receiver.execute('start',receiver.defaults)
                before=list(commands)
                with self.assertRaises(ValueError):
                    receiver.execute('tune',{**receiver.defaults,'frequency_mhz':'92.6'})
                with self.assertRaises(ValueError):
                    receiver.execute('tune',{**receiver.defaults,'host':'pi@another-host'})
                self.assertEqual(commands,before)
                self.assertTrue(receiver.snapshot()['connected'])
            finally:receiver.close()

    def test_identity_path_with_windows_username_spaces_is_one_argument(self):
        arguments=[]
        class FakeSession:
            latest={'state':'idle','receiver_control_version':1}
            def __init__(self,command,*args):arguments.extend(command)
            def command(self,*args,**kwargs):return self.latest
            def close(self):return True
        identity='C:/Users/Jan Habraken/.ssh/radio_key'
        with patch('receiver.Session',FakeSession):
            receiver=Receiver(host='radio@192.0.2.1',identity_file=identity,discard=True)
            try:receiver.execute('inspect',receiver.defaults)
            finally:receiver.close()
        self.assertEqual(arguments[arguments.index('-i')+1],identity)
        self.assertNotIn('IdentityFile='+identity,arguments)


if __name__ == '__main__':unittest.main()
