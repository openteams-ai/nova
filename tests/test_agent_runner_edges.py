"""Edges of the agent runner: a remote agent told its answer is refused (what the hub said is kept), the agents a local
round leaves alone (one switched off), and the pictures of a scan its model is shown page by page, with the pages that
cannot be shown said, not left out. The clients are the hub's own or a small server on this machine; the models are
stand-ins."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import M, quiet
from nova import models
from nova.agents.runner import AgentRunner, HttpClient, Refused, Rejected, run_all_local
from test_scans import FAX, GRAY, RGB, scanned_pdf


# ------------------------------------------------------------------------------------------------ what the hub says
@pytest.fixture
def answering():
    """A server on this machine that answers each path with the status and the body the test set for it."""
    replies = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            status, body = replies.get(self.path, (500, b"not json"))
            self.send_response(status)
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST

        def log_message(self, *a):
            pass
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", replies
    httpd.shutdown()


def test_an_answer_the_hub_refuses_is_told_with_its_reasons_and_the_other_failures_are_told_as_they_are(answering):
    base, replies = answering
    client = HttpClient(base, "token", timeout=5)
    replies["/refused"] = (422, json.dumps({"error": "the answer has problems",
                                            "problems": ["Outcome is required", "Hours is a number"]}).encode())
    with pytest.raises(Rejected, match="the answer has problems") as exc:
        client._req("POST", "/refused", {})
    assert exc.value.problems == ["Outcome is required", "Hours is a number"]
    replies["/bare"] = (422, b"{}")
    with pytest.raises(Rejected, match="HTTP 422") as exc:
        client._req("POST", "/bare", {})
    assert exc.value.problems == []
    for code in (401, 403):
        replies["/no"] = (code, json.dumps({"error": "this agent is switched off"}).encode())
        with pytest.raises(Refused, match="switched off"):
            client._req("GET", "/no")
    replies["/down"] = (500, b"<html>oops</html>")
    with pytest.raises(models.ModelError, match=r"GET /down: HTTP 500"):
        client._req("GET", "/down")
    replies["/fine"] = (200, b'{"ok": true}')
    assert client._req("GET", "/fine") == {"ok": True}


# ------------------------------------------------------------------------------------------------ a local round
def test_an_agent_that_is_switched_off_is_left_alone_by_a_round_of_the_others(hub):
    agent = "intake-agent"
    acted = lambda who: hub.db.events.count({"actor": who, "action": "item.claimed"})  # noqa: E731
    hub.set_status(M(hub, hub.member(agent)["sponsor"]), agent, "disabled", "off for the round")
    assert run_all_local(hub, log=quiet) > 0  # the others worked
    assert acted(agent) == 0 and sum(acted(m["id"]) for m in hub.members("agent")) > 0
    hub.set_status(M(hub, "rana"), agent, "active")
    run_all_local(hub, log=quiet)
    assert acted(agent) > 0  # switched on, it took its work


# ------------------------------------------------------------------------------------------------ a scan's pictures
class Files:
    """A client that gives a file's bytes (as the agent may read them), or refuses."""

    def __init__(self, data=None):
        self.data, self.asked = data, []

    def file(self, ref, blob):
        self.asked.append((ref, blob))
        if self.data is None:
            raise Refused("this agent may not read that file")
        return self.data


def _scan(pages=3):
    return {"file:file": {"ref": "Document/1", "field": "file", "blob": "b1", "name": "scan.pdf",
                          "contentType": "application/pdf", "size": 9000, "pages": pages}}


def _runner(data, logged):
    return AgentRunner(Files(data), models.ModelGateway(None), logged.append)


READS = {"id": "documents-agent", "profile": {"model": "ollama/qwen3.5:4b", "reading_model": "ollama/glm-ocr"}}


def test_each_page_of_a_scan_is_a_picture_of_its_own_and_a_page_that_cannot_be_shown_is_said(hub):
    logged = []
    runner = _runner(scanned_pdf([GRAY, FAX, RGB]), logged)
    got = runner._pictures(READS, {"context": _scan()})
    assert [(p["name"], p.get("page"), p["of"]) for p in got] == [  # the pages shown, then the one that is not
        ("scan.pdf, page 1", 1, "file:file"), ("scan.pdf, page 3", 3, "file:file"), ("scan.pdf, page 2", 2, "file:file")]
    assert [("data" in p) for p in got] == [True, True, False]
    assert all(p["size"] == len(p["data"]) for p in got if "data" in p)
    assert got[0]["data"][:8] == b"\x89PNG\r\n\x1a\n"
    assert runner.client.asked == [("Document/1", "b1")]
    assert len(logged) == 1 and "scan.pdf: page(s) 2 cannot be shown from here" in logged[0]


def test_a_scan_the_agent_cannot_read_is_one_picture_it_is_told_it_is_not_shown(hub):
    logged = []
    for me, data in ((READS, None), ({"id": "a", "profile": {"model": "ollama/qwen3.5:4b"}}, scanned_pdf([GRAY]))):
        runner = _runner(data, logged)
        got = runner._pictures(me, {"context": _scan(1)})
        assert [(p["name"], "page" in p, "data" in p) for p in got] == [("scan.pdf, page ?", False, False)]
        assert bool(runner.client.asked) is (me is READS)  # one that sees nothing does not even fetch it
    assert logged == [f"[documents-agent] could not read scan.pdf: this agent may not read that file"]
    # a file that is a picture is one picture, with its bytes when they were fetched
    snap = {"file:file": {**_scan()["file:file"], "pages": None, "picture": "image/jpeg", "name": "t4.jpg"}}
    one = _runner(b"jpeg bytes", logged)._pictures(READS, {"context": snap})
    assert [(p["name"], p["contentType"], p["data"]) for p in one] == [("t4.jpg", "image/jpeg", b"jpeg bytes")]


# ------------------------------------------------------------------------------------------ what a model's use says
def test_a_use_of_a_model_here_that_cannot_be_written_is_only_logged_and_one_off_the_premises_sends_the_work_to_people():
    from types import SimpleNamespace

    from nova.agents.runner import _Sent

    class Away:
        def model_used(self, iid, data):
            raise RuntimeError("the hub is away")
    said = []
    runner = SimpleNamespace(client=Away(), log=said.append)
    here = _Sent(runner, {"id": "bot"}, "i1")
    here({"spec": "ollama/x", "local": True})
    assert here.lost is None and "could not write what ollama/x was sent" in said[0]   # nothing left the premises
    off = _Sent(runner, {"id": "bot"}, "i1")
    off({"spec": "anthropic/x", "provider": "Anthropic"})
    assert off.lost == "the hub is away"                                               # that goes to people


def test_a_long_refused_answer_goes_back_whole_when_the_window_has_room_and_says_where_it_was_cut():
    """Undo: always cut it at 8,000 characters and a model is told to keep drawings it is not shown."""
    import json
    import types

    from nova.agents.runner import ANSWER_EXTRA, WAS_CHARS, AgentRunner
    ans = {"words": "x" * 20_000}
    text = json.dumps(ans)

    def was(room):
        gateway = types.SimpleNamespace(prompt_size=lambda me, ctx, org, pictures: (1000, room))
        return AgentRunner(None, gateway, lambda *a: None)._answer_was({"id": "a"}, {}, ans, [])
    assert was(1_000_000) == text
    kept = 1000 + ANSWER_EXTRA + 12_000
    assert was(kept) == text[:12_000] + f" (cut: the first 12000 of {len(text)} characters)"
    assert was(0).startswith(text[:WAS_CHARS] + " (cut: the first 8000 of ")
