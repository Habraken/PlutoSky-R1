#!/usr/bin/env python3
"""Native receiver/UI integration using generated non-musical FM test tones."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np
from controller import Session
from jitter import JitterBuffer
from receiver import Receiver
from ui import make_server
from profiles import ProfileStore


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary', type=Path)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    binary = args.binary.resolve()
    results = {}
    with tempfile.TemporaryDirectory(prefix='pluto-ui-') as tmp:
        root = Path(tmp)
        for mode, offset, deviation, rate in [('nbfm', 50_000, 2500, 1_000_000), ('wbfm', 250_000, 75_000, 1_000_000), ('nbfm', 50_000, 2500, 4_000_000), ('wbfm', 250_000, 75_000, 4_000_000)]:
            label = mode if rate == 1_000_000 else mode + '_4m'
            path, pcm = root / (label + '.iq'), root / (label + '.pcm')
            n = np.arange(rate, dtype=float)
            phase = -2*np.pi*offset*n/rate + deviation/600*np.sin(2*np.pi*600*n/rate)
            signal = 400*np.exp(1j*phase)
            if mode == 'wbfm' and rate == 4_000_000:
                # This stronger signal aliases onto -250 kHz after /4 if the
                # anti-alias filter is absent. Its audio must not replace the
                # desired 600 Hz tone.
                blocker = 2*np.pi*750_000*n/rate + 75_000/2400*np.sin(2*np.pi*2400*n/rate)
                signal += 1600*np.exp(1j*blocker)
            block = np.column_stack((signal.real, signal.imag)).round().astype('<i2').tobytes()
            path.write_bytes(block * 3)
            session = Session([str(binary), '--stdio', '--input', str(path), '--pcm', str(pcm), '--seconds', '2', '--input-rate', str(rate)], JitterBuffer())
            try:
                reply = session.command(f'configure 98100000 {mode}')
                assert reply['receiver_control_version'] == 1 and reply['mode'] == mode, reply
                assert reply['lo_hz'] == 98_100_000 + offset, reply
                assert not reply['settings_applied'], reply
                assert session.command('start')['state'] == 'running'
                deadline = time.monotonic() + 10
                while True:
                    reply = session.command('status')
                    if reply['state'] != 'running':
                        break
                    assert time.monotonic() < deadline, 'DSP completion timeout'
                    time.sleep(.05)
                assert reply['state'] == 'completed' and not reply['error'], reply
                assert reply['queue_drops'] == reply['observed_gaps'] == 0, reply
                x = np.fromfile(pcm, dtype='<i2').astype(float)[9600:]
                assert len(x) > 48_000 and np.max(np.abs(x)) < 32767
                freqs = np.fft.rfftfreq(len(x), 1/48_000)
                power = np.abs(np.fft.rfft((x-x.mean())*np.hanning(len(x))))**2
                peak = float(freqs[power.argmax()])
                purity = float(power[np.abs(freqs-600) < 10].sum()/power.sum())
                assert abs(peak-600) < 2 and purity > .98, (peak, purity)
                results[label] = {'tone_hz': peak, 'tone_power_fraction': purity,
                                 'pcm_samples': reply['pcm_samples'], 'queue_drops': reply['queue_drops']}
                assert session.close()
            finally:
                if session.process.poll() is None:
                    session.close()

        receiver = Receiver(local_backend=binary, input_file=root/'wbfm.iq', discard=True)
        profile_store = ProfileStore(root/'profiles.json')
        server, url = make_server(receiver, profiles=profile_store)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base, token = url.split('#')

        def request(path, data=None, *, auth=True, origin=None):
            headers = {'X-Receiver-Token': token} if auth else {}
            if origin:
                headers['Origin'] = origin
            body = None if data is None else json.dumps(data).encode()
            if body is not None:
                headers['Content-Type'] = 'application/json'
            req = Request(base.rstrip('/')+path, data=body, headers=headers)
            try:
                with urlopen(req, timeout=40) as response:
                    return response.status, response.read()
            except HTTPError as exc:
                return exc.code, exc.read()

        def action(name, **changes):
            data = {'action': name, 'frequency_mhz': '98.1', 'mode': 'wbfm', 'volume': .4, **changes}
            code, body = request('/api/action', data)
            return code, json.loads(body)

        try:
            code, page = request('/', auth=False)
            assert code == 200 and b'Frequency' in page
            assert request('/api/state', auth=False)[0] == 403
            profile_data = {'action':'save','name':'Movable CaribouLite','radio':'cariboulite',
                            'host':'radio@192.0.2.1','backend':'/opt/radio/receiver'}
            assert request('/api/profiles',profile_data,auth=False)[0] == 403
            code, body = request('/api/profiles',profile_data)
            saved = json.loads(body)
            assert code == 200 and saved['profiles'][0]['host']=='radio@192.0.2.1',saved
            identifier = saved['selected']
            code, body = request('/api/profiles',{**profile_data,'id':identifier,'host':'pi@192.0.2.2'})
            assert code == 200 and len(json.loads(body)['profiles'])==1
            assert ProfileStore(root/'profiles.json').list()[0]['host']=='pi@192.0.2.2'
            assert request('/api/profiles',{**profile_data,'host':'-bad'})[0] == 400
            assert request('/api/profiles',{'action':'delete','id':identifier})[0] == 200
            assert profile_store.list() == []
            results['profiles'] = 'Authenticated save/edit/delete, persistence and invalid-target rejection passed'
            assert request('/api/action', {'action': 'stop'}, origin='https://example.com')[0] == 403
            assert action('start', frequency_mhz='nan')[0] == 400
            code, value = action('start')
            assert code == 200 and value['connected'] and value['backend']['mode'] == 'wbfm', value
            # Invalid edits must not interrupt a working receiver.
            assert action('tune', frequency_mhz='1')[0] == 400
            assert receiver.snapshot()['connected']
            code, value = action('tune', frequency_mhz='145.5', mode='nbfm')
            assert code == 200 and value['backend']['signal_hz'] == 145_500_000, value
            assert value['backend']['mode'] == 'nbfm' and value['backend']['state'] == 'running'
            if value.get('squelch_feature'):
                time.sleep(.15)
                epoch = receiver.session.epoch
                enabled = {'enabled':True,'open_milli':200,'close_milli':300}
                code, value = action('squelch', squelch=enabled)
                assert code == 200 and value['backend']['squelch']['applied']==enabled, value
                assert action('squelch', squelch={**enabled,'close_milli':100})[0] == 400
                assert receiver.snapshot()['connected']
                assert receiver.snapshot()['backend']['squelch']['applied']==enabled
                code, value = action('squelch', squelch={**enabled,'enabled':False})
                assert code == 200 and value['backend']['squelch']['gate']=='off',value
                assert receiver.session.epoch == epoch
                code, value = action('tune', mode='wbfm')
                assert code == 200 and value['backend']['squelch']['gate']=='not_applicable',value
                assert action('squelch', squelch=enabled)[0] == 400
                assert receiver.snapshot()['connected']
                results['squelch_api'] = 'Applied readback, invalid-setting preservation, no-restart updates and WBFM rejection passed'
            assert action('volume', volume=0)[0] == 200
            assert action('stop')[0] == 200 and not receiver.snapshot()['connected']
            assert action('start')[0] == 200
            assert action('stop')[0] == 200
            # A backend process dying is surfaced without freezing HTTP polling.
            assert action('start')[0] == 200
            receiver.session.process.kill()
            deadline = time.monotonic() + 8
            while receiver.snapshot()['connected'] and time.monotonic() < deadline:
                time.sleep(.1)
            code, body = request('/api/state')
            value = json.loads(body)
            assert code == 200 and value['state'] == 'error' and not value['connected'], value
            results['ui'] = 'HTTP controls, access checks, live retune, restart, invalid edits and disconnect reporting passed (discard sink)'
        finally:
            server.shutdown()
            server.server_close()
            receiver.close()
            thread.join(timeout=3)

    report = json.dumps(results, indent=2)+'\n'
    if args.report:
        args.report.write_text(report)
    print(report, end='')


if __name__ == '__main__':
    main()
