"""A stand-in Frames registry for the tests: a small MCP server on 127.0.0.1 with the two tools a registry reads with
(``list_frames``, ``get_frame``) and the two it writes with, which Nova must never call. It answers as the real one does: a list
line for each Frame's newest version, a Frame as Markdown with the hour it was put together, and server-sent events."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = "standin-frames-token-7f3a"


class Registry:
    def __init__(self, token: str = TOKEN):
        self.token, self.frames, self.latest, self.log = token, {}, {}, []
        self.sse, self.redirect_to, self.status, self.raw, self.looks, self.says = True, "", 0, {}, 0, ""
        me = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):
                pass

            def _reply(self, status, body=b"", ctype="application/json", extra=()):
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(body)))
                for k, v in extra:
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def do_DELETE(self):
                self._reply(200)

            def do_POST(self):
                msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                me.log.append({"method": msg.get("method"), "params": msg.get("params"), "auth": self.headers.get("Authorization"),
                               "path": self.path})
                if me.redirect_to:
                    return self._reply(307, extra=[("Location", me.redirect_to)])
                if me.status:
                    return self._reply(me.status, f"went wrong with {self.headers.get('Authorization')}".encode(), "text/plain")
                if me.token and self.headers.get("Authorization") != f"Bearer {me.token}":
                    return self._reply(401, b"bad token")
                if "id" not in msg:
                    return self._reply(202)
                if me.says:   # an error of the conversation itself, in words of its own
                    return self._reply(200, json.dumps({"jsonrpc": "2.0", "id": msg["id"], "error": {
                        "code": -32000, "message": f"{me.says} {self.headers.get('Authorization')}"}}).encode())
                extra = []
                if msg["method"] == "initialize":
                    result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "standin", "version": "1"}}
                    extra = [("Mcp-Session-Id", "s-1")]
                else:
                    result = me.answer(msg["params"]["name"], msg["params"].get("arguments") or {})
                body = json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result})
                if me.sse:
                    return self._reply(200, f"event: message\ndata: {body}\n\n".encode(), "text/event-stream", extra)
                self._reply(200, body.encode(), extra=extra)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.netloc = f"127.0.0.1:{self.srv.server_address[1]}"
        self.url = f"http://{self.netloc}/mcp"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def publish(self, name: str, version: str, body: str, description: str = "Invented for a test.", extends: str = "") -> None:
        self.frames[(name, version)] = (description, body, extends)
        self.latest[name] = version

    def unpublish(self, name: str) -> None:
        self.latest.pop(name, None)
        self.frames = {k: v for k, v in self.frames.items() if k[0] != name}

    def answer(self, tool: str, args: dict) -> dict:
        if tool in self.raw:   # what a test has it answer, whole
            return self.raw[tool]
        if tool == "list_frames":
            text = "".join(f"- {n}@{v}: {self.frames[(n, v)][0]}\n" for n, v in sorted(self.latest.items()))
            return {"content": [{"type": "text", "text": text or "No readable Frames in your organization."}]}
        got = self.frames.get((args.get("name"), args.get("version") or self.latest.get(args.get("name")))) if tool == "get_frame" else None
        if got is None:
            return {"content": [{"type": "text", "text": f"frame not found: {args.get('name')}"}], "isError": True}
        self.looks += 1   # each look is put together at another hour
        version = args.get("version") or self.latest[args["name"]]
        return {"content": [{"type": "text", "text":
                             f"# Frame: {args['name']}\n\n{got[0]}\n\n> Version: {version}\n"
                             + (f"> Inherits from: {got[2]}\n" if got[2] else "")
                             + f"> Resolved at: 2026-12-08T14:00:{self.looks % 60:02d}Z\n\n{got[1]}\n"}]}

    def calls(self) -> list[str]:
        """The tools asked for, in order."""
        return [x["params"]["name"] for x in self.log if x["method"] == "tools/call"]

    def stop(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
