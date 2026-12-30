#!/usr/bin/env python3
"""Exercise the shared squelch contract with generated FM/noise, never speakers."""
import argparse
import json
from pathlib import Path
import tempfile
import time

import numpy as np
from controller import Session
from jitter import JitterBuffer


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary',type=Path)
    parser.add_argument('--report',type=Path)
    args=parser.parse_args()
    binary=args.binary.resolve();report={}
    with tempfile.TemporaryDirectory(prefix='receiver-squelch-') as tmp:
        root=Path(tmp);iq=root/'stages.iq';pcm=root/'audio.pcm'
        rate=1_000_000;length=1_600_000
        n=np.arange(length,dtype=float)
        phase=-2*np.pi*50_000*n/rate+2500/600*np.sin(2*np.pi*600*n/rate)
        clean=400*np.exp(1j*phase)
        rng=np.random.default_rng(42)
        noise=400*(rng.normal(size=length)+1j*rng.normal(size=length))
        with iq.open('wb') as f:
            for block in (noise,clean,noise,clean):
                np.column_stack((block.real,block.imag)).round().astype('<i2').tofile(f)
        session=Session([str(binary),'--stdio','--input',str(iq),'--pcm',str(pcm)],JitterBuffer())
        def command(text):return session.command(text,timeout=10)
        def wait_elapsed(seconds):
            deadline=time.monotonic()+12
            while time.monotonic()<deadline:
                value=command('status')
                assert value['state']=='running',value
                if value['elapsed_seconds']>=seconds:return value
                time.sleep(.025)
            raise AssertionError('Timed out waiting for generated input')
        def applied(settings):
            deadline=time.monotonic()+2
            while time.monotonic()<deadline:
                value=command('status')
                if not value['squelch']['pending']:
                    assert value['squelch']['applied']==settings,value
                    return value
                time.sleep(.01)
            raise AssertionError('Squelch was not applied')
        try:
            command('configure 430125000 nbfm')
            first=command('start');feature=first['capabilities']['noise_squelch']
            assert feature['version']==1 and feature['modes']==['nbfm']
            value=wait_elapsed(.4)
            assert value['squelch']['requested']['enabled'] is False
            assert value['squelch']['gate']=='off',value
            epoch=session.epoch
            command('squelch 1 200 300')
            enabled={'enabled':True,'open_milli':200,'close_milli':300}
            applied(enabled)
            closed=wait_elapsed(1.1)
            assert closed['squelch']['gate']=='closed',closed
            assert closed['squelch']['muted_samples']>0,closed
            opened=wait_elapsed(2.2)
            assert opened['squelch']['gate']=='open',opened
            command('squelch 1 120 180')
            changed={'enabled':True,'open_milli':120,'close_milli':180}
            applied(changed)
            rejected=command('squelch 1 400 300')
            assert rejected.get('error'),rejected
            malformed=('squelch 1 -1 300','squelch 1 0 300','squelch 1 200 8001',
                       'squelch 2 200 300','squelch 1 nan 300',
                       'squelch 1 184467440737095516160 300','squelch 1 200 300 trailing')
            for text in malformed:
                # Exercise the actual backend parser, bypassing client validation.
                with session.command_lock:
                    session.process.stdin.write((text+'\n').encode());session.process.stdin.flush()
                    assert session.responses.get(timeout=2).get('error'),text
            unchanged=command('status')
            assert unchanged['state']=='running' and unchanged['squelch']['requested']==changed,unchanged
            closed_again=wait_elapsed(3.9)
            assert closed_again['squelch']['gate']=='closed',closed_again
            command('squelch 0 120 180')
            bypass=applied({**changed,'enabled':False})
            assert bypass['squelch']['gate']=='off',bypass
            final=wait_elapsed(4.5)
            assert session.epoch==epoch,'Squelch restarted the stream'
            assert all(final[c]==0 for c in ('queue_drops','observed_gaps','errors','audio_transport_drops')),final
            assert command('stop')['state']=='idle'
            audio=np.fromfile(pcm,dtype='<i2').astype(float)
            def rms(a,b):
                part=audio[round(a*48000):round(b*48000)]
                assert len(part)>100
                return float(np.sqrt(np.mean(part*part)))
            windows={'off_noise':rms(.2,.35),'closed_noise':rms(.9,1.4),
                     'open_tone':rms(2.0,2.8),'closed_again':rms(3.6,3.85),
                     'bypass_noise':rms(4.15,4.4)}
            assert windows['closed_noise']==0 and windows['closed_again']==0,windows
            assert all(windows[k]>10 for k in ('off_noise','open_tone','bypass_noise')),windows
            report['nbfm']={'audio_rms_windows':windows,'live_threshold_readback':True,
                            'invalid_settings_preserved_rx':True,'malformed_requests_rejected':len(malformed),
                            'stream_epoch_unchanged':True,
                            'closed_gate_keeps_pcm_stream':True}
            command('configure 92600000 wbfm')
            assert command('squelch 1 200 300').get('error')
            value=command('status')
            assert value['squelch']['gate']=='not_applicable' and not value['squelch']['supported'],value
            report['wbfm']='Enable rejected without changing configuration; gate not applicable'
        finally:
            assert session.close(),'Radio cleanup not confirmed'
    report['audio']='Generated signal/noise only; no physical playback'
    text=json.dumps(report,indent=2)+'\n'
    if args.report:args.report.write_text(text)
    print(text,end='')


if __name__=='__main__':main()
