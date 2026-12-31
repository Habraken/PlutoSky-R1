"""Single receiver owner shared by the local UI and integration checks."""
import math
import re
import shlex
import threading
import time

from controller import DiscardPlayback, Playback, Session
from jitter import JitterBuffer
from profiles import RADIOS, connection


class BusyError(RuntimeError):
    pass

class CommandRejected(ValueError):
    """A framed request rejection; the existing stream is still usable."""


def rssi_feature(caps):
    value=caps.get('rssi') if caps else None
    if not isinstance(value,dict) or type(value.get('version')) is not int or value['version']!=1:return None
    if value.get('calibrated') is not False or type(value.get('decimal_places')) is not int:return None
    known={('dB','relative',2),('dBm','nominal_input',0)}
    if any(not isinstance(value.get(k),str) for k in ('unit','reference')):return None
    return value if (value['unit'],value['reference'],value['decimal_places']) in known else None


def frontend_feature(caps):
    value=caps.get('frontend_profiles') if caps else None
    if not isinstance(value,dict) or type(value.get('version')) is not int or value['version']!=1:return None
    if 'frontend_profiles' not in caps.get('controls',[]) or value.get('restart_required') is not True:return None
    profiles=value.get('profiles');ids=set()
    if not isinstance(profiles,list) or not 1<=len(profiles)<=8:return None
    for p in profiles:
        if not isinstance(p,dict):return None
        key=p.get('id');label=p.get('label');modes=p.get('modes')
        if not isinstance(key,str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,23}',key) or key in ids:return None
        if not isinstance(label,str) or not 1<=len(label)<=80:return None
        if not isinstance(modes,list) or not modes or any(m not in ('nbfm','wbfm') for m in modes):return None
        if any(type(p.get(k)) is not int or not 1<=p[k]<=64000000 for k in
               ('phy_rate_hz','rate_hz','bandwidth_hz','digital_cutoff_hz')):return None
        if p['rate_hz']>p['phy_rate_hz'] or p['digital_cutoff_hz']>p['rate_hz']/2:return None
        ids.add(key)
    if value.get('default') not in ids:return None
    return value


def frontend_controls(caps):
    value=caps.get('frontend_controls') if caps else None
    if not isinstance(value,dict) or type(value.get('version')) is not int or value['version']!=1:return None
    if 'frontend_controls' not in caps.get('controls',[]) or value.get('restart_required') is not True:return None
    options=value.get('options')
    if not isinstance(options,list) or not 1<=len(options)<=8:return None
    seen=set()
    for o in options:
        if not isinstance(o,dict):return None
        modes=o.get('modes')
        if not isinstance(modes,list) or not modes or any(m not in ('nbfm','wbfm') for m in modes):return None
        if any(type(o.get(k)) is not int or not 1<=o[k]<=64000000 for k in ('rate_hz','phy_rate_hz')):return None
        if o['rate_hz']>o['phy_rate_hz']:return None
        for mode in modes:
            if (mode,o['rate_hz']) in seen:return None
            seen.add((mode,o['rate_hz']))
        for key in ('bandwidths_hz','digital_cutoffs_hz'):
            items=o.get(key)
            if not isinstance(items,list) or not 1<=len(items)<=32 or any(type(n) is not int or not 1<=n<=64000000 for n in items):return None
            if items!=sorted(set(items)):return None
        if any(n>o['rate_hz']/2 for n in o['digital_cutoffs_hz']):return None
    return value


def hardware_rate_feature(caps):
    value=caps.get('hardware_iq_rates') if caps else None
    if not isinstance(value,dict) or type(value.get('version')) is not int or value['version']!=1:return None
    rates=value.get('rates_hz');default=value.get('default_hz')
    if not isinstance(rates,list) or not 1<=len(rates)<=8 or any(type(n) is not int or not 1<=n<=64000000 for n in rates):return None
    if rates!=sorted(set(rates)) or type(default) is not int or default not in rates:return None
    return value


def frontend_custom(value,mode,controls,hardware=None):
    if controls is None:raise ValueError('Advanced frontend controls are unavailable in this backend/controller pair')
    keys=('rate_hz','bandwidth_hz','digital_cutoff_hz')
    if not isinstance(value,dict) or set(value) not in (set(keys),set(keys)|{'phy_rate_hz'}) or any(type(value[k]) is not int for k in value):
        raise ValueError('Provide integer sample rate, analog bandwidth and digital cutoff in Hz')
    for o in controls['options']:
        if mode in o['modes'] and value['rate_hz']==o['rate_hz'] and value['bandwidth_hz'] in o['bandwidths_hz'] and value['digital_cutoff_hz'] in o['digital_cutoffs_hz']:
            phy=value.get('phy_rate_hz',o['phy_rate_hz'])
            if phy<value['rate_hz']:raise ValueError('Hardware I/Q rate cannot be below DSP input rate')
            if phy!=o['phy_rate_hz'] and (hardware is None or phy not in hardware['rates_hz']):
                raise ValueError('Hardware I/Q rate is unavailable for this radio')
            if hardware is not None and phy not in hardware['rates_hz']:raise ValueError('Unsupported hardware I/Q rate')
            selected={'id':'custom','phy_rate_hz':phy,**value}
            if 'phy_rate_hz' in value and hardware is not None:selected['hardware_rate_explicit']=True
            return selected
    raise ValueError('Frontend combination unavailable for this receive mode')


def frontend_command(selected):
    if selected is None:return ''
    if selected['id']!='custom':return ' '+selected['id']
    command=' custom '+str(selected['rate_hz'])+' '+str(selected['bandwidth_hz'])+' '+str(selected['digital_cutoff_hz'])
    return command+(' '+str(selected['phy_rate_hz']) if selected.get('hardware_rate_explicit') else '')


def frontend_choice(value,mode,feature,controls=None,hardware=None):
    if isinstance(value,dict):return frontend_custom(value,mode,controls,hardware)
    if feature is None:
        if value is not None:raise ValueError('Frontend profiles are unavailable in this backend/controller pair')
        return None
    key=feature['default'] if value is None else value
    selected=next((p for p in feature['profiles'] if p['id']==key),None)
    if selected is None or mode not in selected['modes']:
        raise ValueError('Choose a frontend profile supported by the selected receive mode')
    return selected


def verify_frontend(reply,selected):
    if selected is None:return
    actual=reply.get('frontend',{}).get('applied')
    if not isinstance(actual,dict) or any(actual.get(k)!=selected[k] for k in
        ('id','phy_rate_hz','rate_hz','bandwidth_hz','digital_cutoff_hz')):
        raise RuntimeError('Frontend configuration readback mismatch')


def gain_feature(caps):
    value=caps.get('rx_gain') if caps else None
    if not isinstance(value,dict) or value.get('version')!=1:return None
    if 'rx_gain' not in caps.get('controls',[]) or value.get('modes')!=['auto','manual']:return None
    if value.get('default_mode')!='auto' or value.get('units')!='milli_db':return None
    if value.get('live') is not True or value.get('limits_scope')!='running_station':return None
    return value


def gain_settings(value):
    if not isinstance(value,dict) or value.get('mode') not in ('auto','manual'):
        raise ValueError('Choose automatic or manual RX gain')
    if value['mode']=='auto':
        if value.get('gain_mdb') is not None:raise ValueError('Automatic gain does not accept a manual value')
        return {'mode':'auto','gain_mdb':None}
    level=value.get('gain_mdb')
    if type(level) is not int or not -200000<=level<=200000:
        raise ValueError('Provide a finite manual hardware gain in 0.001 dB units')
    return {'mode':'manual','gain_mdb':level}


def gain_supported(settings,state):
    if not isinstance(state,dict) or state.get('available') is not True:
        raise ValueError('Start reception with automatic gain to discover hardware gain limits')
    applied=state.get('applied')
    if not isinstance(applied,dict) or applied.get('mode') not in ('auto','manual'):
        raise ValueError('Hardware gain readback is unavailable')
    if settings['mode']=='auto':return
    limits=state.get('limits')
    if not isinstance(limits,dict) or any(type(limits.get(k)) is not int for k in ('min_mdb','max_mdb','step_mdb')):
        raise ValueError('Manual gain limits are unavailable for the current station')
    low,high,step=limits['min_mdb'],limits['max_mdb'],limits['step_mdb']
    if not -200000<=low<=high<=200000 or not 1<=step<=400000:
        raise ValueError('Invalid backend hardware gain limits')
    if not low<=settings['gain_mdb']<=high or (settings['gain_mdb']-low)%step:
        raise ValueError(f'Manual gain must be {low/1000:g} to {high/1000:g} dB in steps of {step/1000:g} dB')


def squelch_feature(caps):
    value = caps.get('noise_squelch') if caps else None
    if not isinstance(value, dict) or value.get('version') != 1:return None
    if 'noise_squelch' not in caps.get('controls', []) or value.get('modes') != ['nbfm']:return None
    if any(type(value.get(k)) is not int for k in ('min_milli','max_milli','step_milli',
                                                  'default_open_milli','default_close_milli')):return None
    if not 1 <= value['min_milli'] <= value['default_open_milli'] < value['default_close_milli'] <= value['max_milli'] <= 8000:return None
    if value['step_milli'] != 1 or value.get('default_enabled') is not False:return None
    return value


def squelch_settings(value):
    if not isinstance(value, dict) or type(value.get('enabled')) is not bool:
        raise ValueError('Provide an enabled flag and both squelch thresholds')
    opening, closing = value.get('open_milli'), value.get('close_milli')
    if type(opening) is not int or type(closing) is not int or not 1 <= opening < closing <= 8000:
        raise ValueError('Noise thresholds must satisfy 0.001 ≤ open < close ≤ 8.000 RMS')
    return {'enabled':value['enabled'], 'open_milli':opening, 'close_milli':closing}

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
        self.defaults['squelch'] = {'enabled':False, 'open_milli':200, 'close_milli':300}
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
                          'squelch_feature': None,
                          'gain_feature': None, 'frontend_feature':None, 'frontend_controls':None, 'rssi_feature':None, 'hardware_rate_feature':None,
                          'file_input': bool(input_file)}
        self._backend_updated=None
        self._caps = None
        self._shutdown = threading.Event()
        self._monitor = threading.Thread(target=self._poll, daemon=True)
        self._monitor.start()

    def snapshot(self):
        with self._snapshot_lock:
            age=None if self._backend_updated is None else max(0,(time.monotonic()-self._backend_updated)*1000)
            return {**self._snapshot,'backend_age_ms':age}

    def _publish(self, **changes):
        with self._snapshot_lock:
            if 'backend' in changes:self._backend_updated=time.monotonic()
            self._snapshot = {**self._snapshot, **changes}

    def _command(self, text, timeout=None):
        if timeout is None:
            timeout = 30 if text.startswith(('start', 'configure')) else 5
        reply = self.session.command(text, timeout=timeout)
        if reply.get('error') and 'state' not in reply:
            raise CommandRejected(reply['error'])
        if reply.get('error') or 'state' not in reply:
            raise RuntimeError(reply.get('error') or 'Invalid receiver reply')
        return reply

    def _set_squelch(self, settings):
        feature = squelch_feature(self._caps)
        if feature is None:raise ValueError('This backend/controller pair does not support noise squelch')
        if not feature['min_milli'] <= settings['open_milli'] < settings['close_milli'] <= feature['max_milli']:
            raise ValueError('Squelch thresholds are outside the backend limits')
        reply = self._command('squelch %d %d %d' %
                              (settings['enabled'], settings['open_milli'], settings['close_milli']))
        deadline = time.monotonic()+5
        while reply.get('squelch', {}).get('pending'):
            if time.monotonic() >= deadline:raise RuntimeError('Squelch application timed out')
            time.sleep(.01)
            reply = self._command('status')
        reported = reply.get('squelch', {})
        if reported.get('requested') != settings or (
                reply['state']=='running' and reply.get('mode')=='nbfm' and reported.get('applied') != settings):
            raise RuntimeError('Squelch settings readback mismatch')
        return reply

    def _set_gain(self,settings):
        # Refresh the frequency-specific limits immediately before the write.
        current=self._command('status')
        try:gain_supported(settings,current.get('gain'))
        except ValueError as exc:raise CommandRejected(str(exc)) from exc
        command='gain auto' if settings['mode']=='auto' else f"gain manual {settings['gain_mdb']}"
        reply=self._command(command)
        state=reply.get('gain',{});applied=state.get('applied')
        if not state.get('available') or not isinstance(applied,dict) or applied.get('mode')!=settings['mode'] or (
                settings['mode']=='manual' and applied.get('gain_mdb')!=settings['gain_mdb']):
            raise RuntimeError('Hardware gain readback mismatch')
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
        self._publish(checked_target=None, squelch_feature=None, gain_feature=None, frontend_feature=None, frontend_controls=None, rssi_feature=None, hardware_rate_feature=None)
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
        self._publish(backend=reply, squelch_feature=squelch_feature(self._caps),
                      gain_feature=gain_feature(self._caps), frontend_feature=frontend_feature(self._caps), frontend_controls=frontend_controls(self._caps), rssi_feature=rssi_feature(self._caps), hardware_rate_feature=hardware_rate_feature(self._caps),
                      checked_target={key: data.get(key, self.defaults.get(key, '')) for key in
                      ('radio', 'host', 'backend', 'identity_file')})

    def execute(self, action, data):
        if not self._operation.acquire(blocking=False):
            raise BusyError('Receiver is busy; wait for the current operation')
        try:
            if self._shutdown.is_set():
                raise RuntimeError('Controller is shutting down')
            # Validate edits before stopping a working receiver.
            settings = tuning(data) if action in ('start', 'tune') else None
            sq = squelch_settings(data['squelch']) if action in ('start','squelch') and 'squelch' in data else None
            gain = gain_settings(data.get('gain')) if action=='gain' else None
            if action=='gain':
                if not self.session:raise ValueError('Start reception with automatic gain first')
                if gain_feature(self._caps) is None:raise ValueError('Hardware gain control is unavailable in this backend/controller pair')
                gain_supported(gain,self.snapshot()['backend'].get('gain'))
            if action=='start' and sq is not None and sq['enabled'] and settings[1]!='nbfm':
                raise ValueError('Noise squelch is unavailable in WBFM')
            if action == 'squelch':
                if sq is None:raise ValueError('Provide squelch settings')
                if not self.session:raise ValueError('Start NBFM reception before applying squelch')
                if squelch_feature(self._caps) is None:raise ValueError('Noise squelch is unavailable in this backend/controller pair')
                if self.defaults['mode'] != 'nbfm':raise ValueError('Noise squelch is unavailable in WBFM')
                feature = squelch_feature(self._caps)
                if not feature['min_milli'] <= sq['open_milli'] < sq['close_milli'] <= feature['max_milli']:
                    raise ValueError('Squelch thresholds are outside the backend limits')
            selected_frontend=None
            if action=='tune':
                supported(settings,self._caps)
                selected_frontend=frontend_choice(data.get('frontend'),settings[1],frontend_feature(self._caps),frontend_controls(self._caps),hardware_rate_feature(self._caps))
            if action == 'tune' and self.session and any(
                key in data and data[key] != self.defaults.get(key, '')
                for key in ('radio', 'host', 'backend', 'identity_file')):
                raise ValueError('Stop reception before changing the connection target')
            volume = float(data.get('volume', self.defaults['volume']))
            if not math.isfinite(volume) or not 0 <= volume <= 1:
                raise ValueError('Volume must be between 0 and 1')
            if action not in ('start', 'stop', 'tune', 'volume', 'inspect', 'squelch', 'gain'):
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
                elif action == 'squelch':
                    reply = self._set_squelch(sq)
                    self.defaults = {**self.defaults, 'squelch':sq}
                    self._publish(backend=reply)
                elif action == 'gain':
                    reply=self._set_gain(gain)
                    self._publish(backend=reply)
                elif action == 'tune' and not self.session:
                    raise ValueError('Start reception before applying a new station')
                else:
                    if action == 'start' and self.session:
                        raise ValueError('Reception is already connected')
                    if not self.session:
                        self._connect(data)
                    supported(settings, self._caps)
                    selected_frontend=frontend_choice(data.get('frontend'),settings[1],frontend_feature(self._caps),frontend_controls(self._caps),hardware_rate_feature(self._caps))
                    if not self.sink:
                        device = data.get('device', '')
                        device = int(device) if str(device).isdecimal() else device or None
                        # Negotiate desktop output while the radio is idle.
                        # A Bluetooth/CoreAudio failure must not start RX.
                        self.sink = (DiscardPlayback(self.jitter) if self.discard else
                                     Playback(self.jitter, device, volume, self.audio_profile))
                    hz, mode = settings
                    reply = self._command(f'configure {hz} {mode}'+frontend_command(selected_frontend))
                    if action == 'start':
                        if sq is not None:
                            if squelch_feature(self._caps):
                                if sq['enabled'] and mode!='nbfm':raise ValueError('Noise squelch is unavailable in WBFM')
                                self._set_squelch(sq)
                            elif sq['enabled']:raise ValueError('This backend does not support noise squelch')
                        reply = self._command('start')
                    if reply['state'] != 'running':
                        raise RuntimeError('Receiver did not start')
                    if not self.input_file:verify_frontend(reply,selected_frontend)
                    self.defaults = {**self.defaults, 'frontend':({k:selected_frontend[k] for k in (('rate_hz','bandwidth_hz','digital_cutoff_hz','phy_rate_hz') if selected_frontend.get('hardware_rate_explicit') else ('rate_hz','bandwidth_hz','digital_cutoff_hz'))} if selected_frontend and selected_frontend['id']=='custom' else selected_frontend['id'] if selected_frontend else None), **{k: data[k] for k in
                                     ('host', 'backend', 'device', 'radio', 'identity_file') if k in data},
                                     'frequency_mhz': str(hz / 1e6), 'mode': mode, 'volume': volume}
                    if action == 'start' and sq is not None:self.defaults={**self.defaults,'squelch':sq}
                    self._publish(connected=True, state='receiving', backend=reply,
                                  playback=self.jitter.status(),
                                  output_stream=getattr(self.sink,'output_info',None))
                self._publish(defaults=self.defaults)
            except CommandRejected as exc:
                if self.snapshot()['connected']:
                    self._publish(error=str(exc))
                else:
                    self._disconnect()
                    self._publish(state='error', error=str(exc))
                raise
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
