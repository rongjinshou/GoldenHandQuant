"""Per-connection lifecycle for the speed daemon server.

This module owns the socket protocol loop for a single client connection and
the UNIDENTIFIED / CAMERA / DISPATCHER / CLOSED role state machine. It uses
:mod:`codec` for incremental wire decoding and encoding, :mod:`detector` for
ticketing camera observations, and :mod:`dispatcher` for routing tickets to the
registered dispatchers responsible for their road. Only the standard library is
used.
"""

from __future__ import annotations

import threading
from typing import Optional

from . import codec
from .detector import SpeedDetector
from .dispatcher import DispatcherRegistry


# Heartbeat interval in deciseconds used when a client requests heartbeats but
# supplies no interval (the codec's WantHeartbeat message carries no payload).
DEFAULT_HEARTBEAT_INTERVAL_DS = 10

# One decisecond == 100 milliseconds.
MS_PER_DS = 100

# Receive buffer size used by the socket read loop.
_RECV_SIZE = 4096


class Session:
    """Owns the lifecycle of one client connection.

    A connection is created in the UNIDENTIFIED role and moves to CAMERA or
    DISPATCHER on its first (and only) identification message, or to CLOSED on
    error, EOF or shutdown. The connection object itself is used as the stable
    token handed to the dispatcher registry.
    """

    ROLE_UNIDENTIFIED = "UNIDENTIFIED"
    ROLE_CAMERA = "CAMERA"
    ROLE_DISPATCHER = "DISPATCHER"
    ROLE_CLOSED = "CLOSED"

    def __init__(
        self,
        sock,
        detector: SpeedDetector,
        registry: DispatcherRegistry,
        heartbeat_interval_ds: int = DEFAULT_HEARTBEAT_INTERVAL_DS,
    ) -> None:
        self._sock = sock
        self._detector = detector
        self._registry = registry
        self._heartbeat_interval_ds = heartbeat_interval_ds

        self._buf = bytearray()
        self._role = self.ROLE_UNIDENTIFIED
        self._identified = False
        self._want_heartbeat = False
        self._closed = False
        self._conn_token = self  # stable token for the dispatcher registry.

        self._write_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._heartbeat_stop = threading.Event()
        self._heartbeat_thread: Optional[threading.Thread] = None

        # Camera identity, populated by the identification message.
        self._road: Optional[int] = None
        self._mile: Optional[int] = None
        self._limit: Optional[int] = None

    # --- Read loop ----------------------------------------------------------

    def serve(self) -> None:
        """Run the connection read loop until EOF or a fatal error."""
        try:
            while not self._closed:
                try:
                    chunk = self._sock.recv(_RECV_SIZE)
                except (ConnectionError, OSError):
                    break
                if not chunk:
                    # EOF from the peer.
                    break
                self._buf.extend(chunk)
                self._process_buffer()
                if self._closed:
                    break
        except Exception:
            pass
        finally:
            self.close()

    def _process_buffer(self) -> None:
        """Decode and dispatch as many complete messages as are buffered."""
        while not self._closed:
            try:
                messages = codec.decode_stream(self._buf)
            except codec.IllegalMessage:
                self._send_error_and_close("illegal message")
                return
            if not messages:
                # Incomplete trailing message left in the buffer for next read.
                return
            for type_id, payload in messages:
                self._handle_message(type_id, payload)
                if self._closed:
                    return

    # --- Message dispatch ---------------------------------------------------

    def _handle_message(self, type_id: int, payload) -> None:
        if self._role == self.ROLE_CLOSED:
            return
        if type_id == codec.IAM_CAMERA:
            self._handle_iam_camera(payload)
        elif type_id == codec.IAM_DISPATCHER:
            self._handle_iam_dispatcher(payload)
        elif type_id == codec.PLATE:
            self._handle_plate(payload)
        elif type_id == codec.WANT_HEARTBEAT:
            self._handle_want_heartbeat()
        else:
            self._send_error_and_close("unknown message type")

    def _handle_iam_camera(self, payload) -> None:
        if self._identified:
            self._send_error_and_close("already identified")
            return
        road, mile, limit = payload
        self._identified = True
        self._role = self.ROLE_CAMERA
        self._road, self._mile, self._limit = road, mile, limit

    def _handle_iam_dispatcher(self, payload) -> None:
        if self._identified:
            self._send_error_and_close("already identified")
            return
        road_ids = list(payload)
        self._identified = True
        self._role = self.ROLE_DISPATCHER
        self._registry.register(self._conn_token, road_ids, self._ticket_writer)

    def _handle_plate(self, payload) -> None:
        if self._role != self.ROLE_CAMERA:
            self._send_error_and_close("only cameras may send plate")
            return
        plate_bytes, timestamp = payload
        plate = plate_bytes.decode("ascii", errors="replace")
        tickets = self._detector.add_observation(
            plate, self._road, self._mile, timestamp, self._limit
        )
        for ticket in tickets:
            self._registry.route(ticket.road, ticket)

    def _handle_want_heartbeat(self) -> None:
        if self._want_heartbeat:
            self._send_error_and_close("duplicate want_heartbeat")
            return
        self._want_heartbeat = True
        self._start_heartbeat()

    # --- Ticket delivery (dispatcher writer callback) ----------------------

    def _ticket_writer(self, ticket) -> None:
        """Encode and send a Ticket to this dispatcher connection."""
        encoded = codec.encode_ticket(
            ticket.plate.encode("ascii"),
            ticket.road,
            ticket.start_mile,
            ticket.start_ts,
            ticket.end_mile,
            ticket.end_ts,
            ticket.speed_hundredths,
        )
        self._send(encoded)

    # --- Writing ------------------------------------------------------------

    def _send(self, data: bytes) -> None:
        """Write *data* to the socket, serialising concurrent writers."""
        with self._write_lock:
            if self._closed:
                return
            try:
                self._sock.sendall(data)
            except (ConnectionError, OSError):
                self._closed = True

    def _send_error_and_close(self, text: str) -> None:
        """Send an Error message, then close the connection immediately."""
        try:
            self._send(codec.encode_error(text))
        except Exception:
            pass
        self.close()

    # --- Heartbeat ----------------------------------------------------------

    def _start_heartbeat(self) -> None:
        if self._heartbeat_thread is not None:
            return
        self._heartbeat_stop.clear()
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            name="speed-daemon-heartbeat",
            daemon=True,
        )
        self._heartbeat_thread.start()

    def _heartbeat_loop(self) -> None:
        interval_ms = self._heartbeat_interval_ds * MS_PER_DS
        try:
            while not self._heartbeat_stop.wait(interval_ms / 1000.0):
                if self._closed:
                    break
                self._send(codec.encode_heartbeat())
        except Exception:
            pass

    def _stop_heartbeat(self) -> None:
        self._heartbeat_stop.set()
        thread = self._heartbeat_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._heartbeat_thread = None

    # --- Shutdown -----------------------------------------------------------

    def close(self) -> None:
        """Close the connection, stop the heartbeat and clean up registration."""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True

        self._stop_heartbeat()

        if self._role == self.ROLE_DISPATCHER:
            try:
                self._registry.unregister(self._conn_token)
            except Exception:
                pass

        try:
            self._sock.close()
        except OSError:
            pass
