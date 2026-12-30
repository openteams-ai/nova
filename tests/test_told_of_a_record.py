"""What a page, a tool or a card says beside something else of a record its reader may not open: nothing, or that there is one of its
kind. Each asks ``Hub.may`` about the record (``nova/permissions.py``), not only whether it is in their reach."""
import pytest

from conftest import M
from nova import mcp
from nova.web.server import App
from dmstree import in_force
from test_dms_left_blank import WHY, blank, dms, parts  # noqa: F401 - dms is a fixture
from test_kept_in_a_place import places, quote  # noqa: F401 - places is a fixture


@pytest.fixture
def pages(places):  # noqa: F811
    hub, at = places
    kept, key = quote(hub, at["space"])
    return App(hub, dev=False), hub, kept, key


def test_a_page_names_a_record_beside_another_only_to_who_may_open_it(pages, monkeypatch):
    app, hub, kept, key = pages
    said = {}
    for who in ("jo", "rana"):
        me = M(hub, who)
        monkeypatch.setattr(app, "reader", lambda me=me: me)
        said[who] = {"seen": bool(app._seen(me, kept)), "value": app._ref_html(me, kept), "family": app._family_link(kept, me=me),
                     "scope": app._with_scope("Crate 1", {"at": {"reference": kept}}, {"type": "reference", "path": "at"}),
                     "work": app._about_state(me, {"record": kept})}
    title = hub.title(hub.records.read(*kept.split("/", 1)))
    assert said["jo"] == {"seen": False, "value": '<span class="muted">Quote you may not open</span>', "family": "", "scope": "Crate 1", "work": None}
    got = said["rana"]
    assert got["seen"] and got["work"][1] == "open" and got["scope"] == f"Crate 1 ({title})"
    assert all(kept.split("/")[1] in got[x] and title in got[x] for x in ("value", "family"))


def test_a_card_leaves_out_a_row_about_a_record_its_reader_may_not_open(pages, monkeypatch):
    app, hub, kept, key = pages
    at = hub.records.read(*kept.split("/", 1))["owned_by"]["reference"]
    shown = {"title": "Beside it", "rows": [{"ref": kept, "text": f"{key} by name"}, {"ref": at, "text": "The place"}, {"text": "No record"}]}
    monkeypatch.setattr(hub.pack, "panels", {"t.beside": {"of": "Space", "show": lambda *a: shown}})
    card = {who: "".join(app._side_panels({}, M(hub, who), at, hub.record_type("Space"), {})) for who in ("jo", "rana")}
    assert [("by name" in c, kept in c, "The place" in c, "No record" in c) for c in card.values()] == [(False, False, True, True), (True, True, True, True)]


REMARK = {"id": "Remark", "key": "RMK", "label": "Remark", "plural": "Remarks", "scheme": "documents", "title": "{title}",
          "field": [{"name": "title", "required": True}, {"name": "of", "type": "reference", "target": ["Customer"], "rel": "subject"}]}


def test_a_search_about_a_record_one_may_not_open_answers_as_for_one_that_is_not_there(pages, monkeypatch):
    app, hub, kept, key = pages
    in_force(hub, REMARK)
    whom = "Customer/" + hub.create_record(M(hub, "jo"), "Customer", {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1990-02-03"})["id"]
    hub.create_record(M(hub, "sam"), "Remark", {"title": "Ask again in May", "of": {"reference": whom}})

    def ask(who: str, about: str) -> dict:
        me = M(hub, who)
        sid = next(s["id"] for s in mcp.servers(hub) if any(x["name"] == "search_remark" for x in mcp.tools(hub, s["id"], me)))
        return mcp.call_tool(hub, sid, me, "search_remark", {"about": about})
    assert "Ask again in May" in str(ask("jo", whom))
    lists_of(hub, monkeypatch, whom)
    said, none = ask("jo", whom), ask("jo", "Customer/not-there")
    assert said.get("isError") and "there is no Customer/not-there" in str(none) and str(said).replace(whom, "it") == str(none).replace("Customer/not-there", "it")
    assert "Ask again in May" in str(ask("sam", whom))


def lists_of(hub, monkeypatch, *refs: str) -> None:
    """The records ``refs`` go by the lists of the quotes, which Jo is not on and Sam is, and every other record by its type's."""
    real = type(hub).lists_for

    def lists_for(self, rtype, where=None, reach=None):
        r = f"{where['resourceType']}/{where.get('id')}" if isinstance(where, dict) else where
        return "scheme:workshop-billing" if r in refs else real(self, rtype, where, reach)
    monkeypatch.setattr(type(hub), "lists_for", lists_for)


def test_whoever_decides_on_a_package_is_told_of_the_documents_they_may_open(dms, monkeypatch):  # noqa: F811
    h = dms
    pkg, cover, costs = parts(h, required=False)
    blank(h, cover)
    h.set_roles(M(h, "rana"), "amara", [*M(h, "amara")["roles"], "workshop-billing"])
    run = {"id": "r", "workflow_id": "an-edge", "version": 1, "title": "An edge", "record": pkg, "started_by": "sam"}

    def told(who: str) -> str:
        me = M(h, who)
        card = h.pack.panels["dms.left-blank-in-package"]["show"](h, me, pkg, h.records.read(*pkg.split("/", 1)))
        return "\n".join([*h.pack.providers["dms-still-to-fill"](h.engine, run, None, me), str(card)])
    whole = told("jo")
    assert WHY in whole and h.key_of(cover) in whole and h.key_of(costs) in whole and "1 of the 2 documents" in whole
    lists_of(h, monkeypatch, cover, costs)
    said = told("jo")   # that there are some, and nothing of them
    assert WHY not in said and "documents it holds that are not named here" in said and told("amara") == whole
    assert not any(h.key_of(r) in said for r in (cover, costs)) and "2 documents" not in said
