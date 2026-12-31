#!/usr/bin/env python3
"""macOS/Windows/Linux CLI controller. SSH and audio are replaceable adapters."""
import argparse
import json
from pathlib import Path
import queue
import re
import shlex
import subprocess
import sys
import threading
import time

from jitter import JitterBuffer
from protocol import AUDIO, read_frame, status_payload

class Session:
    def __init__(self,command,jitter,record=None):
        self.jitter=jitter;self.responses=queue.Queue(maxsize=8)
        self.command_lock=threading.Lock()
        self.done=threading.Event();self.error=None;self.frames=0;self.samples=0;self.gaps=0
        self.epoch=None;self.expected=None;self.latest={}
        self.record=open(record,'wb') if record else None
        try:self.process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=0)
        except Exception:
            if self.record:self.record.close()
            raise
        self.reader=threading.Thread(target=self._receive,daemon=True);self.reader.start()

    def _receive(self):
        try:
            while frame:=read_frame(self.process.stdout):
                if frame.kind==AUDIO:
                    changed=frame.epoch!=self.epoch
                    gap=self.expected is not None and frame.sequence!=self.expected and not changed
                    if changed or gap or frame.flags&1:
                        if gap or frame.flags&1:self.gaps+=1
                        self.jitter.reset()
                    self.epoch=frame.epoch;self.expected=frame.sequence+len(frame.payload)//2
                    self.frames+=1;self.samples+=len(frame.payload)//2
                    if self.record:self.record.write(frame.payload)
                    self.jitter.push(frame.payload)
                else:
                    value=status_payload(frame);self.latest=value
                    if frame.sequence:self.responses.put(value,timeout=1)
        except Exception as e:self.error=str(e)
        finally:
            if self.record:self.record.close()
            self.done.set()

    def command(self,text,timeout=10):
        if text not in ('start','stop','status','quit') and not re.fullmatch(
                r'configure [0-9]{8,10} (nbfm|wbfm)( ([a-z][a-z0-9_]{0,23}|custom [0-9]{1,8} [0-9]{1,8} [0-9]{1,8}( [0-9]{1,8})?))?|squelch [01] [0-9]{1,4} [0-9]{1,4}|gain auto|gain manual -?[0-9]{1,6}',text):
            raise ValueError('unsupported command')
        with self.command_lock:
            if self.error:raise RuntimeError(self.error)
            self.process.stdin.write((text+'\n').encode());self.process.stdin.flush()
            deadline=time.monotonic()+timeout
            while time.monotonic()<deadline:
                try:return self.responses.get(timeout=.1)
                except queue.Empty:
                    if self.done.is_set():raise RuntimeError(self.error or 'backend disconnected')
            # Replies are ordered, not tagged with a client request ID. Never
            # reuse the session after a timeout and mistake a late reply for
            # the next command's response.
            self.error='backend reply timeout; reconnect required'
            raise TimeoutError(self.error)

    def close(self):
        graceful=False
        if self.process.poll() is None and not self.done.is_set():
            try:
                state=self.command('stop',timeout=3)
                graceful=state.get('state')=='idle' and not state.get('error')
                self.command('quit',timeout=3)
            except (OSError,RuntimeError,TimeoutError):pass
        try:self.process.stdin.close()
        except OSError:pass
        try:self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        self.reader.join(timeout=3)
        self.process.stdout.close()
        return graceful

class Playback:
    def __init__(self,jitter,device,volume,profile='auto'):
        import sounddevice as sd
        self.device_underflows=0;self.volume=volume
        info=sd.query_devices(device,kind='output')
        attempts=[(1,480,'low'),(1,0,'high')]
        if info['max_output_channels']>=2:attempts.append((2,0,'high'))
        if profile=='buffered-stereo':
            if info['max_output_channels']<2:raise ValueError('Buffered stereo requires a two-channel output')
            attempts=[(2,0,'high')]
        elif profile!='auto':raise ValueError('Unknown audio profile')
        self.open_attempts=[];self.stream=None
        for channels,blocksize,latency in attempts:
            if self.open_attempts:time.sleep(.25)
            stream=None
            def callback(outdata,frames,timing,status,channels=channels):
                if status.output_underflow:self.device_underflows+=1
                data=jitter.render(frames)
                volume=self.volume
                if volume!=1:data=(data.astype('float32')*volume).astype('int16')
                # Stereo fallback duplicates the mono receiver in both ears;
                # it does not claim stereo broadcast decoding.
                outdata[:]=(data if channels==1 else data.repeat(channels)).tobytes()
            try:
                sd.check_output_settings(device=device,channels=channels,dtype='int16',samplerate=48000)
                stream=sd.RawOutputStream(samplerate=48000,channels=channels,dtype='int16',
                    blocksize=blocksize,latency=latency,device=device,callback=callback)
                stream.start()
                self.stream=stream;self.latency=stream.latency
                self.output_info={'name':info['name'],'device_id':info.get('index',device),
                    'channels':channels,'samplerate':48000,'blocksize':blocksize,
                    'requested_latency':latency,'output_latency_seconds':self.latency,
                    'previous_open_errors':list(self.open_attempts)}
                return
            except Exception as exc:
                if stream is not None:stream.close()
                if not isinstance(exc,sd.PortAudioError):raise
                self.open_attempts.append({'channels':channels,'blocksize':blocksize,
                    'latency':latency,'error':str(exc)})
        raise RuntimeError(f"Cannot open output {info['name']} at 48 kHz after {len(attempts)} attempts. "
            "Reconnect/select the output and retry; if it was connected after launch, restart the controller. "
            f"Last error: {self.open_attempts[-1]['error']}")
    def close(self):
        try:self.stream.stop()
        finally:self.stream.close()

class DiscardPlayback:
    """Paced sink for headless transport/buffer tests; no device validation."""
    def __init__(self,jitter):
        self.stop=threading.Event();self.device_underflows=0;self.latency=None
        def run():
            deadline=time.monotonic()
            while not self.stop.is_set():
                jitter.render(480);deadline+=.01
                self.stop.wait(max(0,deadline-time.monotonic()))
        self.thread=threading.Thread(target=run,daemon=True);self.thread.start()
    def close(self):self.stop.set();self.thread.join()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    target=p.add_mutually_exclusive_group(required=False)
    target.add_argument('--host',help='SSH destination, e.g. radio@plutosky.local')
    target.add_argument('--local-backend',type=Path,help='Native stdio backend for development tests')
    p.add_argument('--backend',default='/run/plutosky/backend')
    p.add_argument('--ssh',default='ssh')
    p.add_argument('--ssh-option',action='append',default=[],help='Optional OpenSSH setting; repeat for multiple settings')
    p.add_argument('--ssh-config',type=Path,help='SSH config with per-host identities')
    p.add_argument('--input',type=Path,help='Recorded IQ for local development only')
    p.add_argument('--remote-input',help='POSIX IQ file path on SSH host, for deterministic replay tests')
    p.add_argument('--seconds',type=float,default=60)
    p.add_argument('--device',help='PortAudio device name or numeric index')
    p.add_argument('--audio-profile',choices=('auto','buffered-stereo'),default='auto',
                   help='Buffered stereo uses host-selected blocks and higher device latency')
    p.add_argument('--list-devices',action='store_true')
    p.add_argument('--discard',action='store_true',help='Use a paced sink, without speaker output')
    p.add_argument('--volume',type=float,default=.4)
    p.add_argument('--target-ms',type=int,default=150)
    p.add_argument('--report',type=Path)
    p.add_argument('--record',type=Path,help='Save received S16LE PCM before playback resampling')
    a=p.parse_args()
    if a.list_devices:
        import sounddevice as sd
        print(sd.query_devices());return 0
    if not (a.host or a.local_backend):p.error('--host or --local-backend is required')
    if not 0<=a.volume<=1 or not 0<a.seconds<=86400:p.error('invalid volume or duration')
    if a.input and not a.local_backend:p.error('--input is for local development only')
    if a.remote_input and not a.host:p.error('--remote-input requires --host')
    if a.host:
        if a.host.startswith('-') or any(c.isspace() for c in a.host):p.error('invalid SSH destination')
        command=[a.ssh,'-T','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=2']
        if a.ssh_config:command+=['-F',str(a.ssh_config)]
        for option in a.ssh_option:command+=['-o',option]
        remote=[a.backend,'--stdio']
        if a.remote_input:remote+=['--input',a.remote_input]
        command+=['--',a.host,shlex.join(remote)]
    else:
        command=[str(a.local_backend.resolve()),'--stdio']
        if a.input:command+=['--input',str(a.input.resolve())]
    jitter=JitterBuffer(target_ms=a.target_ms)
    session=None;sink=None;error=None;graceful=False;last={};runtime_playback={};begin=time.monotonic()
    try:
        # Check the audio dependency before opening the radio.
        if not a.discard:__import__('sounddevice')
        session=Session(command,jitter,a.record)
        last=session.command('start',timeout=60)
        if last.get('state')!='running':raise RuntimeError('backend start failed: '+json.dumps(last))
        device=int(a.device) if a.device and a.device.isdecimal() else a.device
        sink=DiscardPlayback(jitter) if a.discard else Playback(jitter,device,a.volume,a.audio_profile)
        begin=time.monotonic();next_status=begin
        while time.monotonic()-begin<a.seconds:
            if session.done.wait(.05):raise RuntimeError(session.error or 'backend disconnected')
            if session.latest.get('state')=='completed':break
            if session.latest.get('state')=='fault':raise RuntimeError(session.latest.get('error','backend fault'))
            if time.monotonic()>=next_status:
                last=session.command('status')
                print(json.dumps({'backend':last,'playback':jitter.status()}),flush=True)
                next_status=time.monotonic()+2
                if last.get('state')=='completed':break
                if last.get('state')=='fault':raise RuntimeError(last.get('error','backend fault'))
    except KeyboardInterrupt:pass
    except Exception as e:error=str(e);print(error,file=sys.stderr)
    finally:
        runtime_playback=jitter.status()
        if sink:sink.close()
        if session:graceful=session.close()
    report={'platform':sys.platform,'elapsed_seconds':time.monotonic()-begin,
        'playback_mode':'discard' if a.discard else 'PortAudio','error':error,
        'graceful_rx_stop':graceful,'backend':session.latest if session else last,
        'audio_frames':session.frames if session else 0,'audio_samples':session.samples if session else 0,
        'wire_discontinuities':session.gaps if session else 0,'playback':jitter.status(),
        'playback_at_stop_request':runtime_playback,
        'device_underflows':sink.device_underflows if sink else 0,
        'device_output_latency_seconds':sink.latency if sink else None}
    if a.report:a.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))
    return 1 if error or not graceful else 0

if __name__=='__main__':raise SystemExit(main())
