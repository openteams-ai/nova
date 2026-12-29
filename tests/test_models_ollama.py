"""The on-premises model (Ollama): what is sent, and an empty answer is an error that says why, not a JSON error."""
import json

import pytest

from nova import models


def streamed(post):
    """An Ollama chat that answers in one piece: what ``post`` returns, streamed as one last chunk."""
    def stream(url, body, headers, timeout):
        yield {**post(url, body, headers, timeout), "done": True}
    return stream


def test_ollama_reads_the_whole_context_and_answers_without_thinking_first(monkeypatch):
    sent = {}

    def post(url, body, headers, timeout):
        sent.update(body)
        return {"message": {"content": '{"answer": {"category": "abnormal"}, "escalate": false, "reason": "flag H"}'}}

    monkeypatch.setattr(models, "_stream", streamed(post))
    monkeypatch.delenv("OLLAMA_NUM_CTX", raising=False)
    monkeypatch.delenv("OLLAMA_THINK", raising=False)
    out = models.Ollama(url="http://ollama.invalid")("gemma", "sys", "prompt", {"type": "object"}, {})
    assert out["answer"] == {"category": "abnormal"}
    assert sent["options"]["num_ctx"] == 65536 and sent["think"] is False
    assert sent["truncate"] is False and sent["shift"] is False  # a prompt too large is refused, never cut
    sent.clear()
    models.Ollama(url="http://ollama.invalid").chat("gemma", "sys", [{"role": "user", "text": "hi"}], [], {})
    assert sent["options"]["num_ctx"] == 65536  # a tool-using turn and a mention reply get the same window
    assert sent["truncate"] is False and sent["shift"] is False


def test_a_request_the_window_does_not_hold_is_an_error_that_says_so(monkeypatch):
    def refused(*a):
        raise models.ModelError('http://ollama.invalid/api/chat answered 400: {"error":"request (158210 tokens) '
                                'exceeds the available context size (65536 tokens), try increasing it"}')
        yield  # noqa: B901 - a stream that fails as it is read

    monkeypatch.setattr(models, "_stream", refused)
    monkeypatch.setattr(models, "_post", lambda url, *a: {"capabilities": ["vision"]} if url.endswith("/api/show")
                        else next(refused()))
    monkeypatch.delenv("OLLAMA_NUM_CTX", raising=False)
    ollama = models.Ollama(url="http://ollama.invalid")
    said = "more than gemma holds at once \\(158210 tokens, its window is 65536\\).*a person does it"
    for call in (lambda: ollama("gemma", "sys", "prompt", {}, {}),
                 lambda: ollama.chat("gemma", "sys", [{"role": "user", "text": "hi"}], [], {}),
                 lambda: ollama.read("gemma", "prompt", [], {})):
        with pytest.raises(models.ModelError, match=said):
            call()


def test_a_files_words_a_record_beside_it_holds_are_sent_once():
    words = "Opening balance 1,200.00\n" * 40
    context = {"record:books": [{"resourceType": "Doc", "text": "[page 1]\n" + words}],
               "file:file": {"name": "a.pdf", "text": words.strip()}}
    ctx = {"step": {"title": "Read", "kind": "task", "risk": "low"}, "run": {"title": "r"}, "fields": [],
           "context": context}
    _, prompt = models.build_prompt({"name": "A"}, ctx)
    assert prompt.count("Opening balance") == 40 and "the same words as record:books's text" in prompt
    assert context["file:file"]["text"] == words.strip()  # the context itself, which guards read, is as it was


def test_every_local_model_answers_with_the_sampling_it_ships_with(monkeypatch):
    """The hub sets no temperature, top_p or top_k: greedy decoding (temperature 0) makes a model that thinks repeat
    itself until its window is full, so each model keeps the settings it ships with, in a step and in a tool-using turn."""
    sent = []
    post = lambda url, body, headers, timeout: sent.append(body) or {  # noqa: E731
        "message": {"content": '{"answer": {}, "escalate": false, "reason": ""}'},
        "choices": [{"message": {"content": '{"answer": {}, "escalate": false, "reason": ""}'}}]}
    monkeypatch.setattr(models, "_post", post)
    monkeypatch.setattr(models, "_stream", streamed(post))
    rs = [{"role": "user", "text": "hi"}]
    models.Ollama(url="http://ollama.invalid")("gemma", "sys", "prompt", {}, {})
    models.Ollama(url="http://ollama.invalid").chat("gemma", "sys", rs, [], {})
    models.LiteLLM(url="http://litellm.invalid")("gemma", "sys", "prompt", {}, {"step": {"id": "s"}})
    models.LiteLLM(url="http://litellm.invalid").chat("gemma", "sys", rs, [], {})
    assert len(sent) == 4
    for body in sent:
        assert not {"temperature", "top_p", "top_k", "seed"} & (set(body) | set(body.get("options") or {})), body


def test_an_empty_answer_says_the_model_gave_none(monkeypatch):
    monkeypatch.setattr(models, "_stream", streamed(lambda *a: {"message": {"content": "", "thinking": "hmm"},
                                                                 "done_reason": "length", "prompt_eval_count": 4096}))
    with pytest.raises(models.ModelError, match="gave no answer.*length.*4096"):
        models.Ollama(url="http://ollama.invalid")("gemma", "sys", "prompt", {}, {})


TOOL_SLIP = {"error": 'invalid arguments in call to tool "keep": invalid character \'t\' after object key:value pair'}
EMPTY = {"message": {"content": "", "thinking": "hmm"}, "done_reason": "stop"}
SAID = {"message": {"content": "Done.", "thinking": "right"}, "done_reason": "stop"}


def replies(monkeypatch, *given):
    """Ollama giving each of ``given`` in turn; the list of what it was asked."""
    left, asked = list(given), []

    def post(url, body, headers, timeout):
        asked.append(json.loads(json.dumps(body)))
        return left.pop(0)
    monkeypatch.setattr(models, "_stream", streamed(post))
    return asked


@pytest.mark.parametrize("slip", [EMPTY, TOOL_SLIP])
def test_one_empty_or_unreadable_reply_in_a_conversation_is_asked_for_again(monkeypatch, slip):
    asked, thought = replies(monkeypatch, slip, SAID), models.Thinking()
    out = models.Ollama(url="http://ollama.invalid").chat("gemma", "sys", [{"role": "user", "text": "hi"}], [], {}, thinking=thought)
    assert out["text"] == "Done." and len(asked) == 2 and asked[0] == asked[1]
    assert thought.text == "right"                                   # what the lost reply thought is not kept with the next


@pytest.mark.parametrize("slip, says", [(EMPTY, "gave no answer"), (TOOL_SLIP, "invalid arguments")])
def test_a_model_that_never_replies_is_asked_three_times_and_then_said_to_have_failed(monkeypatch, slip, says):
    asked = replies(monkeypatch, *[slip] * 4)
    with pytest.raises(models.ModelError, match=says):
        models.Ollama(url="http://ollama.invalid").chat("gemma", "sys", [{"role": "user", "text": "hi"}], [], {})
    assert len(asked) == 3


@pytest.mark.parametrize("why, silent", [("stop", True), ("length", False)])
def test_a_turn_ended_with_nothing_is_told_from_one_cut_off(monkeypatch, why, silent):
    monkeypatch.setattr(models, "_stream", streamed(lambda *a: {"message": {"content": " "}, "done_reason": why}))
    monkeypatch.setattr(models, "_post", lambda *a: {"choices": [{"message": {"content": ""}, "finish_reason": why}]})
    for backend in (models.Ollama(url="http://ollama.invalid"), models.LiteLLM(url="http://litellm.invalid", key="")):
        with pytest.raises(models.ModelError, match="gave no answer") as exc:
            backend.chat("gemma", "sys", [{"role": "user", "text": "hi"}], [], {})
        assert isinstance(exc.value, models.Silent) is silent


@pytest.mark.parametrize("given", [{"error": "model not found"}, {"message": {"content": ""}, "done_reason": "length"}])
def test_any_other_failure_is_not_asked_again(monkeypatch, given):
    asked = replies(monkeypatch, given, SAID)
    with pytest.raises(models.ModelError):
        models.Ollama(url="http://ollama.invalid").chat("gemma", "sys", [{"role": "user", "text": "hi"}], [], {})
    assert len(asked) == 1


def test_a_picture_goes_only_to_a_model_that_says_it_can_see(monkeypatch):
    import base64
    sent = []

    def post(url, body, headers, timeout):
        sent.append((url, body))
        if url.endswith("/api/show"):
            return {"capabilities": ["completion", "vision"] if body["model"] == "eyes" else ["completion"]}
        return {"message": {"content": '{"answer": {}, "escalate": false, "reason": "read"}'}}

    monkeypatch.setattr(models, "_post", post)
    monkeypatch.setattr(models, "_stream", streamed(post))
    o = models.Ollama(url="http://ollama.invalid")
    pic = [{"name": "slip.png", "contentType": "image/png", "data": b"\x89PNG\r\n\x1a\n..."}]
    o("eyes", "sys", "prompt", {}, {}, pictures=pic)
    assert sent[-1][1]["messages"][1]["images"] == [base64.b64encode(pic[0]["data"]).decode()]
    o("eyes", "sys", "prompt", {}, {}, pictures=pic)
    assert [u for u, _ in sent].count("http://ollama.invalid/api/show") == 1  # a model is asked once
    with pytest.raises(models.ModelError, match="does not take pictures"):
        o("words", "sys", "prompt", {}, {}, pictures=pic)
    o("words", "sys", "prompt", {}, {})  # no picture: nothing to ask
    assert "images" not in sent[-1][1]["messages"][1]


def test_litellm_is_sent_a_picture_as_a_data_url(monkeypatch):
    import base64
    sent = {}

    def post(url, body, headers, timeout):
        sent.update(body)
        return {"choices": [{"message": {"content": '{"answer": {}, "escalate": false, "reason": "read"}'}}]}

    monkeypatch.setattr(models, "_post", post)
    pic = {"name": "slip.jpg", "contentType": "image/jpeg", "data": b"\xff\xd8\xff..."}
    models.LiteLLM(url="http://litellm.invalid", key="")("vision", "sys", "prompt", {}, {"step": {"id": "s"}},
                                                         pictures=[pic])
    content = sent["messages"][1]["content"]
    assert content[0] == {"type": "text", "text": "prompt"}
    assert content[1]["image_url"]["url"] == "data:image/jpeg;base64," + base64.b64encode(pic["data"]).decode()


def test_ollama_lists_its_installed_models_and_which_see(monkeypatch):
    def get(url, headers, timeout):
        assert url == "http://ollama.invalid/api/tags" and timeout <= 3
        return {"models": [{"name": "qwen3:14b"}, {"name": "gemma4:12b-it-qat"}, {"model": "granite4.2:3b"}]}

    monkeypatch.setattr(models, "_get", get)
    monkeypatch.setattr(models, "_post", lambda url, body, headers, timeout: {
        "capabilities": ["completion", "vision"] if body["model"].startswith("gemma") else ["completion"]})
    assert models.Ollama(url="http://ollama.invalid").models() == [
        {"name": "gemma4:12b-it-qat", "sees": True}, {"name": "granite4.2:3b", "sees": False},
        {"name": "qwen3:14b", "sees": False}]


def test_the_gateway_offers_what_its_servers_serve_and_names_one_that_does_not_answer(monkeypatch):
    """Ollama's models, LiteLLM's only when its proxy is configured, a model off the premises only when the server
    allows them (saying for whom the organization has listed it, and where it goes), and always ``standin``: what an
    agent's profile form offers. An Ollama cloud model is off the premises, however near its server."""
    class Served:
        def __init__(self, external, names):
            self.external, self.names = external, names

        def models(self):
            if self.names is None:
                raise models.ModelError("cannot reach it")
            return [{"name": n, "sees": True} for n in self.names]

        def is_external(self, model):  # as Ollama says of its cloud models
            return self.external or model.endswith("cloud")

    class Pack:
        models = {"hosted": [{"provider": "Anthropic", "region": "outside Canada", "agents": ["documents-agent"],
                              "models": ["anthropic/claude-opus-5-5"]}]}

    class Hub:
        pack = Pack()

    gw = models.ModelGateway(Hub(), allow_external=False)
    gw.backends = {"ollama": Served(False, ["gemma4:12b-it-qat", "gpt-oss:120b-cloud"]),
                   "litellm": Served(False, None), "anthropic": Served(True, ["claude-opus-5-5", "claude-haiku-5-5"])}
    got = gw.offered()
    assert [m["spec"] for m in got["models"]] == ["ollama/gemma4:12b-it-qat", "standin"]
    assert got["unreached"] == {"litellm": "cannot reach it"}
    gw.backends["ollama"].names = ["qwen3:14b"]
    assert gw.offered() == got  # kept a while: a page is not held up asking
    monkeypatch.setattr(gw, "OFFERED_FOR", 0)
    gw.allow_external = True
    got = gw.offered()["models"]
    # every model the hosted provider names is offered; the pack lists one of them, for one agent
    assert [m["spec"] for m in got] == ["ollama/qwen3:14b", "anthropic/claude-opus-5-5", "anthropic/claude-haiku-5-5",
                                        "standin"]
    assert got[1]["hosted"] == {"provider": "Anthropic", "region": "outside Canada", "agents": ["documents-agent"]}
    assert got[2]["hosted"]["agents"] == []  # not yet listed for anyone
    Pack.models = {}
    assert [m["hosted"]["agents"] for m in gw.offered()["models"] if m.get("hosted")] == [[], []]
    monkeypatch.delenv("LITELLM_URL", raising=False)
    assert models.LiteLLM().models() == []  # no proxy configured: nothing asked, nothing offered


def test_an_ollama_server_or_model_off_the_premises_is_external(monkeypatch):
    """A server on the organization's network (loopback, a private address, a name that resolves only to those) is on the
    premises; one elsewhere, or a name that does not resolve, is not; nor is an Ollama cloud model, wherever its
    server is."""
    import socket
    assert not models.Ollama(url="http://127.0.0.1:11434").is_external("qwen3.5:4b")
    assert not models.Ollama(url="http://192.168.1.20:11434").is_external("qwen3.5:4b")
    assert models.Ollama(url="http://127.0.0.1:11434").is_external("gpt-oss:120b-cloud")
    assert models.Ollama(url="http://8.8.8.8:11434").is_external("qwen3.5:4b")
    names = {"gpu-box": ["10.0.0.7"], "mixed": ["10.0.0.7", "34.1.2.3"]}

    def resolve(host, port, *a, **kw):
        if host not in names:
            raise socket.gaierror("no such name")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (a, 0)) for a in names[host]]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    assert models.on_premises("http://gpu-box:11434")
    assert not models.on_premises("http://mixed:11434") and not models.on_premises("http://nowhere.invalid:11434")


def test_a_litellm_route_is_external_unless_it_goes_to_a_server_on_the_premises(monkeypatch):
    """By what the proxy says of its routes (``/model/info``): a route to an Ollama or vLLM server here is on the
    premises; one to a hosted provider, a name the proxy does not list, or a proxy that does not answer, is not."""
    asked = []
    routes = {"data": [
        {"model_name": "gp-local", "litellm_params": {"model": "ollama_chat/qwen3.5:4b",
                                                      "api_base": "http://127.0.0.1:11434"}},
        {"model_name": "gp-vllm", "litellm_params": {"model": "hosted_vllm/qwen3", "api_base": "http://10.0.0.8:8000"}},
        {"model_name": "gp-claude", "litellm_params": {"model": "anthropic/claude-sonnet-5-5"}},
        {"model_name": "gp-mixed", "litellm_params": {"model": "ollama/qwen3.5:4b", "api_base": "http://127.0.0.1:1"}},
        {"model_name": "gp-mixed", "litellm_params": {"model": "openai/gpt-5"}}]}

    def get(url, headers, timeout):
        asked.append((url, headers))
        if routes is None:
            raise models.ModelError("cannot reach it")
        return routes

    monkeypatch.setattr(models, "_get", get)
    proxy = models.LiteLLM(url="http://127.0.0.1:4000", key="sk-local")
    assert not proxy.is_external("gp-local") and not proxy.is_external("gp-vllm")
    assert proxy.is_external("gp-claude") and proxy.is_external("gp-mixed") and proxy.is_external("not-listed")
    assert asked == [("http://127.0.0.1:4000/model/info", {"Authorization": "Bearer sk-local"})]  # asked once a while
    routes = None
    assert models.LiteLLM(url="http://127.0.0.1:4000").is_external("gp-local")


def test_a_model_is_given_as_long_as_it_takes(monkeypatch):
    """Agents answer in the background, so no call to a model has a time limit, on any backend. Asking a
    server which models it has does: a page waits on that."""
    import io
    import json
    answer = '{"answer": {}, "escalate": false, "reason": "done"}'
    said = {"message": {"content": answer}, "choices": [{"message": {"content": answer}}],
            "content": [{"type": "text", "text": answer}], "stop_reason": "end_turn",
            "models": [{"name": "gemma"}], "capabilities": ["completion"], "data": [{"id": "gemma"}]}
    waited = {}

    class Said(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.close()

    def urlopen(req, timeout):
        path = req.full_url.split("/", 3)[3]
        waited.setdefault(path, []).append(timeout)
        if path == "v1/messages":  # Claude streams
            return Said(b"".join(b"data: " + json.dumps(ev).encode() + b"\n\n" for ev in (
                {"type": "message_start", "message": {"model": "claude", "usage": {}}},
                {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": answer}},
                {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {}},
                {"type": "message_stop"})))
        return Said(json.dumps(said).encode())

    monkeypatch.setattr(models.urllib.request, "urlopen", urlopen)
    o = models.Ollama(url="http://ollama.invalid")
    o("gemma", "sys", "prompt", {}, {})
    o.chat("gemma", "sys", [{"role": "user", "text": "hello"}], [], {})
    models.LiteLLM(url="http://litellm.invalid")("gemma", "sys", "prompt", {}, {"step": {"id": "s"}})
    models.Anthropic(api_key="k", base_url="http://anthropic.invalid")("claude", "sys", "prompt", {}, {})
    assert waited.pop("api/chat") == [None, None]
    assert waited.pop("v1/chat/completions") == [None] and waited.pop("v1/messages") == [models.SILENCE]   # of silence, not of answering
    o.models()
    assert waited.pop("api/tags") == [3] and waited.pop("api/show") == [3]
    assert not waited


def test_ollama_streams_its_thinking_as_it_comes_and_the_answer_is_put_back_together(monkeypatch):
    sent, seen = {}, []

    def stream(url, body, headers, timeout):
        sent.update(body)
        yield {"message": {"role": "assistant", "content": "", "thinking": "The slip says "}}
        yield {"message": {"role": "assistant", "content": "", "thinking": "T5, 2025."}}
        yield {"message": {"role": "assistant", "content": '{"answer": {"type": "T5"}, '}}
        yield {"message": {"role": "assistant", "content": '"escalate": false, "reason": "read"}'}}
        yield {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop", "eval_count": 9}

    monkeypatch.setattr(models, "_stream", stream)
    thinking = models.Thinking(lambda t: seen.append(t.text))
    out = models.Ollama(url="http://ollama.invalid")("gemma", "sys", "prompt", {}, {}, thinking=thinking)
    assert sent["stream"] is True
    assert out["answer"] == {"type": "T5"}
    assert thinking.text == "The slip says T5, 2025." and seen == ["The slip says ", "The slip says T5, 2025."]


def test_thinking_that_goes_round_in_a_loop_stops_the_call(monkeypatch):
    """A model that says the same thing over and over is stopped: the call raises Looped and its stream is closed, so
    Ollama stops generating. Thinking that only repeats a word or two is not a loop."""
    closed = []

    def stream(url, body, headers, timeout):
        try:
            yield {"message": {"thinking": "Let me read the slip. Box 24 is the amount of dividends. "}}
            while True:
                yield {"message": {"thinking": "Wait, the year is 2025, so the slip is for 2025, and box 14 is "}}
                yield {"message": {"thinking": "interest, which I should check again against the issuer. "}}
        finally:
            closed.append(True)

    monkeypatch.setattr(models, "_stream", stream)
    thinking = models.Thinking()
    with pytest.raises(models.Looped, match="loop"):
        models.Ollama(url="http://ollama.invalid")("gemma", "sys", "prompt", {}, {}, thinking=thinking)
    assert thinking.looped and closed == [True]
    calm = models.Thinking()
    for n in range(400):
        calm.add(f"Box {n} holds {n * 7} dollars, and then the next box. ")
    assert not calm.looped


def test_very_long_thinking_keeps_its_start_and_its_end():
    text, cut = models.kept("a" * 50 + "b" * 100 + "c" * 50, cap=60)
    assert cut == 140 and text == "a" * 10 + "c" * 50
    assert models.kept("short") == ("short", 0)


# ------------------------------------------------------------------------------------------ what a prompt is measured by
CTX = {"run": {"title": "Fill"}, "step": {"id": "fill", "title": "Fill", "kind": "task", "risk": "low",
                                           "instructions": "Fill every field."},
       "skill": {"instructions": "Use the documents."}, "fields": [{"name": "a", "type": "text"}],
       "schema": {"type": "object", "properties": {}}}


class Here:
    """A model on the premises that answers at once; what it was sent is kept."""
    external, takes = False, frozenset()

    def __init__(self):
        self.sent = []

    def __call__(self, model, system, prompt, schema, ctx, **kw):
        self.sent.append((system, prompt))
        return {"answer": {}, "escalate": False, "reason": "ok", "served_by": model, "usage": {}}


def test_a_prompt_has_the_room_of_its_models_window_less_the_answers_in_characters_at_three_to_a_token(monkeypatch):
    gw = models.ModelGateway(None)
    monkeypatch.delenv("OLLAMA_NUM_CTX", raising=False)
    assert gw.prompt_room("ollama/qwen3.5:4b") == (65536 - 8192) * models.CHARS_PER_TOKEN == 172032
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")                # a quarter of a small window is the answer's
    assert gw.prompt_room("ollama/qwen3.5:4b") == (8192 - 2048) * 3 == 18432
    assert models.ModelGateway(None, scripted=True).prompt_room("standin") == 18432   # a stand-in has the local window
    assert gw.prompt_room("anthropic/claude-sonnet-5-5") == (1_000_000 - models.ANSWER_TOKENS) * 3
    assert gw.prompt_room("anthropic/claude-haiku-4-5") == (200_000 - models.ANSWER_TOKENS) * 3


def test_what_a_local_model_was_sent_is_told_with_the_sizes_of_the_parts_of_its_prompt(monkeypatch):
    monkeypatch.setenv("OLLAMA_NUM_CTX", "8192")
    here, told = Here(), []
    gw = models.ModelGateway(None)
    gw.backends["ollama"] = here
    results = [{"tool": "sources_search", "args": {"query": "q"}, "text": "found " * 50}]
    ctx = {**CTX, "context": {"form": {"text": "x" * 300}, "note": "Short.", "sources:results": results}}
    gw.answer({"id": "a", "profile": {"model": "ollama/qwen3.5:4b"}}, ctx, audit=told.append)
    (said,) = told
    system, prompt = here.sent[0]
    wide = lambda v: len(json.dumps(v, indent=1))  # noqa: E731 - as the prompt writes a part
    assert said["local"] is True and said["what"] == "answer" and said["outcome"] == "answered"
    assert said["sizes"] == {"system": len(system), "instructions": len("Fill every field.") + len("Use the documents."),
                             "context": {"form": wide({"text": "x" * 300}), "note": wide("Short.")},
                             "results": wide(results), "total": len(system) + len(prompt), "room": 18432}
    assert "found found" not in json.dumps(said["sizes"])      # sizes only, never a word of what was sent
    assert "sources:results" in prompt and wide(results) < said["sizes"]["total"] < said["sizes"]["room"]


def test_a_hosted_model_is_told_its_sizes_too_and_a_stand_in_is_told_nothing():
    told = []
    gw = models.ModelGateway(None, allow_external=True)

    class Hosted(Here):
        external = True
    gw.backends["anthropic"] = Hosted()
    agent = {"id": "a", "profile": {"model": "anthropic/claude-sonnet-5-5"},
             "hosted_models": {"anthropic/claude-sonnet-5-5": {"provider": "Anthropic", "region": "outside Canada"}}}
    gw.answer(agent, {**CTX, "context": {"form": "words"}}, audit=told.append)
    (said,) = told
    assert "local" not in said and said["provider"] == "Anthropic" and said["sizes"]["context"] == {"form": len('"words"')}
    told.clear()
    models.ModelGateway(None, scripted=True).answer({"id": "a"}, {**CTX, "context": {}}, audit=told.append)
    assert told == []


def test_text_room_follows_the_window_and_is_never_negative(monkeypatch):
    gateway = models.ModelGateway()
    monkeypatch.setenv("OLLAMA_NUM_CTX", "65536")
    assert gateway.text_room("standin") == (65536 - 8192) * 3 * 9 // 10
    assert gateway.text_room("standin", 1000) == gateway.text_room("standin") - 1000
    monkeypatch.setenv("OLLAMA_NUM_CTX", "4096")
    assert gateway.text_room("standin") == (4096 - 1024) * 3 * 9 // 10
    assert gateway.text_room("standin", 10 ** 9) == 0
