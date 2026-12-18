"""What the model gateway does when a model cannot be had or cannot answer, and the small rules of the stand-in model the
tests use: a server that does not answer (said in words, with the address), an answer that fails off the premises (on
the audit trail, then raised), a stand-in that reads no pictures, the kinds of picture a stand-in takes, and the step's
files when it has none. Nothing leaves this machine: the servers are fakes."""
import io
import json
import urllib.error

import pytest

from nova import models


# ------------------------------------------------------------------------------------------------ a server that fails
def _opening(monkeypatch, raising):
    def urlopen(req, timeout=None):
        raise raising
    monkeypatch.setattr(models.urllib.request, "urlopen", urlopen)


def test_a_streamed_call_to_a_server_that_refuses_says_what_it_answered_and_one_that_is_not_there_says_so(monkeypatch):
    url = "http://models.example:11434/api/chat"
    _opening(monkeypatch, urllib.error.HTTPError(url, 503, "busy", {}, io.BytesIO(b'{"error": "model is loading"}')))
    with pytest.raises(models.ModelError) as exc:
        list(models._stream(url, {"model": "m"}, {}, 5))
    assert str(exc.value) == f'{url} answered 503: {{"error": "model is loading"}}'
    for gone in (urllib.error.URLError("connection refused"), TimeoutError("timed out"), ConnectionResetError("reset")):
        _opening(monkeypatch, gone)
        with pytest.raises(models.ModelError) as exc:
            list(models._stream(url, {"model": "m"}, {}, 5))
        assert str(exc.value).startswith(f"cannot reach {url}: ")


def test_a_streamed_answer_comes_a_line_at_a_time_and_a_blank_line_is_none(monkeypatch):
    class Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    lines = b'{"message": {"content": "a"}}\n\n  \n{"message": {"content": "b"}, "done": true}\n'
    monkeypatch.setattr(models.urllib.request, "urlopen", lambda req, timeout=None: Reply(lines))
    assert list(models._stream("http://models.example/x", {}, {}, 5)) == [
        {"message": {"content": "a"}}, {"message": {"content": "b"}, "done": True}]


# ------------------------------------------------------------------------------------------------ a failed answer, told
CTX = {"run": {"title": "Answer"}, "step": {"id": "draft", "title": "Draft", "kind": "task", "risk": "low"},
       "fields": [], "schema": {"type": "object", "properties": {}}}


class Hosted:
    external, takes = True, models.PICTURE_TYPES

    def __init__(self, fails=None):
        self.fails = fails

    def __call__(self, model, system, prompt, schema, ctx, pictures=(), thinking=None, **kw):
        if self.fails:
            raise self.fails
        return {"answer": {}, "escalate": False, "reason": "ok", "served_by": model, "usage": {"in": 3}}


SONNET = "anthropic/claude-sonnet-5-5"
AGENT = {"id": "tax-agent", "name": "Tax", "profile": {"model": SONNET},
         "hosted_models": {SONNET: {"provider": "Anthropic", "region": "outside Canada"}}}


def test_an_answer_that_fails_off_the_premises_is_told_to_the_audit_as_failed_and_then_raised():
    told = []
    gw = models.ModelGateway(None, allow_external=True)
    gw.backends["anthropic"] = Hosted(models.ModelError("the key is not accepted " + "x" * 400))
    with pytest.raises(models.ModelError, match="the key is not accepted"):
        gw.answer(AGENT, CTX, audit=told.append)
    (said,) = told
    assert (said["what"], said["outcome"], said["spec"], said["provider"], said["region"]) == (
        "answer", "failed", SONNET, "Anthropic", "outside Canada")
    assert said["error"].startswith("the key is not accepted") and len(said["error"]) == 300  # as much as the track keeps
    told.clear()
    gw.backends["anthropic"] = Hosted()
    gw.answer(AGENT, CTX, audit=told.append)
    assert [(t["what"], t["outcome"], t["served_by"]) for t in told] == [("answer", "answered", "claude-sonnet-5-5")]


def test_an_answer_that_fails_on_the_premises_is_raised_and_told_as_a_local_use_with_no_residency():
    told = []

    class Local(Hosted):
        external = False
    gw = models.ModelGateway(None)
    gw.backends["ollama"] = Local(models.ModelError("cannot reach it"))
    with pytest.raises(models.ModelError, match="cannot reach it"):
        gw.answer({"id": "a", "profile": {"model": "ollama/qwen3.5:4b"}}, CTX, audit=told.append)
    (said,) = told   # a model here is told too (what its window was spent on), but it has no provider or region to say
    assert (said["local"], said["outcome"], said["spec"], said["error"]) == (True, "failed", "ollama/qwen3.5:4b", "cannot reach it")
    assert "provider" not in said and "region" not in said and said["sizes"]["total"] > 0


# ------------------------------------------------------------------------------------------------ the stand-in
def test_a_stand_in_that_reads_pictures_gives_its_words_or_its_fields_and_none_is_refused_in_words():
    seen = []

    def reads(ctx):
        seen.append(ctx)
        return {"14": "61,250.00"} if ctx["keys"] else "T4 2025"
    ctx = {"step": {"id": "read", "skill": "slip-extract"}, "keys": None}
    pics = [{"name": "t4.png", "contentType": "image/png", "size": 4, "data": b"abcd"}]
    stand = models.Standin({"reading:slip-extract": reads})
    assert stand.read("standin", "what words", pics, ctx) == "T4 2025"
    assert json.loads(stand.read("standin", "which fields", pics, {**ctx, "keys": ["14"]})) == {"14": "61,250.00"}
    assert seen[0]["prompt"] == "what words" and seen[0]["pictures"] == [
        {"name": "t4.png", "contentType": "image/png", "size": 4}]  # never their bytes
    with pytest.raises(models.ModelError, match="there is no stand-in that reads pictures"):
        stand.read("standin", "p", pics, {"step": {"id": "read", "skill": "another-skill"}, "keys": None})
    with pytest.raises(models.ModelError, match="there is no stand-in that reads pictures"):
        models.Standin({}).read("standin", "p", pics, {"step": {"id": "read"}, "keys": None})


def test_the_stand_in_is_shown_the_pictures_a_model_takes_and_a_model_off_the_premises_none():
    gw = models.ModelGateway(None, allow_external=True)
    assert gw.takes("standin") == gw.takes("") == gw.takes(None) == frozenset(models.Standin.takes) == models.PICTURE_TYPES
    gw.backends["anthropic"] = Hosted()
    assert gw.takes(SONNET) == frozenset()


# ------------------------------------------------------------------------------------------------ a step with no files
def test_a_step_with_no_file_is_given_to_a_model_off_the_premises_as_it_is():
    plain = {**CTX, "context": {"record:slips": [{"type": "T4"}]}}
    assert models.files_withheld(plain) is plain
    assert models.files_withheld(CTX) is CTX
    held = models.files_withheld({**plain, "context": {**plain["context"], "file:file": {"name": "a.pdf", "text": "words"}}})
    assert held["context"]["file:file"] == {"name": "a.pdf", "withheld": models.WITHHELD}
    assert held["context"]["record:slips"] == [{"type": "T4"}]
