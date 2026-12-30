"""The state of a listed record opens the moves its page would offer (``nova/web/state_menu.py``, #510): where it is a link, what the
menu offers and refuses, and that what it posts is the move a board's card makes."""
import html as htmllib
import json
import re

import pytest

from nova.web.server import App, Redirect, Rendered
from test_web import call, server, token  # noqa: F401 - server is a fixture
from yardspace import _kind, basins, html, shown, view_of

REPAIR = {**_kind("Repair", "Repair", key="RPR", fields=[{"name": "cause", "label": "Cause"}],
                  lifecycle=(["waiting", "mending", "mended", "passed"],
                             [("waiting", "mending", {"label": "Start it"}), ("mending", "waiting", {"label": "Put it back"}),
                              ("mending", "mended", {"label": "Finish it", "asks": ["cause"]}),
                              ("mending", "passed", {"label": "Pass it", "sign": "Passed"})], {"labels": {"mending": "Being mended"}, "terminal": ["mended", "passed"]})),
          "signature": [{"meaning": "Passed", "roles": ["dock-office"]}]}
SAID = {"type": "Repair", "columns": ["name", "status"], "edit": True}


@pytest.fixture
def hub(monkeypatch, tmp_path):
    hub, ids = basins(monkeypatch, tmp_path)
    hub.approve(hub.member("finn"), "type", "Repair", hub.propose("type", hub.member("una"), json.dumps(REPAIR), "to mend")["version"])
    hub.where = ids["Harbour"]
    return hub


def _repair(hub, state="waiting") -> str:
    una = hub.member("una")
    ref = f"Repair/{hub.create_record(una, 'Repair', {'name': 'Mend the crane', 'owned_by': hub.where})['id']}"
    if state != "waiting":
        hub.move_record(una, ref, state)
    return ref


def _links(page: str) -> list[tuple[str, str]]:
    """The states a page draws as links: the record of each, and what it shows."""
    return [(r, re.sub(r"<span class=.vh.*|<[^>]+>", "", t)) for r, t in re.findall(r'<a class="sm-link"[^>]*data-moves-of="([^"]+)"[^>]*>(.*?)</a>', page)]


def _menu(server, hub, who, ref) -> dict:
    """What the menu of ``ref`` says to ``who``, each line by its words: what it sends, where it leads, or why it is refused."""
    code, page = call(server, "GET", f"/records/{ref}/moves?_back=/views/yard", token(hub, who))
    assert code == 200, page
    page, out = page.split("<main", 1)[1], {}   # (the left panel's "+" are menus too)
    for row in re.findall(r'<li role="none">(.*?)</li>', page.split('role="menu"', 1)[1].split("</ul>", 1)[0], re.S) if 'role="menu"' in page else []:
        if "aria-disabled" in row:
            label, why = re.search(r"<span>(.*?)</span> <small>(.*?)</small>", row).groups()
            out[label] = {"why": htmllib.unescape(why)}
        elif "<form" in row:
            out[re.search(r"<button[^>]*>(.*?)<", row).group(1)] = {k: htmllib.unescape(v) for k, v in re.findall(r'name="([^"]+)" value="([^"]*)"', row)}
        else:
            out[re.sub(r"<[^>]+>", "", row)] = {"href": htmllib.unescape(re.search(r'href="([^"]+)"', row).group(1))}
    return out


def _state(hub, ref) -> str:
    return hub.records.read(*ref.split("/"))["status"]


# ------------------------------------------------------------------------------------------ where it is offered
@pytest.mark.parametrize("kind", ["table", "list", "tree"])
def test_the_state_of_a_listed_record_is_a_link_to_its_moves_where_the_list_is_changed_in_place(hub, kind):
    ref = _repair(hub, "mending")
    tree = {"where": "record.name != ''"} if kind != "tree" else {}
    said = {**SAID, **tree, "kind": kind}
    if kind == "tree":
        doc = {**REPAIR, "parent": "above", "field": [*REPAIR["field"], {"name": "above", "type": "reference", "target": ["Repair"]}]}
        hub.approve(hub.member("finn"), "type", "Repair", hub.propose("type", hub.member("una"), json.dumps(doc), "in a tree")["version"])
    d = shown(hub, "una", **said)
    assert _links(html(hub, "una", d)) == [(ref, "Being mended")]
    assert not _links(html(hub, "una", d, live=False))                                    # the editor's preview moves nothing
    assert not _links(html(hub, "una", shown(hub, "una", **{**said, "edit": False})))     # a list that only shows


def test_it_is_no_link_for_who_may_move_none_nor_where_nothing_leads_on(hub):
    ref = _repair(hub, "mending")
    una = hub.member("una")
    app = App(hub, dev=False)
    drawn = lambda who, r: app.state_link(hub.member(who), hub.record_type("Repair"), r, hub.records.read(*r.split("/")), "x", "/")  # noqa: E731
    assert _links(drawn("una", ref)) and drawn("dock-portal", ref).startswith("<a") is hub.may_write(hub.member("dock-portal"), "Repair")
    claims = shown(hub, "kit", kind="list", type="Repair", columns=["name", "status"], edit=True)
    assert _links(html(hub, "kit", claims))   # kit works on the yard's repairs
    passed = _repair(hub, "mending")
    mel = hub.add_member(una, {"id": "ned", "name": "Ned Harris", "kind": "person", "roles": ["dock-office"]})
    hub.move_record(mel, passed, "passed", signature={"meaning": "Passed"})
    assert drawn("una", passed) == "x"        # nothing leads on from there
    hub.delete_record(una, ref, "made twice")
    assert drawn("una", ref) == "x"


def test_a_list_changed_in_place_may_show_the_state_alone(hub):
    one = {"type": "Repair", "columns": ["status"], "edit": True}
    assert not view_of(hub, {"kind": "table", **one})[1] and not view_of(hub, {"kind": "table", **SAID})[1]
    assert "none of its columns" in view_of(hub, {**one, "kind": "table", "columns": ["owned_by"]})[1][0]
    assert "edit is for a table, a list or a tree of records" in view_of(hub, {**one, "kind": "count"})[1][0]


# ------------------------------------------------------------------------------------------ what it says
def test_the_menu_has_what_may_be_done_now_and_what_may_not_with_why(hub, server):  # noqa: F811
    ref = _repair(hub, "mending")
    got = _menu(server, hub, "una", ref)
    assert list(got) == ["Put it back", "Finish it…", "Pass it"]
    assert got["Put it back"] == {"to": "waiting", "_ask": "1", "_version": str(hub.record_version(ref)), "_back": "/views/yard"}
    assert got["Finish it…"]["href"] == f"/records/{ref}/move?to=mended&_back=%2Fviews%2Fyard"   # it asks for the cause
    assert "Dock office" in got["Pass it"]["why"]
    assert list(_menu(server, hub, "una", _repair(hub))) == ["Start it"]


def test_a_record_out_of_the_reader_s_reach_has_no_menu(hub, server):  # noqa: F811
    ref = _repair(hub)
    assert call(server, "GET", f"/records/{ref}/moves", token(hub, "kit"))[0] == 200
    finn = hub.member("finn")
    vault = next(f"Basin/{b['id']}" for b in hub.records.search("Basin", limit=None) if b["name"] == "Vault")
    hidden = f"Repair/{hub.create_record(finn, 'Repair', {'name': 'Mend the lock', 'owned_by': vault})['id']}"
    code, page = call(server, "GET", f"/records/{hidden}/moves", token(hub, "kit"))
    assert code == call(server, "GET", f"/records/{hidden}", token(hub, "kit"))[0] == 403 and "Mend the lock" not in page   # as its page is
    assert call(server, "GET", "/records/Repair/none/moves", token(hub, "kit"))[0] == 404


# ------------------------------------------------------------------------------------------ made
def test_what_the_menu_sends_moves_the_record_and_comes_back_to_the_list(hub, server):  # noqa: F811
    ref = _repair(hub)
    form = _menu(server, hub, "una", ref)["Start it"]
    app, una = App(hub, dev=False), hub.member("una")
    app._local.me = una
    req = {"me": una, "query": {}, "path": "/", "headers": {}}
    with pytest.raises(Redirect) as went:
        app._post_move(req, hub.record_type("Repair"), ref, form)
    assert went.value.to == "/views/yard" and _state(hub, ref) == "mending"
    hub.update_record(una, ref, {"name": "Mend the big crane"})
    old = {**form, "to": "waiting"}   # drawn before someone changed the record: refused, and it stays
    with pytest.raises(Rendered) as no:
        app._post_move(req, hub.record_type("Repair"), ref, old)
    assert no.value.code == 409 and _state(hub, ref) == "mending"
