"""Nobody can open, find, count, change, move, comment on, make or delete anything more, or anything less, than before one
function answered for all of it (#682). ``tests/access_records_before.json`` is what each member of the test organization
could do with its records, found out by trying, with the code as it was before; the same table made now is the same.

A change that means to change who may do what says so by changing the table, and is read there. (The groups each person counts are one more
since Nova makes one itself, #773. Whoever may edit a record of a type with no states of its own moves it through the states of Nova's "plain"
workflow, #768. Whoever may edit a document folder archives it and brings it back, as they could remove it, #768.)"""
import json
from pathlib import Path

import access_records
from conftest import M, dms_org, private
from dmstree import doc, folder, link, ref, template
from nova import permission_lines

LIST = {"title": "Documents", "kind": "table", "type": "Document", "columns": ["title"]}
BEFORE = Path(__file__).parent / "access_records_before.json"


def world(hub) -> tuple[dict, dict]:
    """The test organization with two spaces, one open and one private to Sam and the billing group, each with records on two
    levels and a view of its own; and, of every other type, its first record. ``(records by name, what is made in each place)``."""
    dms_org(hub)
    rana = M(hub, "rana")
    hub.set_roles(rana, "sam", ["document-author", "workshop-billing", "agent-sponsor"])
    first: dict[str, str] = {}
    # but what says who may do what: that is open to policy owners and to who manages members, which nobody could ask before (test_permission_pages.py)
    for event in hub.db.events.find({"action": "record.created"}, sort=[("seq", 1)], fields=["subject"]):
        rtype, _, rid = (event["subject"] or "").partition("/")   # the first one made, so the same one each time
        name = "Member" if rtype in hub.member_kind_types().values() else rtype   # (what every member's record was called)
        if name not in (*first, permission_lines.TYPE) and hub.record_type(rtype) is not None and hub.records.read(rtype, rid) is not None:
            first[name] = event["subject"]
    records, places = dict(first), {}
    for name in ("open", "private"):
        space = hub.create_record(rana, "Space", {"name": f"The {name} one", **hub.space_defaults("Space")})
        if name == "private":
            private(hub, space, ["rana", "sam"], ["workshop-manager"])
        inside = folder(hub, "rana", f"Plans, {name}", space)
        records |= {f"{name} space": ref(space), f"{name} folder": ref(inside),
                    f"{name} document": ref(doc(hub, "sam", f"Site plan, {name}", space)),
                    f"{name} document below": ref(doc(hub, "rana", f"Older plan, {name}", inside)),
                    f"{name} template": ref(template(hub, "rana", f"Plan pack, {name}", space))}
        records[f"view of the {name} space"] = ref(hub.create_record(rana, "View", view := {"name": f"Plans of the {name} one", "space": link(space), "widgets": [LIST]}))
        places[f"a view of the {name} space"] = ("View", {**view, "name": "Another"})
        places[f"a document in the {name} space"] = ("Document", {"title": "New plan", "owned_by": link(space)})
        places[f"a folder in the {name} folder"] = ("DocumentFolder", {"title": "New", "owned_by": link(inside), "parent": link(inside)})
    places["a view of the organization"] = ("View", {"name": "Everything", "sidebar": True, "widgets": [LIST]})
    places["a space"] = ("Space", {"name": "One more", **hub.space_defaults("Space")})
    return records, places


def differences(before: dict, now: dict) -> list[str]:
    """Each answer that isn't what it was, in words."""
    out = []
    for who in sorted(set(before) | set(now)):
        was, is_ = before.get(who) or {}, now.get(who) or {}
        for act in sorted(set(was) | set(is_)):
            for what in sorted(set(was.get(act) or {}) | set(is_.get(act) or {})):
                a, b = (was.get(act) or {}).get(what), (is_.get(act) or {}).get(what)
                if a != b:
                    out.append(f"{who}, {act}, {what}: was {a}, is {b}")
    return out


def test_every_member_may_do_with_every_record_what_they_could_before(hub):
    now = access_records.table(hub, *world(hub))
    if not BEFORE.exists():
        print("THE-TABLE " + json.dumps(now, sort_keys=True))
    assert BEFORE.exists(), "there is no table from before"
    assert differences(json.loads(BEFORE.read_text()), now) == []


def test_the_table_says_something_of_each_act_and_of_the_private_space():
    """The table isn't empty where it matters: each act was open to somebody and closed to somebody else, on one record at least, and
    the private space, and what is in it, was open to some who read documents and closed to others."""
    before = json.loads(BEFORE.read_text())
    everything = {name for who in before.values() for act in access_records.ACTS for name in (who.get(act) or {}).get("yes", [])}
    for act in access_records.ACTS:
        could = [set((acts.get(act) or {}).get("yes", [])) for acts in before.values()]
        assert set.union(*could) - set.intersection(*could), act
    assert {"private space", "private folder", "private document", "private document below"} <= everything
    opens = lambda name: {who for who, acts in before.items() if name in (acts.get("view") or {}).get("yes", [])}  # noqa: E731
    assert opens("private document") < opens("open document")
    assert {"sam", "rana"} <= opens("private document")


def test_a_chat_does_no_more_than_the_person_it_acts_for():
    table = json.loads(BEFORE.read_text())
    for who in [w for w in table if w.endswith(" by a chat")]:
        for act, may in table[who].items():
            if act in (*access_records.ACTS, "create"):
                person = table[who.removesuffix(" by a chat")].get(act) or {}
                assert set(may.get("yes", [])) <= set(person.get("yes", [])), (who, act)
