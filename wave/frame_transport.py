"""Send bounded frames to graph-aware viewers without mutating receipt rows."""
from hashlib import sha256
import socket


def packets(raw):
    if len(raw) <= 2048:
        yield raw
        return
    if len(raw) > 8192:
        raise ValueError('dashboard frame too large')
    prefix = b'CCC1' + sha256(raw).digest()
    chunks = [raw[i:i+1900] for i in range(0, len(raw), 1900)]
    for index, chunk in enumerate(chunks):
        yield prefix + bytes((index, len(chunks))) + chunk


def transmit(live):
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as channel:
        channel.setblocking(False)
        for packet in packets(live._encode()):
            live._send(channel, packet)


def publish(live):
    live.data['seq'] += 1
    transmit(live)
