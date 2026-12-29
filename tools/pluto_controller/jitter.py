"""Bounded mono playback buffer with continuous fractional clock adaptation."""
import threading
import numpy as np

class JitterBuffer:
    def __init__(self,rate=48000,target_ms=150,capacity_ms=500):
        if not 20<=target_ms<capacity_ms<=2000:raise ValueError('invalid buffer limits')
        self.rate=rate
        self.target=round(rate*target_ms/1000)
        self.capacity=round(rate*capacity_ms/1000)
        self.buffer=np.empty(self.capacity,dtype=np.float32)
        self.lock=threading.Lock()
        self.head=0;self.count=0;self.phase=0.;self.primed=False
        self.smoothed=float(self.target);self.ratio=1.
        self.underruns=0;self.overflows=0;self.dropped=0;self.discontinuities=0
        self.startup_silence=0;self.rendered=0;self.lock_misses=0

    def _reset(self):
        self.head=0;self.count=0;self.phase=0.;self.primed=False
        self.smoothed=float(self.target);self.ratio=1.

    def reset(self):
        with self.lock:self._reset();self.discontinuities+=1

    def push(self,pcm):
        samples=np.frombuffer(pcm,dtype='<i2').astype(np.float32)
        with self.lock:
            if self.count+len(samples)>self.capacity:
                self.overflows+=1;self.dropped+=self.count
                self._reset()
            if len(samples)>self.capacity:
                self.dropped+=len(samples)-self.capacity;samples=samples[-self.capacity:]
            tail=(self.head+self.count)%self.capacity
            first=min(len(samples),self.capacity-tail)
            self.buffer[tail:tail+first]=samples[:first]
            self.buffer[:len(samples)-first]=samples[first:]
            self.count+=len(samples)

    def render(self,frames):
        out=np.zeros(frames,dtype=np.int16)
        # A late network writer must never block the device callback.
        if not self.lock.acquire(blocking=False):
            self.lock_misses+=1;return out
        try:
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
            need=int(positions[-1])+2
            if need>self.count:
                self.underruns+=1;self._reset();return out
            left=positions.astype(np.int64);fraction=positions-left
            a=self.buffer[(self.head+left)%self.capacity]
            b=self.buffer[(self.head+left+1)%self.capacity]
            out[:]=np.clip(np.rint(a+(b-a)*fraction),-32768,32767).astype(np.int16)
            advanced=self.phase+frames*self.ratio;consumed=int(advanced)
            self.phase=advanced-consumed
            self.head=(self.head+consumed)%self.capacity;self.count-=consumed
            self.rendered+=frames
            return out
        finally:self.lock.release()

    def status(self):
        with self.lock:
            return {'buffered_ms':1000*self.count/self.rate,'target_ms':1000*self.target/self.rate,
                'capacity_ms':1000*self.capacity/self.rate,'primed':self.primed,
                'clock_correction_ppm':(self.ratio-1)*1e6,'jitter_underruns':self.underruns,
                'jitter_overflows':self.overflows,'dropped_samples':self.dropped,
                'buffer_resets':self.discontinuities,'startup_silence_samples':self.startup_silence,
                'rendered_samples':self.rendered,'callback_lock_misses':self.lock_misses}
