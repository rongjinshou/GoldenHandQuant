"""Speed Daemon TCP client session handling (R-002..R-009).

One TCP connection == one logical client.  A client may identify as a camera,
a dispatcher, or (optionally) request a heartbeat.  All outbound writes are
serialized under a single asyncio.Lock so heartbeat, ticket and error frames
never interleave on the wire.
"""

import asyncio

from .codec import (
    ProtocolError,
    encode_error,
    encode_heartbeat,
    encode_ticket,
    read_str,
    read_u8,
    read_u16,
    read_u32,
)

# Client -> server message type identifiers.
MSG_PLATE = 0x20
MSG_WANT_HEARTBEAT = 0x40
MSG_I_AM_CAMERA = 0x80
MSG_I_AM_DISPATCHER = 0x81

# Identification markers used to enforce the "identify at most once" rule.
_ID_CAMERA = "camera"
_ID_DISPATCHER = "dispatcher"


async def _write(writer, lock, data):
    """Serialize one write + drain under the shared lock."""
    async with lock:
        if writer.is_closing():
            return
        writer.write(data)
        await writer.drain()


async def _run_heartbeat(writer, lock, interval):
    """Periodically emit a Heartbeat frame while the session is alive."""
    delay = interval / 10.0
    while True:
        await asyncio.sleep(delay)
        await _write(writer, lock, encode_heartbeat())


async def _run_dispatcher_sender(writer, lock, queue):
    """Drain the dispatcher's queue and send each encoded ticket."""
    while True:
        ticket = await queue.get()
        try:
            await _write(writer, lock, encode_ticket(ticket))
        finally:
            queue.task_done()


async def _handle_dispatcher(reader, writer, lock, roads, dispatchers, cleanup):
    """Register a dispatcher and stream tickets for the requested roads."""
    queue = asyncio.Queue()
    dispatchers.register(roads, queue)
    sender = asyncio.create_task(_run_dispatcher_sender(writer, lock, queue))

    def dispose():
        dispatchers.unregister(queue)

    cleanup.append(dispose)
    cleanup.append(sender.cancel)


async def handle_session(reader, writer, detector, dispatchers):
    """Serve one client connection until EOF or a fatal protocol error."""
    lock = asyncio.Lock()

    # Per-connection mutable state.
    want_heartbeat = False
    identity = None
    camera = None  # (road, mile, limit) once identified as a camera.
    heartbeat_task = None
    cleanup = []  # zero-arg callables run on teardown.

    async def close_session():
        # Cancel any background producers first.
        for fn in reversed(cleanup):
            try:
                result = fn()
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                pass
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass

    async def fail(msg):
        """Send one nonempty Error and close immediately."""
        await _write(writer, lock, encode_error(msg))
        await close_session()

    try:
        while True:
            try:
                mtype = await read_u8(reader)
            except (ProtocolError, ConnectionError):
                break  # Normal EOF / peer closed.

            if mtype == MSG_WANT_HEARTBEAT:
                if want_heartbeat:
                    await fail("duplicate heartbeat request")
                    return
                want_heartbeat = True
                interval = await read_u32(reader)
                if interval > 0:
                    heartbeat_task = asyncio.create_task(
                        _run_heartbeat(writer, lock, interval)
                    )
                    cleanup.append(heartbeat_task.cancel)

            elif mtype == MSG_I_AM_CAMERA:
                if identity is not None:
                    await fail("already identified")
                    return
                road = await read_u16(reader)
                mile = await read_u16(reader)
                limit = await read_u16(reader)
                identity = _ID_CAMERA
                camera = (road, mile, limit)

            elif mtype == MSG_I_AM_DISPATCHER:
                if identity is not None:
                    await fail("already identified")
                    return
                count = await read_u8(reader)
                roads = [await read_u16(reader) for _ in range(count)]
                identity = _ID_DISPATCHER
                await _handle_dispatcher(
                    reader, writer, lock, roads, dispatchers, cleanup
                )

            elif mtype == MSG_PLATE:
                if identity != _ID_CAMERA or camera is None:
                    await fail("plate from non-camera")
                    return
                plate = await read_str(reader)
                timestamp = await read_u32(reader)
                road, mile, limit = camera
                for ticket in detector.record(plate, road, mile, limit, timestamp):
                    dispatchers.submit(ticket)

            else:
                await fail("unknown message type")
                return

    except (ProtocolError, asyncio.IncompleteReadError, ConnectionError, EOFError):
        # Truncated / malformed payload => fatal.
        await fail("protocol error")
    except Exception:
        await close_session()
    else:
        await close_session()
