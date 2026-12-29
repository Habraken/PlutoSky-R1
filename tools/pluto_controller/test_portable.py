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

if __name__=='__main__':unittest.main()
