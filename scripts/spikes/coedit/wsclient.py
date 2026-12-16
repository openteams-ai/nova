"""A minimal stdlib websocket client (RFC 6455, text frames only), so the spike needs no new dependency. Used for both
Chrome's DevTools protocol and coolwsd's own socket."""
import base64
import json
import os
import socket
import struct
import urllib.parse


class WS:
    def __init__(self, url: str, headers: dict | None = None, timeout: float = 30.0):
        u = urllib.parse.urlsplit(url)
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
                raise ConnectionError("closed during handshake")
            buf += chunk
        head, _, self.buf = buf.partition(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n")[0]:
            raise ConnectionError(head.decode(errors="replace"))

    def _need(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(1 << 16)
            if not chunk:
                raise ConnectionError("closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send(self, data: str | bytes) -> None:
        raw = data.encode() if isinstance(data, str) else data
        op = 1 if isinstance(data, str) else 2
        mask = os.urandom(4)
        n = len(raw)
        head = bytes([0x80 | op]) + (bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack(">H", n)
                                     if n < 65536 else bytes([0x80 | 127]) + struct.pack(">Q", n))
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(raw)))

    def recv(self, timeout: float | None = None):
        """The next message: str (text) or bytes (binary); None on timeout."""
        if timeout is not None:
            self.sock.settimeout(timeout)
        try:
            msg, kind = b"", None
            while True:
                b0, b1 = self._need(2)
                op, n = b0 & 0x0F, b1 & 0x7F
                if n == 126:
                    n = struct.unpack(">H", self._need(2))[0]
                elif n == 127:
                    n = struct.unpack(">Q", self._need(8))[0]
                data = self._need(n)
                if op == 8:
                    raise ConnectionError("closed by peer")
                if op == 9:  # ping
                    self.send_pong(data)
                    continue
                if op in (1, 2):
                    kind = op
                msg += data
                if b0 & 0x80:
                    return msg.decode(errors="replace") if kind == 1 else msg
        except socket.timeout:
            return None

    def send_pong(self, data: bytes) -> None:
        mask = os.urandom(4)
        self.sock.sendall(bytes([0x8A, 0x80 | len(data)]) + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class CDP:
    """Chrome DevTools protocol over one websocket."""
    def __init__(self, ws_url: str):
        self.ws, self.n, self.events = WS(ws_url), 0, []

    def call(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 60.0):
        self.n += 1
        mid = self.n
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}, **({"sessionId": session} if session else {})}))
        while True:
            m = self.ws.recv(timeout)
            if m is None:
                raise TimeoutError(method)
            d = json.loads(m)
            if d.get("id") == mid:
                if "error" in d:
                    raise RuntimeError(f"{method}: {d['error']}")
                return d.get("result", {})
            self.events.append(d)

    def eval(self, js: str, session: str | None = None, await_promise: bool = True):
        r = self.call("Runtime.evaluate", {"expression": js, "awaitPromise": await_promise, "returnByValue": True}, session)
        if "exceptionDetails" in r:
            raise RuntimeError(str(r["exceptionDetails"])[:400])
        return r["result"].get("value")
