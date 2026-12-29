"""Portable framing. No sockets, audio drivers, SSH, or platform APIs here."""
import json
import struct
from dataclasses import dataclass

HEADER=struct.Struct('!4sBBHIQI')
MAX_PAYLOAD=4096
AUDIO=1
STATUS=2

@dataclass(frozen=True)
class Frame:
    kind: int
    flags: int
    sequence: int
    epoch: int
    payload: bytes

def read_exact(stream,count,*,allow_eof=False):
    data=bytearray()
    while len(data)<count:
        chunk=stream.read(count-len(data))
        if not chunk:
            if not data and allow_eof:return None
            raise EOFError('truncated protocol frame')
        data.extend(chunk)
    return bytes(data)

def read_frame(stream):
    header=read_exact(stream,HEADER.size,allow_eof=True)
    if header is None:return None
    magic,kind,flags,reserved,size,sequence,epoch=HEADER.unpack(header)
    if magic!=b'PSR1' or reserved or flags&~1 or kind not in (AUDIO,STATUS):
        raise ValueError('unsupported protocol header')
    if size>MAX_PAYLOAD or (kind==AUDIO and (not size or size%2 or size>1024)):
        raise ValueError('invalid payload size')
    return Frame(kind,flags,sequence,epoch,read_exact(stream,size))

def status_payload(frame):
    if frame.kind!=STATUS:raise ValueError('not a status frame')
    value=json.loads(frame.payload.decode('utf-8'))
    if not isinstance(value,dict):raise ValueError('status must be an object')
    return value
