"""Work about a record that somebody is on no View list for is in no list of work of theirs, unless it is theirs or they may take it
(``visibility.of_kind_unread``): the list of the standard permission specification keeps it off as another specification's does. Asked in
one place by the inbox, the queue, the board, a view's work, MCP, an agent's queue and the item's own address."""
import json
import re

import pytest

from conftest import M, off_the_list, tree_org
from dmstree import open_run, package, ref, space, take_off_gate
from nova import mcp
from nova import views as viewmod
from nova.web.server import App
from test_web import token

TYPES = ("DocumentPackage", "Template")
TITLE = "Quarry purchase"


@pytest.fixture
def package_work(hub):
    """A package of Rana's in a space everybody reads, and its work, which waits with her."""
    tree_org(hub)
    take_off_gate(hub, "dms-package")
    p = ref(package(hub, TITLE, space(hub, "Plain"), "rana"))
    return hub, p, open_run(hub, "dms-package", p)["item"]


def lists(hub, who: str, item: str) -> dict[str, str | None]:
    """What each list of work says of the item to ``who``, and its own address: its row, "" where a page only links it; None where it is not."""
    app, me, head = App(hub, dev=False), M(hub, who), {"authorization": f"Bearer {token(hub, who)}"}
    get = lambda path: app.handle("GET", path, head, b"")  # noqa: E731
    rows = lambda items: next((json.dumps(i) for i in items if i["id"] == item), None)  # noqa: E731
    out = {p: rows(json.loads(get(p)[2])["items"]) for p in ("/api/queue", "/api/inbox", "/api/inbox?all=1")}
    out["mcp"] = rows(mcp.call_tool(hub, "core", me, "list_inbox", {})["structuredContent"]["items"])
    one, wrong = viewmod.widget({"kind": "table", "source": "items", "columns": [{"path": "row.work"}, {"path": "row.run_title"}]}, 0)
    assert not wrong, wrong
    got = json.dumps(viewmod.compute(hub, me, viewmod.View(id="t", title="T", widgets=[one]))[0], default=str)
    out["a view"] = got if item in got else None
    out["the board"] = "" if f"/items/{item}" in get("/board")[2].decode() else None
    out["its address"] = "" if get(f"/items/{item}")[0] in (200, 303) else None
    return out


def shown(got: dict) -> set[str]:
    return {k for k, v in got.items() if v is not None}


def test_work_on_a_record_not_read_is_in_no_list_and_at_no_address(package_work, monkeypatch):
    hub, p, item = package_work
    before = lists(hub, "noor", item)
    assert {"a view", "/api/queue"} <= shown(before)   # she may take none of it, and is not kept from a package
    off_the_list(hub, monkeypatch, TYPES, "noor")
    assert hub.may_read(M(hub, "noor"), "Document") and not hub.may_read(M(hub, "noor"), TYPES[0])
    assert shown(lists(hub, "noor", item)) == set()
    assert shown(lists(hub, "sam", item)) >= {"a view", "/api/queue"}   # it is asked of each reader


def test_whoever_has_it_or_may_take_it_is_given_it_with_the_record_not_named(package_work, monkeypatch):
    hub, p, item = package_work
    assert TITLE in lists(hub, "rana", item)["/api/inbox"]
    hub.update_record(M(hub, "rana"), p, {"status": "review"})
    off_the_list(hub, monkeypatch, TYPES, "rana", "amara", "noor")
    for_the_group = lists(hub, "amara", item)   # to be approved by any of the document controllers
    assert hub.engine.eligibility(M(hub, "amara"), hub.engine.item(item))[0]
    assert None not in for_the_group.values() and not [k for k, v in for_the_group.items() if TITLE in v], for_the_group
    assert shown(lists(hub, "noor", item)) == set()
    hub.engine.claim(M(hub, "amara"), item)
    hers = lists(hub, "amara", item)
    assert None not in hers.values() and not [k for k, v in hers.items() if TITLE in v], hers


def test_whoever_may_give_it_to_somebody_sees_that_it_waits_and_not_on_which_record(package_work, monkeypatch):
    hub, p, item = package_work
    hub.update_record(M(hub, "rana"), p, {"status": "review"})
    off_the_list(hub, monkeypatch, TYPES, "rana", "noor")
    may = [who for who in ("rana", "noor") if hub.engine.may_reassign(M(hub, who), hub.engine.item(item))]
    assert may == ["rana"] and not hub.engine.eligibility(M(hub, "rana"), hub.engine.item(item))[0]
    hers = lists(hub, "rana", item)
    assert {"a view", "/api/queue", "its address"} <= shown(hers) and not [k for k, v in hers.items() if v and TITLE in v], hers
    assert shown(lists(hub, "noor", item)) == set()


def test_what_was_finished_on_such_a_record_is_not_on_the_board_either(package_work, monkeypatch):
    hub, p, item = package_work
    hub.db.items.set(item, {"status": "done"})
    assert lists(hub, "noor", item)["the board"] is not None
    off_the_list(hub, monkeypatch, TYPES, "noor")
    assert lists(hub, "noor", item)["the board"] is None and lists(hub, "sam", item)["the board"] is not None
    page = lambda: App(hub, dev=False).handle("GET", "/board", {"authorization": f"Bearer {token(hub, 'noor')}"}, b"")[2].decode()  # noqa: E731
    counted = lambda: re.findall(r"[^<>]*(?:is|are) not shown\.", page())  # noqa: E731
    there = counted()
    hub.db.items.set(item, {"status": "cancelled"})   # (what was cancelled is no card for anybody)
    assert counted() == there                         # so nothing said that there was one more


def test_the_list_of_the_records_own_specification_is_the_one_asked(package_work, monkeypatch):
    """A type somebody reads elsewhere, under another specification, is not read here for that."""
    hub, p, item = package_work
    monkeypatch.setattr(hub, "may_everywhere", lambda *a: False)
    asked = []
    monkeypatch.setattr(hub, "listed", lambda me, act, what, **k: asked.append((act, what)) or what != p)
    assert hub.closed_record(M(hub, "noor"), p) and asked == [("view", p)]
    assert not hub.closed_record(M(hub, "noor"), "Document/x") and not hub.closed_record(M(hub, "noor"), "Unknown/x")


@pytest.mark.parametrize("closed", [False, True])
def test_the_lists_ask_the_database_nothing_more_for_each_row(package_work, monkeypatch, closed):
    """Asked of each of nine rows and more, from what the list has read already, whether the type is open to the reader or shut."""
    from nova import restrictions, visibility
    from nova.web import server
    hub, _, _ = package_work
    where = space(hub, "Yard")
    for n in range(8):
        package(hub, f"{TITLE} {n}", where, "rana")
    if closed:
        off_the_list(hub, monkeypatch, TYPES, "noor")
    monkeypatch.setattr(restrictions, "_TTL", float("inf"))   # (read again every couple of seconds of real time: not between two counts)
    app, head, kind = App(hub, dev=False), {"authorization": f"Bearer {token(hub, 'noor')}"}, type(hub.db.items.c)

    def asked(path) -> int:
        app.handle("GET", path, head, b"")
        n = []
        with monkeypatch.context() as m:
            for name in ("find", "aggregate", "count_documents"):
                real = getattr(kind, name)
                m.setattr(kind, name, lambda self, *a, _real=real, **k: (n.append(1), _real(self, *a, **k))[1])
            assert app.handle("GET", path, head, b"")[0] == 200
        return len(n)
    paths = ("/api/queue", "/api/inbox?all=1", "/", "/board")
    now = {p: asked(p) for p in paths}
    for module in (visibility, server):
        monkeypatch.setattr(module, "of_kind_unread", lambda *a, **k: False)
    without = {p: asked(p) for p in paths}
    assert all(now[p] <= without[p] + 2 for p in paths), (now, without)
