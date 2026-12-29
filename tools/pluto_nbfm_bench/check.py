#!/usr/bin/env python3
"""Offline acceptance checks: real FM, chunk independence, invalid inputs."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import numpy as np

p = argparse.ArgumentParser()
p.add_argument('binary', type=Path)
p.add_argument('--capture', type=Path)
p.add_argument('--report', type=Path)
a = p.parse_args()
binary = str(a.binary.resolve())
results = {}
with tempfile.TemporaryDirectory(prefix='pluto-bench-check-') as d:
    d = Path(d)
    n = np.arange(1000000, dtype=np.float64)
    phase = 2*np.pi*(-50000*n/1000000) + (2500/600)*np.sin(2*np.pi*600*n/1000000)
    iq = np.column_stack((400*np.cos(phase), 400*np.sin(phase))).round().astype('<i2')
    synthetic = d/'synthetic.iq'
    iq.tofile(synthetic)
    def run(source, block, name):
        pcm = d/(name+'.pcm')
        r = subprocess.run([binary, '--input', str(source), '--block', str(block),
            '--offset', '-50000', '--output', str(pcm)], capture_output=True, text=True, check=True)
        return json.loads(r.stdout), pcm.read_bytes()
    def tone(pcm):
        x = np.frombuffer(pcm, dtype='<i2').astype(float)[4800:]
        f = np.fft.rfftfreq(len(x), 1/48000)
        power = abs(np.fft.rfft((x-x.mean())*np.hanning(len(x))))**2
        peak = float(f[power.argmax()])
        fraction = float(power[(f>590)&(f<610)].sum()/power[(f>=100)&(f<=5000)].sum())
        assert abs(peak-600)<2, (peak, fraction)
        assert fraction>.98, (peak, fraction)
        return {'tone_hz':peak, 'tone_band_fraction':fraction}
    metrics, pcm = run(synthetic, 10000, 'synthetic')
    assert 47998 <= metrics['pcm_samples'] <= 48000
    _, odd_pcm = run(synthetic, 997, 'odd-chunks')
    assert pcm == odd_pcm, 'PCM changes with processing chunk size'
    results['synthetic'] = {**metrics, **tone(pcm), 'chunk_equivalence':'byte-identical'}
    if a.capture:
        metrics, pcm = run(a.capture.resolve(),10000,'capture')
        results['capture'] = {**metrics, **tone(pcm)}
    for name, content, args in [
        ('empty', b'', []), ('truncated', b'abc', []),
        ('unsupported-rate', iq[:10].tobytes(), ['--rate','1500000']),
    ]:
        path=d/name;path.write_bytes(content)
        r=subprocess.run([binary,'--input',str(path)]+args,capture_output=True,text=True)
        assert r.returncode != 0, name
        results[name]='rejected'
text=json.dumps(results,indent=2)+'\n'
if a.report:
    a.report.parent.mkdir(parents=True,exist_ok=True)
    a.report.write_text(text)
print(text,end='')
