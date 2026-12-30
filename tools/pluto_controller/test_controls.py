"""Portable validation and ordered-reply timeout regression checks."""
import io
import queue
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from controller import Session
from receiver import tuning, Receiver


class ControlsTests(unittest.TestCase):
    def test_wrong_radio_backend_is_rejected_before_capture(self):
        commands=[]
        class FakeSession:
            latest={'state':'idle'}
            def __init__(self,*args):pass
            def command(self,text,**kwargs):
                commands.append(text)
                return {'state':'idle','receiver_control_version':1,'radio_type':'pluto'}
            def close(self):return True
        with patch('receiver.Session',FakeSession):
            receiver=Receiver(host='pi@radio',radio='cariboulite',discard=True)
            try:
                with self.assertRaisesRegex(RuntimeError,'does not match'):
                    receiver.execute('start',receiver.defaults)
                self.assertEqual(commands,['status'])
                self.assertFalse(receiver.snapshot()['connected'])
            finally:receiver.close()

    def test_cariboulite_uses_shared_start_tune_stop_protocol(self):
        commands=[]
        class FakeSession:
            latest={}
            def __init__(self,command,*args):
                self.command_line=command
                self.latest={'state':'idle','receiver_control_version':1,'radio_type':'cariboulite'}
            def command(self,text,**kwargs):
                commands.append(text)
                if text=='start':self.latest={**self.latest,'state':'running'}
                return self.latest
            def close(self):return True
        with patch('receiver.Session',FakeSession):
            receiver=Receiver(host='pi@radio',radio='cariboulite',discard=True)
            try:
                data=receiver.defaults
                self.assertEqual(data['backend'],'/home/pi/.local/bin/cariboulite-rx-backend')
                receiver.execute('start',data)
                receiver.execute('tune',{**data,'frequency_mhz':'430.125'})
                receiver.execute('stop',data)
                self.assertEqual(commands,['status','configure 430100000 nbfm','start','configure 430125000 nbfm'])
                self.assertFalse(receiver.snapshot()['connected'])
            finally:receiver.close()

    def test_frequency_and_mode_validation(self):
        self.assertEqual(tuning({'frequency_mhz': '98.100', 'mode': 'wbfm'}), (98100000, 'wbfm'))
        for value in ('nan', 'inf', '-inf', '69.9', '6000', ''):
            with self.subTest(value=value), self.assertRaises(ValueError):
                tuning({'frequency_mhz': value, 'mode': 'nbfm'})
        with self.assertRaises(ValueError):
            tuning({'frequency_mhz': '98.1', 'mode': 'invalid'})

    def test_timeout_prevents_late_reply_reuse(self):
        session = Session.__new__(Session)
        session.command_lock = threading.Lock()
        session.done = threading.Event()
        session.responses = queue.Queue()
        session.error = None
        session.process = SimpleNamespace(stdin=io.BytesIO())
        with self.assertRaises(TimeoutError):
            session.command('status', timeout=.01)
        session.responses.put({'state': 'running'})
        with self.assertRaisesRegex(RuntimeError, 'reconnect required'):
            session.command('stop')
        self.assertEqual(session.process.stdin.getvalue(), b'status\n')


if __name__ == '__main__':
    unittest.main()
