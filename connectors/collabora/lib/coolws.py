"""A minimal websocket client (RFC 6455, text and binary frames, client side) for Collabora's own socket, stdlib only.

Used by ``coedit.py`` to join a document as one more view and speak the editor's protocol (``coolclient``, ``load``,
``uno``, ``save``). It is a client only: no extensions, no compression, one frame at a time. Every read has a deadline."""

from __future__ import annotations

import base64
import os
import select
import socket
import struct
import time
import urllib.parse


class Closed(ConnectionError):
    """The other side closed the socket (or it was closed here)."""


class Socket:
    def __init__(self, url: str, headers: dict | None = None, timeout: float = 10.0):
        u = urllib.parse.urlsplit(url)
        if u.scheme not in ("ws", "wss"):
            raise ValueError("a ws:// or wss:// address")
        if u.scheme == "wss":
            import ssl
            raw = socket.create_connection((u.hostname, u.port or 443), timeout=timeout)
            self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=u.hostname)
        else:
            self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        extra = "".join(f"{k}: {v}\r\n" for k, v in (headers or {}).items())
        self.sock.sendall((f"GET {path} HTTP/1.1\r\nHost: {u.netloc}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n{extra}\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise Closed("closed during the handshake")
            buf += chunk
        head, _, self.buf = buf.partition(b"\r\n\r\n")
        self._msg, self._kind = b"", 1
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise Closed(head.split(b"\r\n")[0].decode(errors="replace"))

    def _send_frame(self, op: int, raw: bytes) -> None:
        mask = os.urandom(4)
        n = len(raw)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                                     if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(raw)))

    def send(self, data: str | bytes) -> None:
        self._send_frame(1 if isinstance(data, str) else 2, data.encode() if isinstance(data, str) else data)

    def _frame(self) -> tuple[int, bool, bytes] | None:
        """One whole frame (opcode, final, payload) taken from the bytes read so far, or None while it is not all here."""
        buf = self.buf
        if len(buf) < 2:
            return None
        n, at = buf[1] & 0x7F, 2
        if n == 126:
            if len(buf) < 4:
                return None
            n, at = struct.unpack(">H", buf[2:4])[0], 4
        elif n == 127:
            if len(buf) < 10:
                return None
            n, at = struct.unpack(">Q", buf[2:10])[0], 10
        if len(buf) < at + n:
            return None
        self.buf = buf[at + n:]
        return buf[0] & 0x0F, bool(buf[0] & 0x80), buf[at:at + n]

    def recv(self, timeout: float) -> str | bytes | None:
        """The next message (text as ``str``, binary as ``bytes``); None when none came in ``timeout`` seconds."""
        end = time.monotonic() + max(timeout, 0)
        while True:
            frame = self._frame()
            if frame is None:
                left = end - time.monotonic()
                try:
                    if left < 0 or not select.select([self.sock], [], [], left)[0]:
                        return None
                    chunk = self.sock.recv(1 << 16)
                except (OSError, ValueError) as exc:
                    raise Closed(str(exc)) from exc
                if not chunk:
                    raise Closed("closed")
                self.buf += chunk
                continue
            op, final, data = frame
            if op == 8:
                raise Closed("closed by the other side")
            if op == 9:
                self._send_frame(10, data)
                continue
            if op in (1, 2):
                self._kind = op
            self._msg += data
            if final:
                msg, self._msg = self._msg, b""
                return msg.decode(errors="replace") if self._kind == 1 else msg

    def close(self) -> None:
        try:
            self._send_frame(8, b"")
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
