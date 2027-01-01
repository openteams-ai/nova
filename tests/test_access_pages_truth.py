"""The access pages tell the truth (nova/web/access_pages.py, nova/access_edit.py): a workflow its record or another workflow starts
is not warned of as one nobody may start; an exit with no list of its own names the groups of its type's Move list, in both views and
on its tab; an exit Nova takes itself is not listed as one a person takes; the person's and the group's view of one member agree
(an agent is in no group's Everyone); the Access tabs are read by whoever may read /settings/access and no one else; and the page
tells like things apart."""
import re
from types import SimpleNamespace

import pytest

from conftest import M, snapshot_hub  # noqa: F401
from nova import schema
from nova.web.server import App
from station import firm  # noqa: F401  (the field station on document control, built once)

FORM = {"content-type": "application/x-www-form-urlencoded"}
SAME_AS_ACCESS = "Who may do what is read by the policy owners and the people who manage members"


def _get(hub, mid, path):
    code, _, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", **FORM}, b"")
    return code, body.decode()


def _text(page: str) -> str:
    import html
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page)))


def _no_own_list(hub, wid, edge):
    """Take the list off one exit, as an organization that wrote none for it has it."""
    hub.authz.delete([(f"exit:{wid}/{edge}", "taker", f"group:{g}#member") for g in hub.exit_groups(wid, edge)])
    hub._defs.pop(("exit takers",), None)


# ------------------------------------------------------------------------------------------ F1: who starts a workflow
def test_a_workflow_its_record_starts_is_not_one_nobody_may_start(firm):  # noqa: F811
    for wid in ("dms-document", "station-pack"):
        wf = firm.workflow(wid)[0]
        assert wf.record and not firm.starts_by_hand(wf) and firm.start_warning(wf, []) is None
        assert firm.workflow_lists(wid)["start"] == []
        assert "Nobody may start" not in _text(_get(firm, "sophie", f"/workflows/{wid}/access")[1])
    assert not [w for w in firm.access_warnings() if w.startswith("Nobody may start")]
    # the submission of an empty list says so no more than the page does
    row = firm.propose_access(M(firm, "sophie"), ("workflow", "dms-document"), {"start": ["director"], "exits": {}})
    assert "Take care" not in " ".join(firm._access_words(row)["lines"])


def test_a_workflow_another_workflow_starts_is_not_one_nobody_may_start_and_a_hand_started_one_is(firm, monkeypatch):  # noqa: F811
    asked = lambda *steps: [{"workflow": SimpleNamespace(steps=list(steps))}]   # noqa: E731
    hand = SimpleNamespace(id="by-hand", title="By hand", event=None, schedule=None, for_each=None, record=None, new_record={})
    starter = SimpleNamespace(action="workflow.start", params={"workflow": "by-hand"})
    other = SimpleNamespace(action="record.update", params={"workflow": "by-hand"})
    monkeypatch.setattr(firm, "workflows", lambda: asked(other))
    assert firm.starts_by_hand(hand) and "Nobody may start By hand" in firm.start_warning(hand, [])
    assert firm.start_warning(hand, ["director"]) is None
    monkeypatch.setattr(firm, "workflows", lambda: asked(other, starter))
    assert not firm.starts_by_hand(hand) and firm.start_warning(hand, []) is None
    for how in ({"event": "x"}, {"schedule": "hourly"}, {"for_each": "Job"}):
        monkeypatch.setattr(firm, "workflows", lambda: asked(other))
        assert not firm.starts_by_hand(SimpleNamespace(**{**vars(hand), **how}))


# ------------------------------------------------------------------------------------------ F2: an exit with no list of its own
def test_an_exit_with_no_list_names_its_types_move_list_on_its_tab_and_in_both_views(firm):  # noqa: F811
    _no_own_list(firm, "dms-document", "approve")
    assert firm.move_groups("Document") == ["document-controller", "document-author"]
    page = _text(_get(firm, "sophie", "/workflows/dms-document/access")[1])
    block = page[page.index("Exit from In review: Approve"):page.index("Exit from In review: Return to the author")]
    assert "Document controller" in block and "Document author" in block and "the type's Move list" in block
    assert "nobody" not in block
    other = page[page.index("Exit from Draft: Send for review"):page.index("Exit from In review: Approve")]
    assert "With no group chosen" not in other and "Move list" not in other      # an exit with a list of its own says nothing of it
    # so do the ways somebody takes by hand that have no list of their own, which the type's Move list has always covered
    said = [page[:m.start()].rsplit("Exit from ", 1)[1].split(" From ", 1)[0] for m in re.finditer("With no group chosen", page)]
    assert said == ["In review: Approve", "Draft: Propose superseding it", "Draft: Discard draft"]
    # a way that is limited to some says to whom, beside that sentence; one that is not says nothing of it
    discard = page[page.index("Exit from Draft: Discard draft"):]
    discard = discard[:discard.index("may take it.")]
    assert "Only its owner or the Document controller group or the Director group" in discard and "Exit from " not in discard[10:]
    assert "may take it." not in block
    # a policy owner's form has the groups in its hint and nothing ticked
    form = _get(firm, "sophie", "/workflows/dms-document/access")[1]
    hint = re.search(r"Exit from In review: Approve.*?</fieldset>", form, re.S).group(0)
    assert "Document controller, Document author." in _text(hint) and "checked" not in hint
    # one who manages members and owns no policy reads it, with no form: the groups are said by name
    firm.authz.write([("organization:main", "member_admin", "group:station-member#member")])
    assert firm.can(M(firm, "chloe"), "member_admin", "organization:main") and not firm.is_policy_owner(M(firm, "chloe"))
    read = _get(firm, "chloe", "/workflows/dms-document/access")[1]
    assert 'method="post"' not in read[read.index('<main id="main"'):]   # what the page is about: the left panel has a pin of the reader's own
    shown = re.search(r"Exit from In review: Approve.*?</div>", read, re.S).group(0)
    assert "Document controller" in _text(shown) and "Document author" in _text(shown) and "(the type's Move list)" in _text(shown)
    assert "nobody" not in _text(shown)
    # both views mark it the same
    for who, path in (("ethan", "/settings/access?by=person&id=ethan"), ("document-controller", "/settings/access?by=group&id=document-controller")):
        row = re.search(r'<tr><th scope="row"><a href="/workflows/dms-document/access">.*?</tr>', _get(firm, "sophie", path)[1], re.S).group(0)
        assert "from In review: Approve (by the Move list)" in _text(row), who
        assert "from In review: Return to the author (by the Move list)" not in _text(row)   # that one lists its own group


def test_an_exit_nova_takes_itself_is_not_listed_as_taken_by_a_person(firm):  # noqa: F811
    exits = {x["id"]: x for x in firm.workflow_lists("dms-document")["exits"]}
    assert exits["revised"]["automatic"] and not exits["approve"]["automatic"]
    page = _text(_get(firm, "sophie", "/workflows/dms-document/access")[1])
    assert "Automatic exits" in page and "From Released: Revise" in page
    assert "Exit from Released: Revise" not in page            # no list to pick groups for: no group takes it
    # no view lists it among the exits a member or a group may take
    for who in ("priya", "ethan", "daniel"):
        row = next(w for w in firm.access_of_member(M(firm, who))["workflows"] if w["id"] == "dms-document")
        assert "revised" not in {x["id"] for x in row["exits"]}
    grow = next(w for w in firm.access_of_group("document-controller")["workflows"] if w["id"] == "dms-document")
    assert "revised" not in {x["id"] for x in grow["exits"]} and "approve" in {x["id"] for x in grow["exits"]}


# ------------------------------------------------------------------------------------------ F5: the two views agree
def _union(views):
    """What the member may do if they may do what any of the views says."""
    out = {"types": {}, "start": {}, "exits": {}, "org": {}}
    for v in views:
        for t in v["types"]:
            out["types"][t["id"]] = {a: out["types"].get(t["id"], {}).get(a, False) or t["can"][a] for a in t["can"]}
        for w in v["workflows"]:
            out["start"][w["id"]] = out["start"].get(w["id"], False) or w["start"]
            for x in w["exits"]:
                key = (w["id"], x["id"])
                out["exits"][key] = out["exits"].get(key, False) or x["can"]
        for p, ok in v["organization"].items():
            out["org"][p] = out["org"].get(p, False) or ok
    return out


def _agree(hub):
    for m in hub.members():
        if m["status"] != "active":
            continue
        if m["kind"] != "person" and any(p["kind"] == "person" for g in m["roles"] for p in hub.group_members(g)):
            continue   # a group of people and agents is read for its people: Everyone is not for the agent in it
        views = [hub.access_of_group(g) for g in m["roles"]] + ([hub.access_of_group("everyone")] if m["kind"] == "person" else [])
        want, got = _union(views), _union([hub.access_of_member(m)])
        assert got["types"] == want["types"], m["id"]
        assert got["start"] == want["start"], m["id"]
        assert got["exits"] == want["exits"], m["id"]
        assert {p: v for p, v in got["org"].items()} == want["org"], m["id"]


def test_a_members_page_and_their_groups_pages_agree_in_the_station(firm):  # noqa: F811
    _agree(firm)


def test_a_members_page_and_their_groups_pages_agree_in_the_workshop(hub):
    _agree(hub)


def test_everyone_never_covers_a_group_of_agents(firm):  # noqa: F811
    assert [m["kind"] for m in firm.group_members("scout")] == ["agent"]
    lists = firm.scheme_lists(firm.record_type("UserGroup").data_class)
    assert lists["view"] == ["everyone"]               # the list gives View to everyone, every person, and names no agent group
    group = {t["id"]: t["can"] for t in firm.access_of_group("scout")["types"]}
    agent = {t["id"]: t["can"] for t in firm.access_of_member(M(firm, "scout"))["types"]}
    assert not group["UserGroup"]["view"] and group["UserGroup"] == agent["UserGroup"]
    # the scout reads the spaces because the overlay names its group there, not because everyone does
    assert group["Space"]["view"] and "scout" in firm.scheme_lists(firm.record_type("Space").data_class)["view"]
    person = {t["id"]: t["can"] for t in firm.access_of_group("document-author")["types"]}
    assert person["Space"]["view"]             # for a group of people it still counts


# ------------------------------------------------------------------------------------------ F8: who reads the Access tabs
def test_the_access_tabs_are_read_by_whoever_may_read_the_access_page_and_by_no_one_else(firm):  # noqa: F811
    paths = ("/workflows/dms-document/access",)
    for who in ("sophie", "daniel"):   # the policy owners
        assert _get(firm, who, "/settings/access")[0] == 200
        assert all(_get(firm, who, p)[0] == 200 for p in paths)
    for who in ("chloe", "jacob", "scout"):
        code, page = _get(firm, who, "/settings/access")
        assert code == 403 and SAME_AS_ACCESS in page
        for p in paths:
            code, tab = _get(firm, who, p)
            assert code == 403 and SAME_AS_ACCESS in tab, (who, p)
    # the page of a type or a workflow offers the tab only to those who may read it
    # a type has no such tab (#782): its old address leads to its page
    for who in ("sophie", "chloe"):
        assert _get(firm, who, "/define/types/Document/access")[0] == 303
        assert 'href="/define/types/Document/access"' not in _get(firm, who, "/define/types/Document")[1]
    assert 'href="/workflows/dms-document/access"' in _get(firm, "sophie", "/workflows/dms-document")[1]
    assert 'href="/workflows/dms-document/access"' not in _get(firm, "chloe", "/workflows/dms-document")[1]


# ------------------------------------------------------------------------------------------ F10: polish
def test_two_types_with_one_label_are_told_apart(firm, monkeypatch):  # noqa: F811
    labels = [t["label"] for t in firm.access_of_member(M(firm, "sophie"))["types"]]
    assert len(labels) == len(set(labels)) and "GIS pack" in labels       # alone, a label says nothing more
    # a kind that takes the label of the type it is a kind of (as an organization may word it) names its id too
    monkeypatch.setattr(firm.record_type("SitePack"), "label", "Document package")
    labels = [t["label"] for t in firm.access_of_member(M(firm, "sophie"))["types"]]
    assert len(labels) == len(set(labels))
    assert "Document package (SitePack)" in labels and "Document package (DocumentPackage)" in labels
    assert "Space" in labels             # one that is alone says nothing more


def test_exit_help_keeps_the_written_case_of_a_state_and_an_exit_label_carries_its_state(firm):  # noqa: F811
    page = _text(_get(firm, "sophie", "/workflows/station-pack/access")[1])
    assert "From With the QA reader to Management review." in page and "From Management review to With the QA reader." in page
    assert "the qa" not in page and "the Qa" not in page and "From with" not in page
    assert "Exit from With the QA reader: Send to management" in page


def test_the_groups_list_shows_the_name_once(firm):  # noqa: F811
    rt = firm.record_type("UserGroup")
    assert rt.title == "{name}" and [f["name"] for f in schema.list_columns(rt)] == []
