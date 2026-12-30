"""Output negotiation and cleanup checks without physical audio hardware."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import numpy as np

from controller import Playback
from receiver import Receiver


class AudioTests(unittest.TestCase):
    def fake_audio(self,fail_open=0,fail_start=False):
        events=[];streams=[]
        class Error(Exception):pass
        class Stream:
            latency=.17
            def __init__(self,**settings):self.settings=settings
            def start(self):
                events.append('start')
                if fail_start and len(streams)==1:raise Error('transient start failure')
            def close(self):events.append('close')
            def stop(self):events.append('stop')
        def open_stream(**settings):
            events.append('open')
            if events.count('open')<=fail_open:raise Error('internal host error -9986')
            stream=Stream(**settings);streams.append(stream);return stream
        sd=SimpleNamespace(PortAudioError=Error,
            query_devices=lambda *args,**kwargs:{'name':'Headphones','index':3,'max_output_channels':2},
            check_output_settings=lambda **kwargs:None,RawOutputStream=open_stream)
        return sd,events,streams

    def test_transient_open_uses_host_buffer_fallback(self):
        sd,events,streams=self.fake_audio(fail_open=1)
        with patch.dict(sys.modules,{'sounddevice':sd}),patch('controller.time.sleep'):
            sink=Playback(SimpleNamespace(render=lambda n:np.zeros(n,dtype='int16')),3,.5)
        self.assertEqual(sink.output_info['blocksize'],0)
        self.assertEqual(sink.output_info['requested_latency'],'high')
        self.assertEqual(len(sink.output_info['previous_open_errors']),1)
        self.assertEqual(sink.output_info['channels'],1)
        sink.close();self.assertEqual(events[-2:],['stop','close'])

    def test_failed_start_closes_before_next_open(self):
        sd,events,streams=self.fake_audio(fail_start=True)
        with patch.dict(sys.modules,{'sounddevice':sd}),patch('controller.time.sleep'):
            sink=Playback(SimpleNamespace(render=lambda n:np.zeros(n,dtype='int16')),3,1)
        self.assertEqual(events[:4],['open','start','close','open'])
        sink.close()

    def test_stereo_fallback_duplicates_mono_at_selected_volume(self):
        sd,events,streams=self.fake_audio(fail_open=2)
        with patch.dict(sys.modules,{'sounddevice':sd}),patch('controller.time.sleep'):
            sink=Playback(SimpleNamespace(render=lambda n:np.array([100,200],dtype='int16')),3,.5)
        self.assertEqual(sink.output_info['channels'],2)
        out=bytearray(8)
        streams[-1].settings['callback'](out,2,None,SimpleNamespace(output_underflow=False))
        np.testing.assert_array_equal(np.frombuffer(out,dtype='int16'),[50,50,100,100])
        sink.close()

    def test_failed_audio_open_does_not_start_radio(self):
        commands=[]
        class Session:
            latest={'state':'idle'}
            def __init__(self,*args):pass
            def command(self,text,**kwargs):
                commands.append(text)
                return {'state':'idle','receiver_control_version':1}
            def close(self):return True
        with patch('receiver.output_devices',return_value=([],None)),\
             patch('receiver.Session',Session),\
             patch('receiver.Playback',side_effect=RuntimeError('audio unavailable')):
            receiver=Receiver(host='root@radio')
            try:
                with self.assertRaisesRegex(RuntimeError,'audio unavailable'):
                    receiver.execute('start',{'host':'root@radio','backend':'/tmp/rx',
                        'frequency_mhz':'92.6','mode':'wbfm','volume':.4})
                self.assertEqual(commands,['status'])
                self.assertFalse(receiver.snapshot()['connected'])
            finally:receiver.close()

    def test_explicit_buffered_stereo_plays_in_both_channels(self):
        sd,events,streams=self.fake_audio()
        with patch.dict(sys.modules,{'sounddevice':sd}):
            sink=Playback(SimpleNamespace(render=lambda n:np.array([100,-200],dtype='int16')),
                          3,.5,profile='buffered-stereo')
        try:
            settings=streams[0].settings
            self.assertEqual((settings['channels'],settings['blocksize'],settings['latency']),(2,0,'high'))
            out=bytearray(8)
            settings['callback'](out,2,None,SimpleNamespace(output_underflow=True))
            np.testing.assert_array_equal(np.frombuffer(out,dtype='int16'),[50,50,-100,-100])
            self.assertEqual(sink.device_underflows,1)
            self.assertEqual(events.count('open'),1)
        finally:sink.close()

    def test_open_retries_are_bounded_and_name_the_failed_device(self):
        sd,events,streams=self.fake_audio(fail_open=3)
        with patch.dict(sys.modules,{'sounddevice':sd}),patch('controller.time.sleep'):
            with self.assertRaisesRegex(RuntimeError,'Headphones.*after 3 attempts'):
                Playback(SimpleNamespace(render=lambda n:np.zeros(n,dtype='int16')),3,1)
        self.assertEqual(events.count('open'),3)
        self.assertEqual(streams,[])


if __name__=='__main__':unittest.main()
