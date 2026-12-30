"""Single receiver owner shared by the local UI and integration checks."""
import math
import shlex
import threading

from controller import DiscardPlayback, Playback, Session
from jitter import JitterBuffer
from profiles import RADIOS, connection


class BusyError(RuntimeError):
    pass

def capabilities(reply):
    value = reply.get('capabilities')
    if value is None:return None  # Explicit compatibility with older RX backends.
    if not isinstance(value, dict) or value.get('version') != 1:
        raise RuntimeError('Unsupported backend capabilities version; update the controller/backend pair')
    ranges = value.get('frequency_ranges_hz')
    modes = value.get('modes')
    if not isinstance(modes, list) or not modes or any(not isinstance(m, str) or not m or len(m)>16 for m in modes):
        raise RuntimeError('Backend reported invalid receive modes')
    if not isinstance(ranges, list) or not ranges or any(
        not isinstance(pair, list) or len(pair) != 2 or
        any(type(n) is not int for n in pair) or not 0 < pair[0] <= pair[1] <= 10_000_000_000
        for pair in ranges):
        raise RuntimeError('Backend reported invalid frequency ranges')
    if value.get('available') is not True:
        raise RuntimeError('No supported radio is available on this host: '+str(value.get('model', 'unknown')))
    if value.get('audio_rate_hz') != 48000 or value.get('audio_channels') != 1:
        raise RuntimeError('Backend audio format is incompatible with this controller')
    return value


def supported(settings, caps):
    if caps is None:return
    hz, mode = settings
    if mode not in caps['modes']:raise ValueError('This backend does not support the selected receive mode')
    if not any(low <= hz <= high for low, high in caps['frequency_ranges_hz']):
        raise ValueError('Frequency is outside the ranges supported by this backend')

def tuning(data):
    """Validate station settings before opening SSH or touching the radio."""
    mhz = float(data['frequency_mhz'])
    if not math.isfinite(mhz):
        raise ValueError('Enter a finite frequency in MHz')
    hz = round(mhz * 1_000_000)
    if not 70_000_000 <= hz <= 5_999_750_000:
        raise ValueError('Frequency must be between 70 and 5999.75 MHz')
    mode = data['mode']
    if mode not in ('nbfm', 'wbfm'):
        raise ValueError('Choose NBFM or WBFM')
    return hz, mode


def output_devices():
    try:
        import sounddevice as sd
        return [{'id': i, 'name': d['name']} for i, d in enumerate(sd.query_devices())
                if d['max_output_channels'] > 0], None
    except Exception as exc:
        return [], str(exc)


class Receiver:
    def __init__(self, *, host='', backend=None, radio='pluto',
                 local_backend=None, input_file=None, discard=False, ssh_options=(), ssh_config=None,
                 device='', volume=.4, frequency_mhz='430.100', mode='nbfm', audio_profile='auto', identity_file=''):
        if radio not in RADIOS:raise ValueError('Choose PlutoSky or CaribouLite')
        self.defaults = {'host': host, 'backend': backend or RADIOS[radio], 'radio': radio,
                         'identity_file': identity_file,
                         'frequency_mhz': frequency_mhz, 'mode': mode,
                         'device': device, 'volume': volume}
        self.local_backend = local_backend
        self.input_file = input_file
        self.discard = discard
        self.audio_profile = audio_profile
        self.ssh_options = tuple(ssh_options)
        self.ssh_config = ssh_config
        self.session = self.sink = None
        self.jitter = JitterBuffer()
        self._operation = threading.Lock()
        self._snapshot_lock = threading.Lock()
        devices, audio_error = ([], None) if discard else output_devices()
        self._snapshot = {'connected': False, 'busy': False, 'state': 'idle',
                          'error': None, 'backend': {}, 'playback': {},
                          'defaults': self.defaults, 'devices': devices,
                          'audio_error': audio_error, 'test_sink': discard,
                          'file_input': bool(input_file)}
        self._caps = None
        self._shutdown = threading.Event()
        self._monitor = threading.Thread(target=self._poll, daemon=True)
        self._monitor.start()

    def snapshot(self):
        with self._snapshot_lock:
            return dict(self._snapshot)

    def _publish(self, **changes):
        with self._snapshot_lock:
            self._snapshot = {**self._snapshot, **changes}

    def _command(self, text, timeout=None):
        if timeout is None:
            timeout = 30 if text.startswith(('start', 'configure')) else 5
        reply = self.session.command(text, timeout=timeout)
        if reply.get('error') or 'state' not in reply:
            raise RuntimeError(reply.get('error') or 'Invalid receiver reply')
        return reply

    def _disconnect(self):
        # Always attempt radio cleanup even when closing the audio device fails.
        sink, session = self.sink, self.session
        self.sink = self.session = None
        try:
            if sink:
                sink.close()
        finally:
            try:
                if session and not session.close():
                    raise RuntimeError('Receiver stopped, but radio cleanup was not confirmed')
            finally:
                self.jitter.reset()
                self._publish(connected=False, state='idle', playback=self.jitter.status(),
                              backend=session.latest if session else self.snapshot()['backend'])

    def _connect(self, data):
        self._publish(checked_target=None)
        radio = data.get('radio', self.defaults['radio'])
        if radio not in RADIOS:raise ValueError('Choose PlutoSky or CaribouLite')
        self.jitter = JitterBuffer()
        if self.local_backend:
            command = [str(self.local_backend), '--stdio']
            if self.input_file:
                command += ['--input', str(self.input_file)]
        else:
            fields = connection({**data, 'radio': radio})
            host, backend = fields['host'], fields['backend']
            command = ['ssh', '-T', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                       '-o', 'ServerAliveInterval=5', '-o', 'ServerAliveCountMax=2']
            if self.ssh_config:command += ['-F', str(self.ssh_config)]
            if fields['identity_file']:
                command += ['-i', fields['identity_file'], '-o', 'IdentitiesOnly=yes']
            for option in self.ssh_options:
                command += ['-o', option]
            command += [host, '--', shlex.join([backend, '--stdio'])]
        self.session = Session(command, self.jitter)
        # The first reply also waits for hostname resolution and SSH login.
        # Steady-state commands retain their shorter response deadline.
        reply = self._command('status', timeout=30)
        if reply.get('receiver_control_version') != 1:
            raise RuntimeError('This backend cannot tune. Install the shared-UI receiver backend first.')
        # Older deployed Pluto backends predate the optional radio_type field.
        if reply.get('radio_type', 'pluto') != radio:
            raise RuntimeError('The selected radio does not match the remote backend. Check the SSH destination and backend path.')
        self._caps = capabilities(reply)
        self._publish(backend=reply, checked_target={key: data.get(key, self.defaults.get(key, '')) for key in
                      ('radio', 'host', 'backend', 'identity_file')})

    def execute(self, action, data):
        if not self._operation.acquire(blocking=False):
            raise BusyError('Receiver is busy; wait for the current operation')
        try:
            if self._shutdown.is_set():
                raise RuntimeError('Controller is shutting down')
            # Validate edits before stopping a working receiver.
            settings = tuning(data) if action in ('start', 'tune') else None
            if action == 'tune':supported(settings, self._caps)
            if action == 'tune' and self.session and any(
                key in data and data[key] != self.defaults.get(key, '')
                for key in ('radio', 'host', 'backend', 'identity_file')):
                raise ValueError('Stop reception before changing the connection target')
            volume = float(data.get('volume', self.defaults['volume']))
            if not math.isfinite(volume) or not 0 <= volume <= 1:
                raise ValueError('Volume must be between 0 and 1')
            if action not in ('start', 'stop', 'tune', 'volume', 'inspect'):
                raise ValueError('Unknown receiver action')
            if action in ('start', 'inspect') and self.session:
                raise ValueError('Stop reception before connecting to another target')
            self._publish(busy=True, error=None)
            try:
                if action == 'stop':
                    self._disconnect()
                elif action == 'inspect':
                    self._connect(data)
                    self._disconnect()
                    self._publish(state='checked')
                elif action == 'volume':
                    if self.sink:
                        self.sink.volume = volume
                    self.defaults = {**self.defaults, 'volume': volume}
                elif action == 'tune' and not self.session:
                    raise ValueError('Start reception before applying a new station')
                else:
                    if action == 'start' and self.session:
                        raise ValueError('Reception is already connected')
                    if not self.session:
                        self._connect(data)
                    supported(settings, self._caps)
                    if not self.sink:
                        device = data.get('device', '')
                        device = int(device) if str(device).isdecimal() else device or None
                        # Negotiate desktop output while the radio is idle.
                        # A Bluetooth/CoreAudio failure must not start RX.
                        self.sink = (DiscardPlayback(self.jitter) if self.discard else
                                     Playback(self.jitter, device, volume, self.audio_profile))
                    hz, mode = settings
                    reply = self._command(f'configure {hz} {mode}')
                    if action == 'start':
                        reply = self._command('start')
                    if reply['state'] != 'running':
                        raise RuntimeError('Receiver did not start')
                    self.defaults = {**self.defaults, **{k: data[k] for k in
                                     ('host', 'backend', 'device', 'radio', 'identity_file') if k in data},
                                     'frequency_mhz': str(hz / 1e6), 'mode': mode, 'volume': volume}
                    self._publish(connected=True, state='receiving', backend=reply,
                                  playback=self.jitter.status(),
                                  output_stream=getattr(self.sink,'output_info',None))
                self._publish(defaults=self.defaults)
            except Exception as exc:
                message = str(exc)
                try:
                    self._disconnect()
                except Exception as cleanup:
                    message += '; ' + str(cleanup)
                self._publish(state='error', error=message)
                raise RuntimeError(message) from exc
            finally:
                self._publish(busy=False)
            return self.snapshot()
        finally:
            self._operation.release()

    def _poll(self):
        while not self._shutdown.wait(1):
            if not self._operation.acquire(blocking=False):
                continue
            try:
                if not self.session:
                    continue
                reply = self._command('status')
                self._publish(backend=reply, playback=self.jitter.status(),
                              device_underflows=self.sink.device_underflows if self.sink else 0)
                if reply['state'] != 'running':
                    self._disconnect()
                    self._publish(state=reply['state'])
            except Exception as exc:
                message = str(exc)
                try:
                    self._disconnect()
                except Exception as cleanup:
                    message += '; ' + str(cleanup)
                self._publish(state='error', error=message)
            finally:
                self._operation.release()

    def close(self):
        self._shutdown.set()
        with self._operation:
            self._disconnect()
        self._monitor.join(timeout=6)
