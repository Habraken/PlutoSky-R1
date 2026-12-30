"""Hardware-free tests intended to run unchanged on all three desktop OSes."""
import io
import unittest
import numpy as np
from jitter import JitterBuffer
from protocol import HEADER, AUDIO, read_frame

def encoded(payload=b'\x01\x00',magic=b'PSR1',kind=AUDIO,size=None):
    return HEADER.pack(magic,kind,0,0,len(payload) if size is None else size,17,3)+payload

class Fragmented(io.BytesIO):
    def read(self,n=-1):return super().read(min(n,2))

class ProtocolTests(unittest.TestCase):
    def test_fragmentation(self):
        stream=Fragmented(encoded()*2)
        for _ in range(2):
            f=read_frame(stream);self.assertEqual((f.sequence,f.epoch,f.payload),(17,3,b'\x01\x00'))
        self.assertIsNone(read_frame(stream))
    def test_bounds_and_truncation(self):
        for data in [encoded(magic=b'BAD!'),encoded(size=1000000),encoded(b'x')]:
            with self.assertRaises(ValueError):read_frame(io.BytesIO(data))
        with self.assertRaises(EOFError):read_frame(io.BytesIO(encoded()[:-1]))

class JitterTests(unittest.TestCase):
    def test_starvation_and_bound(self):
        b=JitterBuffer();self.assertTrue(np.all(b.render(480)==0))
        b.push(np.zeros(8000,dtype='<i2').tobytes());b.render(480)
        for _ in range(20):b.render(480)
        self.assertGreater(b.status()['jitter_underruns'],0)
        b.push(np.zeros(30000,dtype='<i2').tobytes())
        self.assertLessEqual(b.count,b.capacity)
        self.assertGreater(b.status()['jitter_overflows'],0)
        b.reset();self.assertFalse(b.status()['primed'])
    def test_clock_drift_both_directions(self):
        for ppm in (-300,300):
            b=JitterBuffer();b.push(np.zeros(b.target+2,dtype='<i2').tobytes())
            fraction=0.
            for _ in range(40000):
                fraction+=480*(1+ppm/1e6);n=int(fraction);fraction-=n
                b.push(np.zeros(n,dtype='<i2').tobytes());b.render(480)
            s=b.status()
            self.assertEqual((s['jitter_underruns'],s['jitter_overflows']),(0,0))
            self.assertAlmostEqual(s['clock_correction_ppm'],ppm,delta=60)
    def test_bursty_delivery(self):
        b=JitterBuffer();b.push(np.zeros(b.target+2,dtype='<i2').tobytes())
        for n in range(10000):
            if n%6==5:b.push(np.zeros(2880,dtype='<i2').tobytes())
            b.render(480)
        self.assertEqual((b.underruns,b.overflows),(0,0))

    def test_partial_underrun_keeps_audio_and_fades_recovery(self):
        b=JitterBuffer();b.push(np.full(8000,1000,dtype='<i2').tobytes())
        for _ in range(25):
            audio=b.render(480)
            if b.underruns:break
        self.assertEqual(b.underruns,1)
        self.assertGreater(np.count_nonzero(audio),0)
        self.assertEqual(audio[-1],0)
        self.assertEqual(b.dropped,0)
        self.assertEqual(b.status()['target_ms'],200)
        self.assertGreater(b.status()['last_underrun']['missing_audio_ms'],0)
        b.push(np.full(b.target+2,1000,dtype='<i2').tobytes())
        recovered=b.render(480)
        self.assertGreater(recovered[0],0)
        self.assertLess(recovered[0],recovered[-1])
        self.assertEqual(recovered[-1],1000)
        self.assertTrue(b.primed)

    def test_repeated_delivery_stalls_learn_bounded_cushion(self):
        tick=[0.]
        b=JitterBuffer(clock=lambda:tick[0])
        b.push(np.zeros(b.target+2,dtype='<i2').tobytes())
        pending=0
        for t in range(6000):
            tick[0]+=.01;pending+=480
            # A repeated 180 ms stall exceeds the initial 150 ms cushion.
            # The first underrun learns 200 ms; later identical stalls fit.
            if not 50<=t%200<68:
                b.push(np.zeros(pending,dtype='<i2').tobytes());pending=0
            b.render(480)
        self.assertEqual(b.underruns,1)
        self.assertEqual(b.overflows,0)
        self.assertEqual(b.status()['target_ms'],200)
        self.assertGreater(b.status()['max_packet_gap_ms'],180)
        self.assertLessEqual(b.count,b.capacity)

    def test_adaptive_target_caps_and_reset_stays_silent(self):
        b=JitterBuffer()
        for _ in range(6):
            b.push(np.full(b.target+2,1000,dtype='<i2').tobytes())
            previous=b.underruns
            for _ in range(40):
                b.render(480)
                if b.underruns>previous:break
        self.assertEqual(b.status()['target_ms'],300)
        self.assertEqual(b.status()['capacity_ms'],500)
        b.reset();self.assertEqual(b.count,0)
        self.assertTrue(np.all(b.render(480)==0))
        # A caller's already-larger target must never be reduced on underrun.
        high=JitterBuffer(target_ms=490)
        self.assertGreaterEqual(high.max_target,high.target)

if __name__=='__main__':unittest.main()
