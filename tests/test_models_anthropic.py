"""The Anthropic backend against a fake Messages API on this machine: what is sent, and how a streamed answer is put
back together. Nothing reaches Anthropic."""
import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from nova import models

ANSWER = '{"answer": {"type": "T4"}, "escalate": false, "reason": "read the slip"}'


def events(text=ANSWER, *, thinking="", stop="end_turn", model="claude-opus-5-5-20261101", tool=None):
    """A streamed message as the API sends it: thinking (if any), the text in pieces, a tool call (if any)."""
    out = [{"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant",
                                                 "model": model, "content": [], "stop_reason": None,
                                                 "usage": {"input_tokens": 1200, "output_tokens": 1,
                                                           "cache_read_input_tokens": 900}}},
           {"type": "ping"}]
    n = 0
    if thinking:
        out += [{"type": "content_block_start", "index": n, "content_block": {"type": "thinking", "thinking": ""}},
                *({"type": "content_block_delta", "index": n,
                   "delta": {"type": "thinking_delta", "thinking": thinking[i:i + 40]}}
                  for i in range(0, len(thinking), 40)),
                {"type": "content_block_delta", "index": n, "delta": {"type": "signature_delta", "signature": "sig"}},
                {"type": "content_block_stop", "index": n}]
        n += 1
    if text:
        out += [{"type": "content_block_start", "index": n, "content_block": {"type": "text", "text": ""}},
                *({"type": "content_block_delta", "index": n, "delta": {"type": "text_delta", "text": text[i:i + 7]}}
                  for i in range(0, len(text), 7)),
                {"type": "content_block_stop", "index": n}]
        n += 1
    if tool:
        args = json.dumps(tool["input"])
        out += [{"type": "content_block_start", "index": n,
                 "content_block": {"type": "tool_use", "id": tool["id"], "name": tool["name"], "input": {}}},
                *({"type": "content_block_delta", "index": n,
                   "delta": {"type": "input_json_delta", "partial_json": args[i:i + 5]}} for i in range(0, len(args), 5)),
                {"type": "content_block_stop", "index": n}]
    return out + [{"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
                   "usage": {"output_tokens": 345}},
                  {"type": "message_stop"}]


@pytest.fixture
def api():
    """A Messages API on 127.0.0.1: ``api.said`` is what the next call streams back (a list of events), or
    ``(status, body)`` for an error; ``api.sent`` holds each request as ``(path, headers, body)``."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            api.sent.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
            said = api.next.pop(0) if api.next else api.said
            if isinstance(said, tuple):
                self.send_response(said[0])
                self.send_header("Content-Type", "application/json")
                for k, v in (said[2] if len(said) > 2 else {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(json.dumps(said[1]).encode())
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            try:
                for ev in said:
                    self.wfile.write(f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n".encode())
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass  # the client stopped reading (a loop in the thinking): the call is over

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    class Api:
        sent: list = []
        next: list = []   # what each coming call is answered, before ``said``
        said = events()
        url = f"http://127.0.0.1:{server.server_address[1]}"

        def claude(self, **kw):
            return models.Anthropic(api_key="test-key", base_url=self.url, **kw)

    api = Api()
    api.sent, api.next = [], []
    yield api
    server.shutdown()
    server.server_close()


def test_a_step_streams_and_its_answer_says_who_served_it_and_what_it_used(api, monkeypatch):
    monkeypatch.delenv("NOVA_MODEL_EFFORT", raising=False)
    api.said = events(thinking="The slip is a T4 for 2025, issued to the client.")
    seen = []
    thinking = models.Thinking(lambda t: seen.append(t.text))
    out = api.claude()("claude-opus-5-5", "sys", "prompt", {"type": "object"}, {}, thinking=thinking)
    assert out["answer"] == {"type": "T4"} and out["escalate"] is False and out["reason"] == "read the slip"
    assert out["served_by"] == "claude-opus-5-5-20261101"
    assert out["usage"] == {"input_tokens": 1200, "output_tokens": 345, "cache_read_input_tokens": 900}
    assert thinking.text == "The slip is a T4 for 2025, issued to the client." and len(seen) == 2
    path, headers, body = api.sent[0]
    assert path == "/v1/messages" and headers["x-api-key"] == "test-key"
    assert headers["anthropic-version"] == models.ANTHROPIC_VERSION and "anthropic-beta" not in headers
    assert headers["accept"] == "text/event-stream" and body["stream"] is True
    assert body["system"] == [{"type": "text", "text": "sys", "cache_control": {"type": "ephemeral"}}]
    assert body["output_config"] == {"effort": "medium",
                                     "format": {"type": "json_schema", "schema": {"type": "object"}}}
    assert body["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert body["max_tokens"] == models.ANSWER_TOKENS
    assert not {"fallbacks", "temperature", "top_p", "top_k"} & set(body)


def test_each_model_is_asked_for_its_own_effort_and_thinking_is_never_turned_off(api, monkeypatch):
    monkeypatch.delenv("NOVA_MODEL_EFFORT", raising=False)
    for model in ("claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2", "claude-some-older-model"):
        api.claude()(model, "sys", "prompt", {"type": "object"}, {})
    bodies = [b for _, _, b in api.sent]
    assert [b["output_config"]["effort"] for b in bodies] == ["high", "medium", "high", "medium"]
    assert [b.get("thinking") for b in bodies] == [{"type": "adaptive", "display": "summarized"}] * 3 + [None]
    monkeypatch.setenv("NOVA_MODEL_EFFORT", "low")
    api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})
    api.claude().chat("claude-sonnet-5-5", "sys", [{"role": "user", "text": "hi"}], [], {})
    assert [b["output_config"]["effort"] for _, _, b in api.sent[-2:]] == ["low", "low"]
    assert all((b.get("thinking") or {}).get("type") != "disabled" for _, _, b in api.sent)


def test_claude_is_sent_words_alone_and_never_a_file(api):
    """A document is read on the premises: Claude is sent the prompt as words, and a call that would send it a file
    or a picture is refused before anything is sent."""
    api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})
    assert api.sent[0][2]["messages"][0]["content"] == [{"type": "text", "text": "prompt"}]
    assert models.Anthropic.takes == frozenset() and not hasattr(models.Anthropic, "read")
    pdf = {"name": "T4-2025.pdf", "contentType": "application/pdf", "data": b"%PDF-1.7\n..."}
    with pytest.raises(models.NotAllowed, match="not sent off the premises"):
        api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {}, pictures=[pdf])
    assert len(api.sent) == 1


def test_a_refusal_escalates_to_people_and_a_cut_off_answer_is_an_error(api):
    api.said = events("", stop="refusal")
    out = api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})
    assert out["escalate"] is True and out["answer"] == {} and out["served_by"] == "claude-opus-5-5-20261101"
    api.said = events('{"answer": {"type": "T', stop="max_tokens")
    with pytest.raises(models.OutOfRoom, match="ran out of tokens"):
        api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})


OVERLOADED = {"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}


@pytest.fixture
def waits(monkeypatch):
    """The seconds waited between tries, with no waiting."""
    got = []
    monkeypatch.setattr(models, "pause", got.append)
    return got


@pytest.mark.parametrize("trouble", [(529, OVERLOADED), (429, OVERLOADED), (500, OVERLOADED), (503, OVERLOADED),
                                     events(thinking="It is a T5, I")[:4] + [OVERLOADED],   # an error once it had begun
                                     events(thinking="It is a T5, I")[:4]])                 # and a connection that just ended
def test_a_call_the_service_could_not_answer_is_made_again_and_its_thinking_starts_anew(api, waits, trouble):
    """A long piece of work makes hundreds of calls: one that meets a busy moment waits and asks again, the same words, and
    the answer is as if nothing had happened."""
    api.next, api.said = [trouble, trouble], events(thinking="The slip is a T4.")
    thinking = models.Thinking()
    out = api.claude()("claude-opus-5-5", "sys", "prompt", {"type": "object"}, {}, thinking=thinking)
    assert out["answer"] == {"type": "T4"} and thinking.text == "The slip is a T4."
    assert waits == [2, 5] and len(api.sent) == 3 and api.sent[0][2] == api.sent[1][2] == api.sent[2][2]


def test_the_wait_the_service_asks_for_is_kept_to_within_a_limit(api, waits):
    api.next = [(429, OVERLOADED, {"Retry-After": "45"}), (429, OVERLOADED, {"Retry-After": "86400"}),
                (429, OVERLOADED, {"Retry-After": "Wed, 23 Dec 2026 22:00:00 GMT"})]
    assert api.claude()("claude-opus-5-5", "sys", "prompt", {"type": "object"}, {})["answer"] == {"type": "T4"}
    assert waits == [45, models.LONGEST_WAIT, 15]


def test_a_service_that_stays_busy_or_out_of_reach_is_a_model_error_in_the_end(api, waits):
    api.said = events()[:3] + [OVERLOADED]
    with pytest.raises(models.ModelError, match="overloaded_error: Overloaded.*asked 10 times"):
        api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})
    assert waits == list(models.WAITS) and len(api.sent) == 10
    away = models.Anthropic(api_key="k", base_url="http://127.0.0.1:9")   # nothing listens there
    with pytest.raises(models.ModelError, match="cannot reach"):
        away("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})
    assert waits == [*models.WAITS, *models.WAITS]


def test_a_refused_request_is_a_model_error_at_once(api, waits):
    api.said = (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "bad schema"}})
    with pytest.raises(models.ModelError, match="answered 400.*bad schema"):
        api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})
    api.said = events()[:3] + [{"type": "error", "error": {"type": "invalid_request_error", "message": "too long"}}]
    with pytest.raises(models.ModelError, match="too long"):
        api.claude()("claude-sonnet-5-5", "sys", "prompt", {"type": "object"}, {})
    assert len(api.sent) == 2 and not waits


def test_a_tool_using_turn_puts_a_streamed_tool_call_back_together(api):
    api.said = events("Let me look that up.", tool={"id": "toolu_1", "name": "find_record",
                                                    "input": {"type": "Client", "q": "Mei Chen"}}, stop="tool_use")
    out = api.claude().chat("claude-opus-5-5", "sys", [{"role": "user", "text": "Who is TW-0004?"}],
                            [{"name": "find_record", "description": "Find a record", "schema": {"type": "object"}}], {})
    assert out["text"] == "Let me look that up."
    assert out["calls"] == [{"id": "toolu_1", "name": "find_record", "args": {"type": "Client", "q": "Mei Chen"}}]
    assert out["served_by"] == "claude-opus-5-5-20261101" and out["usage"]["output_tokens"] == 345
    body = api.sent[0][2]
    assert body["tools"][0] == {"name": "find_record", "description": "Find a record",
                                "input_schema": {"type": "object"}}
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"} and "format" not in body["output_config"]


def test_thinking_that_loops_stops_the_stream(api):
    api.said = events(thinking="Box 14 is employment income, so I check box 14 again. " * 400)
    with pytest.raises(models.Looped):
        api.claude()("claude-opus-5-5", "sys", "prompt", {"type": "object"}, {}, thinking=models.Thinking())


def test_a_tool_using_answer_on_claude_has_the_room_a_step_s_answer_has(monkeypatch):
    """A long final page given as a tool-using turn's answer, with its thinking, fits: the turn asks for as many tokens as a step
    does (sent streamed, as every call is). Nothing is sent anywhere: the call is caught before it would be."""
    sent = []
    monkeypatch.setattr(models.Anthropic, "_message", lambda self, body, thinking=None: sent.append(body) or {
        "content": [{"type": "text", "text": "Done."}], "stop_reason": "end_turn", "model": "claude-opus-5-5"})
    out = models.Anthropic(api_key="test-key", base_url="http://127.0.0.1:9").chat(
        "claude-opus-5-5", "sys", [{"role": "user", "text": "Write the plan."}], [], {})
    assert out["text"] == "Done." and sent[0]["max_tokens"] == models.ANSWER_TOKENS == 64000


def test_the_answer_s_schema_is_sent_in_the_form_claude_takes(api, monkeypatch):
    """A field the model may leave empty, among reference values, is ``anyOf`` its values and null: the walk's step
    was refused (400 Invalid schema) with a nullable enum."""
    from nova import fields
    monkeypatch.delenv("NOVA_MODEL_EFFORT", raising=False)
    spec = [{"name": "component", "label": "Component", "type": "choice", "choices_from": "components"}]
    schema = models.envelope(fields.json_schema(spec, {"components": ["API", "Web"]}))
    api.claude()("claude-haiku-5-5", "sys", "prompt", schema, {})
    sent = api.sent[-1][2]["output_config"]["format"]["schema"]
    assert sent["properties"]["answer"]["properties"]["component"] == {
        "anyOf": [{"type": "string", "enum": ["API", "Web"]}, {"type": "null"}]}
    assert schema["properties"]["answer"]["properties"]["component"]["type"] == ["string", "null"]  # not changed
