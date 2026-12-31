"""The neutral boatyard with spaces that hold folders, documents and tasks, for the tests of the left panel (``nova/panel.py``). All invented.

Everybody at the yard works in its spaces; Una and Finn lead it, Bo is a shipwright, Mel works in the dock office. Its agent reads the
spaces and their tasks and no document; the portal's account reads nothing. ``Harbour project`` holds two folders
(Contracts, with one document and a folder in it, and Reports), a document of its own, two tasks, the first with one under it, and a view of its own.
``Office manual`` holds one document, ``Empty shelf`` nothing."""
from __future__ import annotations

import html
import json
import re

from conftest import M, snapshot_onto
from nova.panel import Here, Node
from tasks_yard import EVERY, a_yard


def ref(rec: dict) -> str:
    return f"{rec['resourceType']}/{rec['id']}"


def at(place: str) -> dict:
    return {"reference": place}


def space(hub, name: str, who: str = "una", **says) -> str:
    from specs import picking   # (here: ``specs`` imports tests that import this)
    return ref(hub.create_record(M(hub, who), "Space", {**hub.space_defaults("Space"), "name": name, **picking(hub, says)}))


def folder(hub, title: str, place: str, who: str = "una") -> str:
    up = {"parent": at(place)} if place.startswith("DocumentFolder/") else {}
    return ref(hub.create_record(M(hub, who), "DocumentFolder", {"title": title, "owned_by": at(place), **up}))


def document(hub, title: str, place: str, who: str = "una") -> str:
    up = {"parent": at(place)} if place.startswith("DocumentFolder/") else {}
    return ref(hub.create_record(M(hub, who), "Document", {"title": title, "owned_by": at(place), **up}))


def task(hub, title: str, place: str, who: str = "una") -> str:
    return ref(hub.create_record(M(hub, who), "Task", {"title": title, "owned_by": at(place)}))


def view(hub, title: str, space: str | None, who: str = "una") -> str:
    """A view of a space, or, of None, of the whole organization, by its id: the tasks there."""
    vid = title.lower().replace(" ", "-")
    doc = {"id": vid, "title": title, "widget": [{"kind": "table", "title": title, "type": "Task", "columns": ["title"]}]}
    hub.save_view(M(hub, who), json.dumps(doc), space=space)
    return vid


def _build(hub) -> dict[str, str]:
    y = {}
    for name in ("Harbour project", "Office manual", "Empty shelf"):
        y[name] = space(hub, name)
    y["Contracts"] = folder(hub, "Contracts", y["Harbour project"])
    y["Older"] = folder(hub, "Older", y["Contracts"])
    y["Reports"] = folder(hub, "Reports", y["Harbour project"])
    y["Lease"] = document(hub, "Lease", y["Contracts"])
    y["Notes"] = document(hub, "Notes", y["Harbour project"])
    y["Handbook"] = document(hub, "Handbook", y["Office manual"])
    y["Dredge"] = task(hub, "Dredge", y["Harbour project"])
    y["Hire a boat"] = task(hub, "Hire a boat", y["Dredge"])
    y["Paint"] = task(hub, "Paint", y["Harbour project"])
    y["due"] = view(hub, "Due this month", y["Harbour project"])
    return y


def a_hub(tmp_path_factory, monkeypatch):
    """The yard as it is installed, with nothing in it."""
    def edit(doc):
        doc["requires"] = ["tasks", "dms"]
        doc["access"]["schemes"]["documents"] = dict(EVERY)
        for kept in ("spaces", "tasks"):   # the yard's agent, a shipwright, reads the spaces and their tasks, and no document
            doc["access"]["schemes"][kept]["view"] = ["everyone", "shipwright"]
        doc["groups"] += [{"id": g, "name": n, "description": f"{n}s"} for g, n in (("document-author", "Document author"), ("document-controller", "Document controller"))]
        next(m for m in doc["members"] if m["id"] == "una")["groups"] += ["document-author", "document-controller"]
    return a_yard(tmp_path_factory, monkeypatch, edit=edit, key="panel-yard")


def yard(hub) -> dict[str, str]:
    """The refs of what is in it, by name; ``due``: the id of the view."""
    return snapshot_onto(hub, "panel-yard-filled", _build)


def words(hub, node: Node) -> str:
    if node.what in ("space", "record"):
        return hub.title(node.rec)
    if node.what == "view":
        return node.view.title
    return node.page if node.what == "page" else hub.record_type(node.type).plural


def drawn(hub, nodes: list[Node]) -> list:
    """The lines of the panel as words: a line that is open is ``[its words, {heading: what is under it}]``, one that opens ends in ``+``."""
    out = []
    for n in nodes:
        said = words(hub, n) + ("+" if n.holds and n.parts is None else "")
        out.append(said if n.parts is None else [said, {h: drawn(hub, rows) for h, rows in n.parts}])
    return out


def panel(hub, who: str, here: Here | None = None) -> list:
    got = hub.panel(M(hub, who), here)
    return drawn(hub, got.spaces)


__all__ = ["Here", "a_hub", "document", "drawn", "folder", "panel", "ref", "space", "task", "view", "words", "yard"]


def said(markup: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", markup)).strip()


def entries(page: str) -> list[str]:
    """What the first column of a page lists beside its spaces."""
    side = re.search(r'<aside class="side".*?</aside>', page, re.S)[0]
    return [said(x) for x in re.findall(r'<span class="nav-t">(.*?)</span>', side, re.S)]


def spaces_in(page: str) -> list[str]:
    """The spaces the left panel of a page lists."""
    out, depth = [], 0
    for opens, closes, title in re.findall(r'(<li\b)|(</li>)|<span class="ot-title">(.*?)</span>', page.split('<ul class="ot-list ot-top"', 1)[1].split("</aside>", 1)[0], re.S):
        depth += bool(opens) - bool(closes)
        if title and depth == 1:
            out.append(said(title))
    return out


def marked(page: str) -> list[str]:
    """The addresses of the lines the left panel marks as those of the page."""
    return re.findall(r'<a class="ot-name[^"]*" href="([^"]+)"[^>]* aria-current="?page', page)
