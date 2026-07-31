"""Binary protocol codec for Protohackers Speed Daemon (problem 6).

Self-contained, standard-library-only encoding/decoding helpers for the
wire protocol shared by the camera, dispatcher, and client modules.

All multi-byte integers are unsigned big-endian. Strings are one-byte
length-prefixed ASCII.
"""

from __future__ import annotations

import asyncio
import typing

__all__ = [
    "ProtocolError",
    "ERROR",
    "PLATE",
    "TICKET",
    "WANT_HEARTBEAT",
    "HEARTBEAT",
    "I_AM_CAMERA",
    "I_AM_DISPATCHER",
    "read_u8",
    "read_u16",
    "read_u32",
    "read_str",
    "encode_str",
    "encode_error",
    "encode_heartbeat",
    "encode_ticket",
]

# Message type constants.
ERROR = 0x10
PLATE = 0x20
TICKET = 0x21
WANT_HEARTBEAT = 0x40
HEARTBEAT = 0x41
I_AM_CAMERA = 0x80
I_AM_DISPATCHER = 0x81

_U8_MAX = 0xFF
_U16_MAX = 0xFFFF
_U32_MAX = 0xFFFFFFFF
_U32_LIMIT = 0xFFFFFFFF  # maximum 32-bit value (speed sentinel for "too fast")


class ProtocolError(Exception):
    """Raised for malformed or out-of-range wire data."""


async def _read_exact(reader: asyncio.StreamReader, n: int) -> bytes:
    try:
        data = await reader.readexactly(n)
    except asyncio.IncompleteReadError as exc:
        raise ProtocolError("unexpected end of stream") from exc
    return data


async def read_u8(reader: asyncio.StreamReader) -> int:
    """Read a single unsigned byte (big-endian)."""
    return (await _read_exact(reader, 1))[0]


async def read_u16(reader: asyncio.StreamReader) -> int:
    """Read an unsigned 16-bit big-endian integer."""
    return int.from_bytes(await _read_exact(reader, 2), byteorder="big", signed=False)


async def read_u32(reader: asyncio.StreamReader) -> int:
    """Read an unsigned 32-bit big-endian integer."""
    return int.from_bytes(await _read_exact(reader, 4), byteorder="big", signed=False)


async def read_str(reader: asyncio.StreamReader) -> str:
    """Read a one-byte length-prefixed ASCII string.

    Raises ProtocolError on EOF, invalid ASCII, or empty input.
    """
    length = await read_u8(reader)
    if length == 0:
        raise ProtocolError("empty string is not allowed")
    raw = await _read_exact(reader, length)
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError as exc:
        raise ProtocolError("non-ASCII string on the wire") from exc


def encode_str(value: str) -> bytes:
    """Encode a string as a one-byte length-prefixed ASCII payload.

    Raises ProtocolError if empty, non-ASCII, or longer than 255 bytes.
    """
    if not isinstance(value, str):
        raise ProtocolError("string value must be a str")
    if len(value) == 0:
        raise ProtocolError("cannot encode an empty string")
    if len(value) > _U8_MAX:
        raise ProtocolError("string too long for the one-byte length prefix")
    try:
        raw = value.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ProtocolError("string contains non-ASCII characters") from exc
    if len(raw) > _U8_MAX:
        raise ProtocolError("string too long for the one-byte length prefix")
    return bytes((len(raw),)) + raw


def encode_error(message: str) -> bytes:
    """Encode an Error message: 0x10, length, message."""
    return bytes((ERROR,)) + encode_str(message)


def encode_heartbeat() -> bytes:
    """Encode a heartbeat response: exactly one byte, 0x41, no payload."""
    return bytes((HEARTBEAT,))


class _Ticket:
    """Minimal internal view of a ticket for encoding."""

    __slots__ = ("plate", "road", "mile1", "timestamp1", "mile2", "timestamp2", "speed")

    def __init__(
        self,
        plate: str,
        road: int,
        mile1: int,
        timestamp1: int,
        mile2: int,
        timestamp2: int,
        speed: int,
    ) -> None:
        self.plate = plate
        self.road = road
        self.mile1 = mile1
        self.timestamp1 = timestamp1
        self.mile2 = mile2
        self.timestamp2 = timestamp2
        self.speed = speed


def _u32(value: int, field: str) -> int:
    if not isinstance(value, int):
        raise ProtocolError(f"{field} must be an integer")
    if value < 0 or value > _U32_MAX:
        raise ProtocolError(f"{field} out of 32-bit unsigned range")
    return value


def _u16(value: int, field: str) -> int:
    if not isinstance(value, int):
        raise ProtocolError(f"{field} must be an integer")
    if value < 0 or value > _U16_MAX:
        raise ProtocolError(f"{field} out of 16-bit unsigned range")
    return value


def encode_ticket(ticket: typing.Any) -> bytes:
    """Encode a Ticket message from an object exposing plate, road, mile1,
    timestamp1, mile2, timestamp2, and speed.

    Emits exactly the public Ticket wire layout:

        0x21 | plate (len-prefixed) | road u16 | mile1 u16 | timestamp1 u32
             | mile2 u16 | timestamp2 u32 | speed u16

    Validates wire ranges for every numeric field and the plate string.
    """
    plate = encode_str(getattr(ticket, "plate"))
    road = _u16(getattr(ticket, "road"), "road")
    mile1 = _u16(getattr(ticket, "mile1"), "mile1")
    timestamp1 = _u32(getattr(ticket, "timestamp1"), "timestamp1")
    mile2 = _u16(getattr(ticket, "mile2"), "mile2")
    timestamp2 = _u32(getattr(ticket, "timestamp2"), "timestamp2")
    speed = _u16(getattr(ticket, "speed"), "speed")

    return (
        bytes((TICKET,))
        + plate
        + road.to_bytes(2, "big")
        + mile1.to_bytes(2, "big")
        + timestamp1.to_bytes(4, "big")
        + mile2.to_bytes(2, "big")
        + timestamp2.to_bytes(4, "big")
        + speed.to_bytes(2, "big")
    )
