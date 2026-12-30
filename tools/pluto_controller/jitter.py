"""Bounded mono playback buffer with continuous fractional clock adaptation."""
import threading
import time
import numpy as np

class JitterBuffer:
    def __init__(self,rate=48000,target_ms=150,capacity_ms=500,clock=time.monotonic):
        if not 20<=target_ms<capacity_ms<=2000:raise ValueError('invalid buffer limits')
        self.rate=rate
        self.base_target=round(rate*target_ms/1000)
        self.target=self.base_target
        self.capacity=round(rate*capacity_ms/1000)
        self.max_target=max(self.base_target,min(self.capacity-round(rate*.02),round(rate*.3)))
        self.clock=clock
        self.buffer=np.empty(self.capacity,dtype=np.float32)
        self.lock=threading.Lock()
        self.head=0;self.count=0;self.phase=0.;self.primed=False
        self.smoothed=float(self.target);self.ratio=1.
        self.underruns=0;self.overflows=0;self.dropped=0;self.discontinuities=0
        self.startup_silence=0;self.rendered=0;self.lock_misses=0
        self.fade_frames=max(1,round(rate*.005));self.fade_position=0;self.last_output=0
        self.last_push_at=None;self.last_render_at=None
        self.max_push_gap=0.;self.max_callback_gap=0.;self.last_underrun=None
        self.target_increases=0

    def _reset(self):
        self.head=0;self.count=0;self.phase=0.;self.primed=False
        self.smoothed=float(self.target);self.ratio=1.
        self.fade_position=0;self.last_output=0
        self.last_push_at=None;self.last_render_at=None

    def reset(self):
        with self.lock:self._reset();self.discontinuities+=1

    def push(self,pcm):
        samples=np.frombuffer(pcm,dtype='<i2').astype(np.float32)
        timestamp=self.clock()
        with self.lock:
            if self.count+len(samples)>self.capacity:
                self.overflows+=1;self.dropped+=self.count
                self._reset()
            if self.last_push_at is not None:
                self.max_push_gap=max(self.max_push_gap,timestamp-self.last_push_at)
            self.last_push_at=timestamp
            if len(samples)>self.capacity:
                self.dropped+=len(samples)-self.capacity;samples=samples[-self.capacity:]
            tail=(self.head+self.count)%self.capacity
            first=min(len(samples),self.capacity-tail)
            self.buffer[tail:tail+first]=samples[:first]
            self.buffer[:len(samples)-first]=samples[first:]
            self.count+=len(samples)

    def render(self,frames):
        out=np.zeros(frames,dtype=np.int16)
        if not frames:return out
        # A late network writer must never block the device callback.
        if not self.lock.acquire(blocking=False):
            self.lock_misses+=1;return out
        try:
            timestamp=self.clock()
            callback_gap=0. if self.last_render_at is None else timestamp-self.last_render_at
            self.last_render_at=timestamp
            self.max_callback_gap=max(self.max_callback_gap,callback_gap)
            if not self.primed:
                if self.count<self.target+2:
                    self.startup_silence+=frames;return out
                self.primed=True
            # Smooth bursty packet arrival before adjusting the resampling rate.
            alpha=min(1.,frames/(self.rate*2.))
            self.smoothed+=(self.count-self.smoothed)*alpha
            correction=np.clip((self.smoothed-self.target)/self.target*.002,-.001,.001)
            self.ratio=1.+float(correction)
            positions=self.phase+np.arange(frames)*self.ratio
            # Render all usable samples before filling only the missing tail
            # with silence. Do not throw away a partial callback's audio.
            valid=int(np.searchsorted(positions,self.count-1,side='left'))
            left=positions[:valid].astype(np.int64);fraction=positions[:valid]-left
            a=self.buffer[(self.head+left)%self.capacity]
            b=self.buffer[(self.head+left+1)%self.capacity]
            out[:valid]=np.clip(np.rint(a+(b-a)*fraction),-32768,32767).astype(np.int16)
            fade=min(valid,self.fade_frames-self.fade_position)
            if fade:
                gains=(self.fade_position+np.arange(fade)+1)/self.fade_frames
                out[:fade]=np.rint(out[:fade]*gains).astype(np.int16)
                self.fade_position+=fade
            advanced=self.phase+valid*self.ratio;consumed=int(advanced)
            self.phase=advanced-consumed
            self.head=(self.head+consumed)%self.capacity;self.count-=consumed
            self.rendered+=valid
            if valid<frames:
                self.underruns+=1
                self.last_underrun={
                    'available_audio_ms':1000*valid/self.rate,
                    'missing_audio_ms':1000*(frames-valid)/self.rate,
                    'since_last_packet_ms':None if self.last_push_at is None else 1000*(timestamp-self.last_push_at),
                    'callback_gap_ms':1000*callback_gap,
                    'target_before_ms':1000*self.target/self.rate}
                fade=min(valid,self.fade_frames)
                if fade:
                    out[valid-fade:valid]=np.rint(out[valid-fade:valid]*np.linspace(1,0,fade)).astype(np.int16)
                elif self.last_output:
                    fade=min(frames,self.fade_frames)
                    out[:fade]=np.rint(np.linspace(self.last_output,0,fade)).astype(np.int16)
                # Learn a little more cushion for this session, without
                # unlimited latency growth or changing the buffer capacity.
                increased=min(self.max_target,self.target+round(self.rate*.05))
                if increased>self.target:self.target_increases+=1
                self.target=increased
                self.primed=False;self.smoothed=float(self.target);self.ratio=1.
                self.fade_position=0
            self.last_output=int(out[-1])
            return out
        finally:self.lock.release()

    def status(self):
        with self.lock:
            return {'buffered_ms':1000*self.count/self.rate,'target_ms':1000*self.target/self.rate,
                'base_target_ms':1000*self.base_target/self.rate,'max_target_ms':1000*self.max_target/self.rate,
                'target_increases':self.target_increases,
                'capacity_ms':1000*self.capacity/self.rate,'primed':self.primed,
                'clock_correction_ppm':(self.ratio-1)*1e6,'jitter_underruns':self.underruns,
                'jitter_overflows':self.overflows,'dropped_samples':self.dropped,
                'buffer_resets':self.discontinuities,'startup_silence_samples':self.startup_silence,
                'rendered_samples':self.rendered,'callback_lock_misses':self.lock_misses,
                'max_packet_gap_ms':1000*self.max_push_gap,'max_callback_gap_ms':1000*self.max_callback_gap,
                'last_underrun':None if self.last_underrun is None else dict(self.last_underrun)}
