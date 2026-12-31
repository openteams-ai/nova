"""A form says which step it was drawn for (``App.drawn_for``, ``Engine.step_mark``): one piece of work walks the steps of its run, so a
form left open in another window, or sent twice, would answer the step after its own. Once its step is over it is answered in words, by
whom that step was done and when, and nothing moves. On the errands of tests/test_quick_moves.py: take it up, then do it, by one person."""

import re
from html import unescape

import pytest

from conftest import M
from nova.hub import Conflict
from nova.visibility import Viewer
from test_quick_moves import NOTE, SIGN, ask, errands, status
from test_web import passphrase


def _words(page: str) -> str:
    return unescape(" ".join(re.sub(r"<[^>]+>", " ", page.split("<main", 1)[1]).split()))


def _item(hub, ref):
    run = next(r for r in hub.engine.runs(record=ref) if r["status"] == "running")
    return hub.engine.item(hub.db.runs.get(run["id"])["item"])


def _form(page: str, verb: str) -> dict:
    """What the form of a page that posts to ``verb`` sends as it was drawn."""
    form = re.search(rf'<form method="post" action="/items/[^/"]+/{verb}".*?</form>', page, re.S)[0]
    return {k: unescape(v) for tag in re.findall(r'<input type="hidden"[^>]*>', form)
            for k, v in re.findall(r'name="([^"]+)" value="([^"]*)"', tag)}


def _drawn(hub, ref, how: str, who="amara") -> tuple[str, dict]:
    """The form of the step the errand is at, as ``who`` has it before them: the button that ends it at once, or a dialog."""
    iid = _item(hub, ref)["id"]
    if how in ("press", "claim"):
        verb = "complete" if how == "press" else how
        return f"/items/{iid}/{verb}", _form(ask(hub, "GET", f"/records/{ref}", who=who)[2], verb)
    at, verb = {"answer": ("answer?outcome=took", "complete"), "decide": ("decide?outcome=took", "decide")}.get(how, (how, how))
    got = _form(ask(hub, "GET", f"/items/{iid}/{at}", who=who)[2], verb)
    return f"/items/{iid}/{verb}", {**got, "note": "The blue one.", "comment": "Seen."}


def _refused_as_over(hub, ref, path, sent, title, who="amara"):
    before = _item(hub, ref)
    code, _, page = ask(hub, "POST", path, sent, who=who)
    said = _words(page)
    assert code == 409 and f"“{title}” was already done by" in said and "Nothing was changed by this one." in said, said[:400]
    assert "data-modal-body" in page and "data-read-first" in page and "data-modal-close" in page   # in a dialog: read first, and closed by its way back
    assert _item(hub, ref) == before


@pytest.mark.parametrize("how, asked", [("press", {}), ("answer", {"asks": NOTE}), ("decide", {"kind": "gate", "asks": SIGN, "two": True})])
def test_the_same_form_in_a_second_window_ends_its_own_step_and_never_the_next(hub, how, asked):
    ref, signed = errands(hub, **asked), {"passphrase": passphrase(hub, "amara")} if how == "decide" else {}
    path, first = _drawn(hub, ref, how)
    _, second = _drawn(hub, ref, how)
    assert first["_step"] and first == second
    assert ask(hub, "POST", path, {**first, **signed})[0] == 303 and status(hub, ref) == "going"
    assert _item(hub, ref)["step_id"] == "do"
    _refused_as_over(hub, ref, path, {**second, **signed}, "Take it up")
    assert status(hub, ref) == "going"
    path, now = _drawn(hub, ref, "press")   # the form of the step it is at is taken
    assert ask(hub, "POST", path, now)[0] == 303 and status(hub, ref) == "finished"


@pytest.mark.parametrize("how, sent", [("claim", {}), ("release", {}), ("take-over", {"to": "noor", "pick": "1"})])
def test_taking_it_giving_it_back_and_handing_it_on_are_for_the_step_they_were_opened_at(hub, how, sent):
    ref = errands(hub, asks=NOTE, who="")
    item = _item(hub, ref)["id"]
    if how == "release":
        hub.engine.claim(M(hub, "amara"), item)
    path, form = _drawn(hub, ref, how)
    assert form["_step"]
    hub.engine.complete(M(hub, "amara"), item, {"note": "Taken up."})
    if how == "release" and _item(hub, ref)["status"] == "open":
        hub.engine.claim(M(hub, "amara"), item)
    _refused_as_over(hub, ref, path, {**form, **sent}, "Take it up")


def test_a_step_come_to_again_is_not_the_visit_the_form_was_drawn_for(hub):
    """A step may be walked again (it failed and is tried once more): each visit has a mark of its own, and an earlier one is over."""
    eng, item = hub.engine, _item(hub, errands(hub))
    first = eng.step_mark(item)
    assert eng.step_over(item, first) is None
    over = {**item["history"][-1], "by": "amara", "done_at": item["updated_at"]}
    again = {**item, "history": [*item["history"][:-1], over, item["history"][-1]]}
    assert eng.step_mark(again) != first and eng.step_over(again, first) == over and eng.step_over(again, eng.step_mark(again)) is None
    for nonsense in ("", None, "take", "take.0", "take.9", "take.x", "other.1", ["take.1", "take.1"]):
        assert eng.step_over(again, nonsense) is None, nonsense


@pytest.mark.parametrize("kind", ["task", "gate"])
def test_two_answers_at_the_same_moment_end_one_step(hub, kind):
    """The page looks before it asks the engine; what comes in between is refused by the engine itself."""
    ref = errands(hub, kind=kind, asks=SIGN if kind == "gate" else "", two=kind == "gate")   # (a decision is signed, and between two ways)
    amara, eng = M(hub, "amara"), hub.engine
    item = _item(hub, ref)
    at, iid = eng.step_mark(item), item["id"]
    seen = _drawn(hub, ref, "decide")[1]["seen"] if kind == "gate" else ""

    def answer(at):
        return eng.decide(amara, iid, "took", "", seen=seen, at=at) if kind == "gate" else eng.complete(amara, iid, {}, at=at)
    with pytest.raises(Conflict, match="moved on"):
        answer("do.1")
    answer(at)
    with pytest.raises(Conflict, match="moved on"):
        eng.complete(amara, iid, {}, at=at)
    assert status(hub, ref) == "going" and _item(hub, ref)["step_id"] == "do"


def test_who_ended_a_step_is_told_so_also_when_the_next_is_not_theirs_to_open_and_nobody_else_is(hub, monkeypatch):
    ref = errands(hub)
    path, form = _drawn(hub, ref, "press")
    assert ask(hub, "POST", path, form)[0] == 303
    seen, me = Viewer.step_visible, []
    monkeypatch.setattr(Viewer, "step_visible", lambda self, wf, sid, **how: (False, []) if (self.me["id"], sid) in me else seen(self, wf, sid, **how))
    monkeypatch.setattr(type(hub.engine), "open_to", lambda *a, **k: False)
    _refused_as_over(hub, ref, path, form, "Take it up")   # amara did it
    code, _, page = ask(hub, "POST", path, form, who="noor")   # and noor did not
    assert code == 404 and "Take it up" not in page
    monkeypatch.undo()
    monkeypatch.setattr(Viewer, "step_visible", lambda self, wf, sid, **how: (False, []) if (self.me["id"], sid) in me else seen(self, wf, sid, **how))
    me.append(("noor", "take"))
    code, _, page = ask(hub, "POST", path, form, who="noor")   # the work is theirs to open, and not that step of it
    said = _words(page)
    assert code == 409 and "The step this was opened for was already done on" in said and "Take it up" not in said, said[:300]
