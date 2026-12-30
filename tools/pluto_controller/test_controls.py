"""Portable validation and ordered-reply timeout regression checks."""
import io
import queue
import threading
from types import SimpleNamespace
import unittest

from controller import Session
from receiver import tuning


class ControlsTests(unittest.TestCase):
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
