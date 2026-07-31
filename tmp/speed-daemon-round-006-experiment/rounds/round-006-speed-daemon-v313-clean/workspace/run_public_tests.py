#!/usr/bin/env python3
"""Local public smoke checks derived from the Protohackers Speed Daemon spec."""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import sys
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def u16(value: int) -> bytes:
    return struct.pack(">H", value)


def u32(value: int) -> bytes:
    return struct.pack(">I", value)


def wire_str(value: str) -> bytes:
    raw = value.encode("ascii")
    return bytes([len(raw)]) + raw


def camera(road: int, mile: int, limit: int) -> bytes:
    return b"\x80" + u16(road) + u16(mile) + u16(limit)


def dispatcher(*roads: int) -> bytes:
    return b"\x81" + bytes([len(roads)]) + b"".join(u16(road) for road in roads)


def plate(value: str, timestamp: int) -> bytes:
    return b"\x20" + wire_str(value) + u32(timestamp)


def recv_exact(sock: socket.socket, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining:
        chunk = sock.recv(remaining)
        if not chunk:
            raise AssertionError(f"connection closed with {remaining} bytes missing")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def recv_ticket(sock: socket.socket) -> dict[str, int | str]:
    if recv_exact(sock, 1) != b"\x21":
        raise AssertionError("expected Ticket message")
    length = recv_exact(sock, 1)[0]
    value = recv_exact(sock, length).decode("ascii")
    road, mile1 = struct.unpack(">HH", recv_exact(sock, 4))
    timestamp1 = struct.unpack(">I", recv_exact(sock, 4))[0]
    mile2 = struct.unpack(">H", recv_exact(sock, 2))[0]
    timestamp2 = struct.unpack(">I", recv_exact(sock, 4))[0]
    speed = struct.unpack(">H", recv_exact(sock, 2))[0]
    return {
        "plate": value,
        "road": road,
        "mile1": mile1,
        "timestamp1": timestamp1,
        "mile2": mile2,
        "timestamp2": timestamp2,
        "speed": speed,
    }


class SpeedDaemonPublicTests(unittest.TestCase):
    process: subprocess.Popen[str]
    port: int

    @classmethod
    def setUpClass(cls) -> None:
        # R-SD-010, R-SD-011: deterministic local launch contract.
        reservation = socket.socket()
        reservation.bind(("127.0.0.1", 0))
        cls.port = reservation.getsockname()[1]
        reservation.close()
        env = os.environ.copy()
        source = str(ROOT / "src")
        env["PYTHONPATH"] = source + os.pathsep + env.get("PYTHONPATH", "")
        cls.process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "speed_daemon",
                "--host",
                "127.0.0.1",
                "--port",
                str(cls.port),
            ],
            cwd=ROOT,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        deadline = time.monotonic() + 6.0
        while time.monotonic() < deadline:
            if cls.process.poll() is not None:
                stdout, stderr = cls.process.communicate(timeout=1)
                raise AssertionError(
                    f"server exited {cls.process.returncode}\nstdout:\n{stdout}\nstderr:\n{stderr}"
                )
            try:
                probe = socket.create_connection(("127.0.0.1", cls.port), timeout=0.2)
            except OSError:
                time.sleep(0.05)
            else:
                probe.close()
                return
        cls.process.terminate()
        raise AssertionError("server did not accept TCP connections within 6 seconds")

    @classmethod
    def tearDownClass(cls) -> None:
        if not hasattr(cls, "process") or cls.process.poll() is not None:
            return
        cls.process.terminate()
        try:
            cls.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            cls.process.kill()
            cls.process.wait(timeout=3)

    def connect(self, timeout: float = 2.0) -> socket.socket:
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=timeout)
        sock.settimeout(timeout)
        self.addCleanup(sock.close)
        return sock

    def test_heartbeat_and_duplicate_request_error(self) -> None:
        # R-SD-002, R-SD-003, R-SD-004: concatenation, scheduling, error close.
        sock = self.connect()
        sock.sendall(b"\x40" + u32(1))
        self.assertEqual(recv_exact(sock, 1), b"\x41")
        sock.sendall(b"\x40" + u32(0))
        self.assertEqual(recv_exact(sock, 1), b"\x10")
        length = recv_exact(sock, 1)[0]
        self.assertTrue(recv_exact(sock, length))
        self.assertEqual(sock.recv(1), b"")

    def test_example_ticket(self) -> None:
        # R-SD-005, R-SD-006, R-SD-007: upstream example session.
        dispatch = self.connect()
        dispatch.sendall(dispatcher(123))
        first = self.connect()
        second = self.connect()
        first.sendall(camera(123, 8, 60) + plate("UN1X", 0))
        second.sendall(camera(123, 9, 60) + plate("UN1X", 45))
        self.assertEqual(
            recv_ticket(dispatch),
            {
                "plate": "UN1X",
                "road": 123,
                "mile1": 8,
                "timestamp1": 0,
                "mile2": 9,
                "timestamp2": 45,
                "speed": 8000,
            },
        )

    def test_store_until_dispatcher_and_fragmented_input(self) -> None:
        # R-SD-002, R-SD-007: fragmented reads and pending ticket delivery.
        first = self.connect()
        second = self.connect()
        payload1 = camera(124, 100, 60) + plate("WAIT1", 1000)
        for byte in payload1:
            first.sendall(bytes([byte]))
        second.sendall(camera(124, 110, 60) + plate("WAIT1", 1300))
        time.sleep(0.1)
        dispatch = self.connect()
        dispatch.sendall(dispatcher(124))
        ticket = recv_ticket(dispatch)
        self.assertEqual(ticket["plate"], "WAIT1")
        self.assertEqual(ticket["road"], 124)
        self.assertEqual(ticket["speed"], 12000)

    def test_out_of_order_observations_are_ordered_in_ticket(self) -> None:
        # R-SD-006, R-SD-008: receive order differs from timestamp order.
        dispatch = self.connect()
        dispatch.sendall(dispatcher(125))
        later = self.connect()
        earlier = self.connect()
        later.sendall(camera(125, 20, 60) + plate("ORDER1", 3300))
        earlier.sendall(camera(125, 10, 60) + plate("ORDER1", 3000))
        ticket = recv_ticket(dispatch)
        self.assertEqual(ticket["mile1"], 10)
        self.assertEqual(ticket["timestamp1"], 3000)
        self.assertEqual(ticket["mile2"], 20)
        self.assertEqual(ticket["timestamp2"], 3300)
        self.assertEqual(ticket["speed"], 12000)

    def test_plate_before_camera_is_error(self) -> None:
        # R-SD-003, R-SD-005: role-state violation.
        sock = self.connect()
        sock.sendall(plate("BAD1", 10))
        self.assertEqual(recv_exact(sock, 1), b"\x10")
        length = recv_exact(sock, 1)[0]
        self.assertTrue(recv_exact(sock, length))
        self.assertEqual(sock.recv(1), b"")


if __name__ == "__main__":
    unittest.main(verbosity=2)
