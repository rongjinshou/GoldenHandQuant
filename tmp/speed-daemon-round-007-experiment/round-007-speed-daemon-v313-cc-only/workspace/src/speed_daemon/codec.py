"""Standard-library wire codec for the Protohackers Speed Daemon."""

from __future__ import annotations

import struct

PLATE = 0x20
WANT_HEARTBEAT = 0x40
IAM_CAMERA = 0x80
IAM_DISPATCHER = 0x81
ERROR = 0x10
TICKET = 0x21
HEARTBEAT = 0x41


class IncompleteMessage(Exception):
    pass


class IllegalMessage(Exception):
    pass


def _take(buf: bytearray, n: int):
    if len(buf) < n:
        raise IncompleteMessage()
    chunk = bytes(buf[:n])
    del buf[:n]
    return chunk


def decode_plate(buf: bytearray):
    if len(buf) < 2:
        raise IncompleteMessage()
    plate_len = buf[1]
    if len(buf) < 2 + plate_len + 4:
        raise IncompleteMessage()
    del buf[:2]
    plate = bytes(buf[:plate_len])
    del buf[:plate_len]
    (timestamp,) = struct.unpack(">I", bytes(buf[:4]))
    del buf[:4]
    return plate, timestamp


def decode_want_heartbeat(buf: bytearray):
    if len(buf) < 5:
        raise IncompleteMessage()
    if buf[0] != WANT_HEARTBEAT:
        raise IllegalMessage()
    del buf[:5]
    return None


def decode_iam_camera(buf: bytearray):
    if len(buf) < 7:
        raise IncompleteMessage()
    if buf[0] != IAM_CAMERA:
        raise IllegalMessage()
    del buf[:1]
    road, mile, limit = struct.unpack(">HHH", bytes(buf[:6]))
    del buf[:6]
    return road, mile, limit


def decode_iam_dispatcher(buf: bytearray):
    if len(buf) < 2:
        raise IncompleteMessage()
    if buf[0] != IAM_DISPATCHER:
        raise IllegalMessage()
    numroads = buf[1]
    if len(buf) < 2 + numroads * 2:
        raise IncompleteMessage()
    del buf[:2]
    if numroads == 0:
        return ()
    roads = struct.unpack(">%dH" % numroads, bytes(buf[: numroads * 2]))
    del buf[: numroads * 2]
    return roads


_DECODERS = {
    PLATE: decode_plate,
    WANT_HEARTBEAT: decode_want_heartbeat,
    IAM_CAMERA: decode_iam_camera,
    IAM_DISPATCHER: decode_iam_dispatcher,
}


def decode_message(data: bytes):
    if not data:
        raise IncompleteMessage()
    type_id = data[0]
    decoder = _DECODERS.get(type_id)
    if decoder is None:
        raise IllegalMessage()
    buf = bytearray(data)
    return type_id, decoder(buf)


def decode_stream(buf: bytearray):
    messages = []
    while buf:
        type_id = buf[0]
        decoder = _DECODERS.get(type_id)
        if decoder is None:
            raise IllegalMessage()
        try:
            payload = decoder(buf)
        except IncompleteMessage:
            break
        messages.append((type_id, payload))
    return messages


def encode_error(msg: str) -> bytes:
    text = msg.encode("ascii")
    if len(text) > 0xFF:
        raise ValueError("error message too long")
    return struct.pack(">BB", ERROR, len(text)) + text


def encode_ticket(plate: bytes, road: int, mile1: int, timestamp1: int,
                  mile2: int, timestamp2: int, speed: int) -> bytes:
    if len(plate) > 0xFF:
        raise ValueError("plate too long")
    if not (0 <= road <= 0xFFFF):
        raise ValueError("road out of range")
    if not (0 <= mile1 <= 0xFFFF):
        raise ValueError("mile1 out of range")
    if not (0 <= mile2 <= 0xFFFF):
        raise ValueError("mile2 out of range")
    if not (0 <= timestamp1 <= 0xFFFFFFFF):
        raise ValueError("timestamp1 out of range")
    if not (0 <= timestamp2 <= 0xFFFFFFFF):
        raise ValueError("timestamp2 out of range")
    if not (0 <= speed <= 0xFFFF):
        raise ValueError("speed out of range")
    head = struct.pack(">BB", TICKET, len(plate))
    fields = struct.pack(">HHIHIH", road, mile1, timestamp1, mile2, timestamp2, speed)
    return head + plate + fields


def encode_heartbeat() -> bytes:
    return struct.pack(">B", HEARTBEAT)
