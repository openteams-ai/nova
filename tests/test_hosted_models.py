"""Models off the premises: what a pack says of them, and what the gateway shows one. Nothing leaves this machine."""
from types import SimpleNamespace

import pytest

from nova import models
from nova.pack import _check_hosted_agents, _models, hosted_for

ENTRY = {"provider": "Anthropic", "region": "outside Canada", "models": ["anthropic/claude-sonnet-5-5"],
         "agents": ["tax-agent", "documents-agent"]}


def test_a_pack_lists_which_agents_may_use_a_model_off_the_premises_and_says_where_it_goes():
    got = _models({"hosted": [ENTRY, {**ENTRY, "models": ["anthropic/claude-opus-5-5"], "agents": ["tax-agent"]}]},
                  "pack.json")
    assert got["hosted"][0]["agents"] == ["documents-agent", "tax-agent"]
    assert hosted_for(got, "tax-agent") == {s: {"provider": "Anthropic", "region": "outside Canada"}
                                            for s in ("anthropic/claude-sonnet-5-5", "anthropic/claude-opus-5-5")}
    assert list(hosted_for(got, "documents-agent")) == ["anthropic/claude-sonnet-5-5"]
    assert hosted_for(got, "intake-agent") == {} and hosted_for({}, "tax-agent") == {} and _models(None, "x") == {}
    for bad, says in (({"local": []}, "only \\[\\[models.hosted\\]\\]"),
                      ({"hosted": [{**ENTRY, "price": 2}]}, "nothing else"),
                      ({"hosted": [{**ENTRY, "region": " "}]}, "where it reads the data"),
                      ({"hosted": [{**ENTRY, "models": []}]}, "models is a list"),
                      ({"hosted": [{**ENTRY, "models": ["claude-sonnet-5-5"]}]}, "is not a model"),
                      ({"hosted": [{**ENTRY, "models": ["openai/gpt-5"]}]}, "is not a model"),
                      ({"hosted": [{**ENTRY, "agents": [""]}]}, "agents is a list"),
                      ({"hosted": [ENTRY, ENTRY]}, "listed already for documents-agent, in entry 1"),
                      ({"hosted": [ENTRY, {**ENTRY, "agents": ["scout", "tax-agent"]}]}, "listed already for tax-agent, in entry 1"),
                      ({"hosted": [{**ENTRY, "models": ENTRY["models"] * 2}]}, "listed already"),
                      ({"hosted": [{**ENTRY, "agents": []}, {**ENTRY, "agents": []}]}, "listed already, in entry 1")):
        with pytest.raises(ValueError, match=says):
            _models(bad, "pack.json")


def test_a_pack_does_not_put_an_agent_on_a_model_off_the_premises_without_listing_it_nor_read_a_document_there():
    def pack(listed, profile):
        member = {"id": "tax-agent", "kind": "agent", "profile": profile}
        return SimpleNamespace(models=listed, dir=SimpleNamespace(name="acct"),
                               all_parts=lambda: [SimpleNamespace(members=[member, {"id": "kim", "kind": "person"}])])

    sonnet, listed = "anthropic/claude-sonnet-5-5", _models({"hosted": [ENTRY]}, "x")
    _check_hosted_agents(pack(listed, {"model": sonnet}))
    with pytest.raises(ValueError, match="tax-agent names anthropic/claude-sonnet-5-5 as its model.*list it"):
        _check_hosted_agents(pack({}, {"model": sonnet}))
    with pytest.raises(ValueError, match="as its vision_model: a document is read on the premises"):
        _check_hosted_agents(pack(listed, {"model": "ollama/qwen3.5:4b", "vision_model": sonnet}))
    with pytest.raises(ValueError, match="is answered by anthropic/claude-sonnet-5-5.*names no vision_model"):
        _check_hosted_agents(pack(listed, {"model": sonnet, "reading_model": "ollama/glm-ocr"}))


def test_a_model_is_shown_only_the_pictures_it_takes_and_no_more_than_it_can_be_sent(monkeypatch):
    """The vision model is shown the pictures it takes, up to MAX_SHOWN bytes in all; a picture past that, or a file
    it does not take, is one it is told it cannot see."""
    seen = {}

    class Eyes:
        external, takes = False, models.PICTURE_TYPES

        def __call__(self, model, system, prompt, schema, ctx, pictures=(), thinking=None):
            seen.update(model=model, prompt=prompt, shown=[p["name"] for p in pictures])
            return {"answer": {}, "escalate": True, "reason": "looked"}

    gw = models.ModelGateway(None)
    gw.backends["ollama"] = Eyes()
    agent = {"id": "a", "name": "A", "profile": {"model": "ollama/words", "vision_model": "ollama/eyes"}}
    ctx = {"run": {"title": "Look at a letter"}, "step": {"id": "look", "title": "Look", "kind": "task", "risk": "low"},
           "fields": [], "schema": {"type": "object", "properties": {}}}
    files = [{"name": "a.png", "contentType": "image/png", "data": b"a" * 60},
             {"name": "b.pdf", "contentType": "application/pdf", "data": b"%PDF" + b"b" * 10},
             {"name": "c.heic", "contentType": "image/heic", "data": b"c" * 10},
             {"name": "d.jpg", "contentType": "image/jpeg", "data": b"d" * 50},
             {"name": "e.webp", "contentType": "image/webp", "data": b"e" * 40}]
    monkeypatch.setattr(models, "MAX_SHOWN", 100)
    gw.answer(agent, ctx, pictures=files)
    assert seen["model"] == "eyes" and seen["shown"] == ["a.png", "e.webp"]  # d.jpg would pass 100 bytes
    assert "c.heic (image/heic)" in seen["prompt"] and "d.jpg (image/jpeg)" in seen["prompt"]
    assert "b.pdf" in seen["prompt"]  # a PDF that is no picture is one it is told it is not shown


def test_a_model_off_the_premises_is_shown_no_picture_and_given_nothing_read_from_a_file():
    """Whatever a step carries, a model off the premises is shown no picture and reads none, and the step's files
    reach it as what they are (name, kind, size), not what they say: words, pictures and readings stay here."""
    seen = {}

    class Hosted:
        external, takes = True, models.PICTURE_TYPES  # it could take them; it is not given them

        def __call__(self, model, system, prompt, schema, ctx, pictures=(), thinking=None):
            seen.update(prompt=prompt, shown=list(pictures), ctx=ctx)
            return {"answer": {}, "escalate": True, "reason": "looked", "served_by": model, "usage": {}}

    gw = models.ModelGateway(None, allow_external=True)
    gw.backends["anthropic"] = Hosted()
    sonnet = "anthropic/claude-sonnet-5-5"
    agent = {"id": "tax-agent", "name": "Tax", "profile": {"model": sonnet, "vision_model": "anthropic/x"},
             "hosted_models": {sonnet: {"provider": "Anthropic", "region": "outside Canada"}}}
    slip = {"ref": "TaxSlip/1", "field": "file", "blob": "b1", "name": "t4.pdf", "contentType": "application/pdf",
            "size": 900, "text": "Box 14 Employment income 61,250.00", "pages": 1,
            "reading": {"by": "ollama/glm-ocr", "words": "Box 22 9,180.00", "fields": {"22": "9,180.00"}}}
    ctx = {"run": {"title": "Draft"}, "step": {"id": "draft", "title": "Draft", "kind": "task", "risk": "low"},
           "fields": [], "schema": {"type": "object", "properties": {}},
           "context": {"file:file": slip, "record:slips": [{"type": "T4", "box_14": "61250.00"}]}}
    assert gw.takes(sonnet) == frozenset() and gw.takes("anthropic/x") == frozenset()
    assert gw.read(agent, ctx, [{"name": "t4.pdf, page 1", "contentType": "image/png", "data": b"x", "of": "file:file"}]) \
        == (ctx, [{"name": "t4.pdf, page 1", "contentType": "image/png", "data": b"x", "of": "file:file"}])
    gw.answer(agent, ctx, pictures=[{"name": "t4.png", "contentType": "image/png", "data": b"x" * 9, "of": "file:file"}])
    assert seen["shown"] == [] and "61,250.00" not in seen["prompt"] and "9,180.00" not in seen["prompt"]
    assert seen["ctx"]["context"]["file:file"] == {**{k: slip[k] for k in models.FILE_FACTS},
                                                   "withheld": models.WITHHELD}
    assert seen["ctx"]["context"]["record:slips"] == [{"type": "T4", "box_14": "61250.00"}]  # a record's values go


def test_a_hosted_model_without_the_flag_or_the_key_is_refused_saying_who_sets_it(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    agent = {"id": "scout-agent", "hosted_models": {"anthropic/claude-opus-5-5": {"provider": "A", "region": "r"}}}
    spec = "anthropic/claude-opus-5-5"
    with pytest.raises(models.NotAllowed, match="does not allow models hosted outside"):
        models.ModelGateway(None, allow_external=False).backend(spec, agent)
    with pytest.raises(models.NotReady, match="whoever looks after the server adds it") as e:
        models.ModelGateway(None, allow_external=True).backend(spec, agent)
    assert "ANTHROPIC_API_KEY" not in str(e.value)   # a person on screen is told who, never a variable
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    models.ModelGateway(None, allow_external=True).backend(spec, agent)
