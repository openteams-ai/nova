"""A module hands a record type of its own over to another module in an upgrade (``hand_over`` in its [module],
``nova/type_handover.py``): the organization's records become the other type's in place, with their keys, history and signatures,
what the scheme's lists said goes with them, and each person may do exactly what they could before. Refused in words, with nothing
written, where that cannot be done.

Neutral fixtures. The ``files`` module keeps papers in boxes in dens; a den may be private to the people it lists. Its version 2 gives
the den away: it is the ``rooms`` module's Room. The ``tags`` module adds a colour to a den, and its code names it."""

import json
import secrets
import shutil
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import kept_by_schemes, M, private_to, TEST_URI
from nova import cli, query, remarks, schema, views
from nova import pack as packmod
from nova.hub import Denied, Hub, Invalid
from nova.store import client_for
from nova.type_handover import renamed_text
from oldhub import pinned
from test_module_added_pages import _get, _post
from test_restriction_masks import _lockbox, _no_directive_in_force
from test_rules import _file_of_ellen
from test_upgrade_whole import whole_or_not_at_all

ACTIONS = ("view", "create", "edit", "delete", "move")


def place(tid, label, key, scheme, **more):
    """A type whose private records, and all that is kept in them, are seen only by the people they list."""
    return {"id": tid, "extends": "Record", "key": key, "label": label, "plural": f"{label}s", "scheme": scheme, "title": "{name}",
            "members": {"field": "people", "restricted": "private", "roles": "groups"},
            "field": [{"name": "name", "label": "Name", "required": True}, {"name": "private", "label": "Private", "type": "boolean"},
                      {"name": "people", "label": "People", "type": "member", "list": True, "agents": False},
                      {"name": "groups", "label": "Groups", "type": "choice", "choices_from": "groups", "list": True}], **more}


def box(*owners):
    return {"id": "Box", "extends": "Folder", "owner": [*owners, "Box"], "key": "BOX", "label": "Box", "plural": "Boxes", "scheme": "papers",
            "title": "{title}", "parent": "parent",
            "field": [{"name": "title", "label": "Name", "required": True},
                      {"name": "parent", "label": "Box", "type": "reference", "target": ["Box"], "rel": "parent"}]}


def paper(*owners):
    return {"id": "Paper", "extends": "Record", "owner": [*owners, "Box"], "key": "PA", "label": "Paper",
            "plural": "Papers", "scheme": "papers", "title": "{title}",
            "field": [{"name": "title", "label": "Title", "required": True}],
            "signature": [{"meaning": "I have read this"}]}


def flow(tid):
    return {"id": "files-tidy", "title": "Tidy it", "summary": "Somebody looks through it.", "record": tid,
            "start": {"to": "looking", "label": "Tidy"},
            "state": [{"id": "looking", "label": "Looking", "tone": "active", "work": [
                          {"id": "look", "title": "Look through it", "kind": "task", "persons_only": True,
                           "fields": [{"name": "note", "type": "text"}]}]},
                      {"id": "looked", "label": "Looked through", "tone": "done", "terminal": True}],
            "edge": [{"id": "looked-at", "from": "looking", "to": "looked"}]}


def view(tid):
    return {"id": "files-places", "title": "Places", "summary": "Where papers are kept.", "nav": True,
            "widget": [{"kind": "count", "title": "Private", "type": tid, "where": "record.private == true"}]}


def note(tid):
    return {"id": "Tag", "extends": "Record", "key": "TAG", "label": "Tag", "plural": "Tags", "scheme": "tags", "title": "{word}",
            "field": [{"name": "word", "label": "Word", "required": True},
                      {"name": "of", "label": "Of", "type": "reference", "target": [tid], "rel": "about"}]}


GIVES = [{"to": "rooms", "types": {"Den": "Room"}, "schemes": {"dens": "rooms"}}]


def module(root, mid, version, requires=(), schemes=(), code=None, extends=None, hand_over=None, **definitions):
    d = root / mid
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    head = {"id": mid, "name": mid.title(), "version": str(version), "requires_core": "1", "requires": list(requires), "summary": "Of these tests."}
    (d / "module.json").write_text(remarks.dumps({"module": {**head, **({"hand_over": hand_over} if hand_over else {})},
                                                  "schemes": [{"id": s, "name": s.title(), "record_types": ts} for s, ts in schemes]}))
    for kind, ds in definitions.items():
        (d / kind).mkdir()
        for x in ds:
            (d / kind / f"{x['id']}.json").write_text(remarks.dumps(x))
    if extends:
        (d / "extends" / "types").mkdir(parents=True)
        (d / "extends" / "types" / f"{extends}.json").write_text(
            remarks.dumps({"field": [{"name": "colour", "label": "Colour", "type": "choice", "choices": ["red", "blue"]}]}))
    if code:
        (d / "pack.py").write_text(code)
    return d


CODE = 'KEPT = "{tid}"\n\n\ndef act_count(engine, run, step, params, actor):\n    return {{"summary": KEPT}}\n\n\nACTIONS = {{"tags.count": act_count}}\n'


def files_one(root, **den):
    module(root, "files", 1, schemes=[("dens", ["Den"]), ("papers", ["Box", "Paper"])],
           types=[place("Den", "Den", "DEN", "dens", **den), box("Den"), paper("Den")], workflows=[flow("Den")], views=[view("Den")])


def files_two(root, **more):
    module(root, "files", 2, requires=["rooms"], schemes=[("papers", ["Box", "Paper"])], hand_over=GIVES,
           **{"types": [box("Room"), paper("Room")], "workflows": [flow("Room")], "views": [view("Room")], **more})


def rooms(root, **room):
    module(root, "rooms", 1, schemes=[("rooms", ["Room"])], types=[place("Room", "Room", "RM", "rooms", **room)])


def shelf(tid="Shelf", key="SH"):
    return {"id": tid, "extends": "Record", "owner": ["Room"], "key": key, "label": tid, "plural": f"{tid}s", "scheme": "rooms", "title": "{name}",
            "field": [{"name": "name", "label": "Name", "required": True}]}


def rooms_with_shelves(root):
    """The rooms module with a type more, that is under the scheme of its rooms."""
    module(root, "rooms", 1, schemes=[("rooms", ["Room", "Shelf"])], types=[place("Room", "Room", "RM", "rooms"), shelf()])


def tags(root, version, tid="Den", code=CODE):
    module(root, "tags", version, requires=["files" if version == 1 else "files>=2"], schemes=[("tags", ["Tag"])], types=[note(tid)],
           extends=tid, code=code and code.format(tid=tid))


LISTS = {"dens": {"view": ["staff", "clerks"], "create": ["keepers"], "edit": ["keepers", "clerks"], "delete": ["keepers"], "move": ["keepers"]},
         "papers": {"view": ["staff"], "create": ["keepers", "clerks"], "edit": ["keepers", "clerks"], "delete": ["keepers"], "move": ["clerks"]},
         "tags": {a: ["keepers"] for a in ACTIONS}}


def overlay(tmp_path, version=1, requires=("files", "tags"), **words):
    d = tmp_path / "overlays" / "harbour"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    people = {"lee": ("Lee Fraser", ["keepers"]), "kai": ("Kai Murray", ["keepers"]), "mia": ("Mia Clark", ["staff"]),
              "tom": ("Tom Reid", ["clerks"]), "ann": ("Ann Hill", ["staff", "clerks"]), "joe": ("Joe Ross", [])}
    (d / "pack.json").write_text(remarks.dumps({
        "base": "base", "version": str(version), "requires": list(requires),
        "organization": {"requires_core": "1", "id": "harbour", "kind": "works", "name": "Harbour Works", "timezone": "America/Halifax",
                         "shortcuts": ["Den", "Paper"]},
        "groups": [{"id": g, "name": g.title(), "description": f"The {g}."} for g in ("keepers", "staff", "clerks", "readers")],
        "members": [*({"id": i, "name": n, "groups": g, **({"owner": True} if i in ("lee", "kai") else {})} for i, (n, g) in people.items()),
                    {"id": "helper", "kind": "agent", "name": "Reading agent", "sponsor": "lee", "groups": ["readers"],
                     "profile": {"model": "standin", "max_risk": "low", "skills": []}}],
        "access": {"organization": {"policy_owner": ["keepers"], "member_admin": ["keepers"]},
                   "schemes": {**LISTS, "dens": {**LISTS["dens"], "view": ["staff", "clerks", "readers"]}},
                   "workflows": {"files-tidy": {"start": ["keepers"], "exits": {"looked-at": ["staff"]}}}}, **words}))
    (d / "gates").mkdir()
    (d / "gates" / "named.json").write_text(remarks.dumps({"id": "named", "title": "The Den is named", "about": "record", "types": ["Den"],
                                                          "must": "record.name != ''", "message": "Name the Den first."}))
    return d


@pytest.fixture
def mods(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    d = tmp_path / "modules"
    d.mkdir()
    monkeypatch.setattr(packmod, "MODULES_DIR", d)
    files_one(d)
    tags(d, 1)
    return d


def organization(tmp_path, **words):
    d = overlay(tmp_path, **words)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    return Hub(tmp_path / "state")


def fill(h) -> dict:
    """An open den and a private one, each with a box in a box and papers at every depth; their refs by name."""
    lee, out = M(h, "lee"), {}
    for name, more in (("open", {}), ("closed", {"private": True, "people": ["lee", "ann"]}), ("ours", {"private": True, "groups": ["clerks"], "people": ["lee"]})):
        out[name] = made(h.create_record(lee, "Den", {"name": name.title(), "colour": "red", **more}))
        out[f"{name} box"] = made(h.create_record(lee, "Box", {"title": f"Box of {name}", "owned_by": {"reference": out[name]}}))
        out[f"{name} inner"] = made(h.create_record(lee, "Box", {"title": f"Inner box of {name}", "parent": {"reference": out[f"{name} box"]},
                                                                 "owned_by": {"reference": out[f"{name} box"]}}))
        for at in ("", " box", " inner"):
            out[f"{name}{at} paper"] = made(h.create_record(lee, "Paper", {"title": f"Paper {name}{at}", "owned_by": {"reference": out[name + at]}}))
    out["tag"] = made(h.create_record(lee, "Tag", {"word": "Old", "of": {"reference": out["closed"]}}))
    return out


def made(rec) -> str:
    return f"{rec['resourceType']}/{rec['id']}"


def now(ref: str) -> str:
    return ref.replace("Den/", "Room/")


def to_two(mods):
    """The versions this Nova comes with: the den is the rooms module's, and tags follows."""
    rooms(mods)
    files_two(mods)
    tags(mods, 2, "Room")


def upgrade(h, *, install=True):
    lee, kai = M(h, "lee"), M(h, "kai")
    if install:
        h.approve_module_code(kai, "rooms")
        h.install_module(lee, "rooms")
    for mid in ("files", "tags"):
        h.approve_module_code(kai, mid)
    return h.upgrade_module(lee, "files")


def may(h, refs) -> dict:
    """What each member may do with each of ``refs``: every way of asking says the same of what they see."""
    out, refs = {}, list(refs)
    for m in h.members():
        member, can, listed = M(h, m["id"]), {}, {}
        for t in {r.split("/")[0] for r in refs}:
            can[t] = sorted(a for a in ACTIONS if h.allowed(member, a, ("type", t)))
            listed[t] = {r["id"] for r in h.search_records(member, t, limit=None)
                         if not (r.get("meta") or {}).get("withheld")} if "view" in can[t] else ()
        for ref in refs:
            t, rid = ref.split("/")
            try:
                got = not (h.read_record(member, ref).get("meta") or {}).get("withheld")
            except Denied:
                got = False
            assert got == (rid in listed[t]), (m["id"], ref)
            out[m["id"], ref] = (can[t], got)
    return out


def everything(h):
    """All the database holds, to see that a refusal or a failure wrote nothing."""
    return {c: sorted(json.dumps(x, sort_keys=True, default=str) for x in h.db[c].find({})) for c in h.db.collections()
            if not c.startswith("_") and c not in ("fs.files", "fs.chunks")}


# ---------------------------------------------------------------------------------------------- the views
def widgets(den, tid="Den") -> list[dict]:
    """A widget for each place where a view can name the type ``tid``, or a record of it (``den``)."""
    return [{"kind": "count", "title": "Dens, each a Den", "type": tid, "where": "record.colour == 'red'"},
            {"kind": "table", "title": "In it", "type": "Paper", "where": f"record.owned_by under '{den}'", "columns": ["title"], "empty": "No Den here."},
            {"kind": "table", "title": "Of its type", "type": "Record", "where": f"record.type == '{tid}'", "columns": ["title", "type"]},
            {"kind": "list", "title": "Two types", "type": "Record", "where": f"record.type in ['{tid}', 'Tag']", "columns": ["title"]},
            {"kind": "board", "title": "To add to", "type": tid, "group_by": "colour", "add": tid},
            {"kind": "links", "title": "Go to", "links": [{"label": "The Den", "href": f"/records/{den}"}, {"label": "Dens", "href": f"/records/{tid}"}]}]


def kept(h, vid, asked, **more) -> dict:
    """The view saved, and its text as a file says it."""
    try:
        h.save_view(M(h, "lee"), json.dumps({"id": vid, "title": "Every Den", "summary": "Each Den there is.", "widget": asked, **more}))
    except Invalid as no:
        raise AssertionError(no.problems) from no
    return json.loads(h.view(vid).source)


@pytest.mark.parametrize("records", [True, False], ids=["with records", "of a type that has no record yet"])
def test_a_view_says_the_new_name_wherever_it_named_the_type_and_shows_the_same(tmp_path, mods, records):
    h = organization(tmp_path)
    den = fill(h)["open"] if records else "Den/none-yet"
    asked = [w for w in widgets(den) if records or " under " not in w.get("where", "")]
    whose = {"kind": "table", "title": "What is in it", "type": "Paper", "where": "record.owned_by under of", "columns": ["title"]}
    text, of_one = kept(h, "seen", asked), kept(h, "of-one", [whose], of="Den")

    def seen(hub, who, vid="seen") -> list:
        return [(w["title"], w["total"], w.get("note"), sorted((r["id"], hub.title(r)) for r in w.get("rows") or []))
                for w in views.compute(hub, M(hub, who), hub.view(vid))]
    was = {who: seen(h, who) for who in ("lee", "mia", "ann")}
    assert [w[1] for w in was["lee"]] == ([3, 3, 3, 4, 3, 2] if records else [0, 0, 0, 0, 2]), was["lee"]
    to_two(mods)
    upgrade(h)
    for hub in (h, Hub(tmp_path / "state")):
        assert {who: seen(hub, who) for who in was} == was
        says = [w for w in widgets(now(den), "Room") if w["title"] in [x["title"] for x in asked]]
        assert json.loads(hub.view("seen").source) == {**text, "widget": says}   # the words in it stay a person's
        assert json.loads(hub.view("of-one").source) == {**of_one, "of": "Room"}
        assert hub.verify()["problems"] == []
        kept(hub, "seen", json.loads(hub.view("seen").source)["widget"])   # and it may be saved again as it is


def test_a_search_in_a_view_names_the_type_as_it_is_now(tmp_path, mods):
    """By its id, which the view's record has rewritten; by its plural it is found as it was written (``Hub.types_called``)."""
    files_one(mods, plural="Hide-outs")
    h = organization(tmp_path)
    fill(h)
    asks = lambda den: [f"type = {den} AND colour = red ORDER BY name", f'type in ("hide-outs", Tag) AND (key is not empty OR type = {den})']  # noqa: E731
    kept(h, "asked", [{"kind": "table", "title": f"Den {n}", "type": "Record", "query": q, "columns": ["title"]} for n, q in enumerate(asks("Den"))])

    def seen(hub) -> list:
        return [(w["title"], w["total"], w.get("note"), sorted(r["id"] for r in w["rows"])) for w in views.compute(hub, M(hub, "lee"), hub.view("asked"))]
    was = seen(h)
    assert [w[1] for w in was] == [3, 4]
    to_two(mods)
    upgrade(h)
    for hub in (h, Hub(tmp_path / "state")):
        assert seen(hub) == was and hub.record_type("Room").plural == "Rooms"
        assert [w["query"] for w in json.loads(hub.view("asked").source)["widget"]] == asks("Room")


def test_a_view_of_a_renamed_type_with_no_record_says_the_new_name_though_another_type_has_some(tmp_path, mods):
    h = organization(tmp_path)
    lee = M(h, "lee")
    fill(h)
    h.db.records.delete({"type": "Tag"})
    h.save_view(lee, json.dumps({"id": "words", "title": "Words", "widget": [{"kind": "count", "title": "Tags", "type": "Tag"}]}))
    h.retype_records(lee, {"Room": "Den", "Label": "Tag"})
    assert json.loads(h._view_row("words")["source"])["widget"][0]["type"] == "Label"


# ---------------------------------------------------------------------------------------------- the records
def test_the_records_are_the_other_module_s_with_their_keys_links_and_history(tmp_path, mods):
    h = organization(tmp_path)
    refs = fill(h)
    lee = M(h, "lee")
    h.update_record(lee, refs["closed"], {**h.records.read(*refs["closed"].split("/")), "name": "Shut"})
    h.sign_record(lee, refs["closed box paper"], "I have read this")
    h.place(lee, refs["open inner"], refs["open"], before=refs["open box"])   # a move: no version of it ever names the den
    keys = {r: h.records.read(*r.split("/"))["meta"]["key"] for r in refs.values()}
    versions = {r: h.db.record_versions.count({"type": r.split("/")[0], "id": r.split("/")[1]}) for r in refs.values()}
    digests = {r: h._record_digest(h.records.read(*r.split("/"))) for r in refs.values()}
    to_two(mods)
    out = upgrade(h)
    assert out["retyped"] == {"Room": 3} and out["proposed"] == []
    for hub in (h, Hub(tmp_path / "state")):   # in the process that upgraded, and once Nova is started again
        assert hub.installed_modules() == ["spaces", "rooms", "files", "tags"] and hub.module_problems == {} and hub.pack_problem is None
        assert hub.record_type("Room").label == "Room" and hub.db.records.count({"type": "Den"}) == 0
        for r in refs.values():
            rec = hub.records.read(*now(r).split("/"))
            assert rec["meta"]["key"] == keys[r] and hub._record_digest(rec) == digests[r], r
            assert hub.db.record_versions.count({"type": now(r).split("/")[0], "id": r.split("/")[1]}) == versions[r]
        assert hub.records.read(*now(refs["closed"]).split("/"))["name"] == "Shut"
        assert hub.records.read(*refs["tag"].split("/"))["of"]["reference"] == now(refs["closed"])
        assert hub.records.read(*refs["open box"].split("/"))["owned_by"]["reference"] == now(refs["open"])
        there = hub.records.read(*refs["open inner"].split("/"))
        assert schema.ref_of(there["owned_by"]) == there["meta"]["rank"]["in"] == now(refs["open"])
        [held] = hub.signatures(M(hub, "lee"), refs["closed box paper"])
        assert held["current"]
        assert hub.verify()["problems"] == []
        # an address, a bookmark or a tool call that says the old name finds it, and a new one is a room
        assert hub.read_record(M(hub, "lee"), refs["open"])["name"] == "Open"
        assert {r["id"] for r in hub.search_records(M(hub, "lee"), "Den")} == {refs[n].split("/")[1] for n in ("open", "closed", "ours")}
    fresh = h.create_record(lee, "Den", {"name": "New"})
    assert fresh["resourceType"] == "Room" and fresh["meta"]["key"] == "RM-1"
    assert h.db.records.get(f"Room/{fresh['id']}")


def test_each_person_may_do_exactly_what_they_could(tmp_path, mods):
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    assert was["mia", refs["open inner paper"]] == (["view"], True) and was["mia", refs["closed inner paper"]] == (["view"], False)
    assert was["ann", refs["closed inner paper"]][1] and was["ann", refs["ours"]][1] and not was["tom", refs["closed"]][1]
    assert was["tom", refs["ours"]] == (["edit", "view"], True) and was["joe", refs["open"]] == ([], False) and was["helper", refs["open"]] == (["view"], True)
    to_two(mods)
    upgrade(h)
    want = {(who, now(ref)): x for (who, ref), x in was.items()}
    for hub in (h, Hub(tmp_path / "state")):
        assert may(hub, [now(r) for r in refs.values()]) == want
        assert hub.scheme_lists("rooms") == {a: sorted(g) for a, g in {**LISTS["dens"], "view": ["staff", "clerks", "readers"], "limit": []}.items()}
        assert not hub.access_local().get("schemes") and not [t for t in hub.authz.read() if t[0] == "scheme:dens"] and hub.db.data_classes.get("dens") is None
        assert hub.pack.access["schemes"]["rooms"] == hub.db.get_setting("pack_config")["access"]["schemes"]["rooms"]
    # a private one made after is private too, to any depth
    lee = M(h, "lee")
    den = made(h.create_record(lee, "Room", {"name": "Later", "private": True, "people": ["lee"]}))
    inner = h.create_record(lee, "Box", {"title": "In it", "owned_by": {"reference": den}})
    with pytest.raises(Denied):
        h.read_record(M(h, "mia"), made(inner))


def test_the_module_that_takes_it_over_gives_no_lists_of_its_own(tmp_path, mods):
    """What a module starts an organization with (``starts_with``) is for one that has none: here the lists come with the dens."""
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    rooms(mods)
    f = mods / "rooms" / "module.json"
    said = remarks.loads(f.read_text())
    said["module"]["starts_with"] = {"schemes": {"rooms": {a: ["everyone"] for a in ACTIONS}}}
    f.write_text(remarks.dumps(said))
    assert ["scheme:rooms", "viewer", "group:everyone#member"] in h.module_plan("rooms")["grants_added"]   # nothing is handed over to it yet
    files_two(mods)
    tags(mods, 2, "Room")
    assert h.module_plan("rooms")["grants_added"] == []
    upgrade(h)
    for hub in (h, Hub(tmp_path / "state")):
        assert may(hub, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}
        assert not hub.access_local().get("schemes")


def test_a_type_that_leaves_who_sees_a_record_to_its_limit_takes_the_private_ones_as_they_are(tmp_path, mods):
    """The room has no fields that say it, as a space has none (#682): each den stays limited to the people and groups that its own said."""
    h = organization(tmp_path)
    refs = fill(h)
    was, on = may(h, refs.values()), {name: private_to(h, refs[name]) for name in ("open", "closed", "ours")}
    assert on == {"open": None, "closed": (["ann", "lee"], []), "ours": (["lee"], ["clerks"])}
    to_two(mods)
    room = place("Room", "Room", "RM", "rooms")
    module(mods, "rooms", 1, schemes=[("rooms", ["Room"])], types=[{**{k: v for k, v in room.items() if k != "members"}, "field": room["field"][:1]}])
    upgrade(h)
    for hub in (h, Hub(tmp_path / "state")):
        assert may(hub, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}
        assert {name: private_to(hub, now(refs[name])) for name in on} == on and hub.record_type("Room").members is None
        assert hub.verify()["problems"] == [] and hub.db.records.get(now(refs["ours"]))["limits"]["see"]["why"] == "It was a private room."


def test_what_the_other_module_brought_beside_it_takes_the_lists_too(tmp_path, mods):
    """Nobody could do anything with a shelf, and there was none: whoever may do something with a room may do the same with one from then on."""
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    to_two(mods)
    rooms_with_shelves(mods)
    upgrade(h)
    for hub in (h, Hub(tmp_path / "state")):
        assert may(hub, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}
        for m in hub.members():
            assert [hub.allowed(m, a, ("type", "Shelf")) for a in ACTIONS] == [hub.allowed(m, a, ("type", "Room")) for a in ACTIONS], m["id"]
    lee = M(h, "lee")
    kept = made(h.create_record(lee, "Shelf", {"name": "Top", "owned_by": {"reference": now(refs["closed"])}}))   # in a room not all may open
    assert h.read_record(M(h, "ann"), kept)["name"] == "Top"
    with pytest.raises(Denied):
        h.read_record(M(h, "mia"), kept)


def test_a_type_is_left_out_of_the_comparison_only_while_it_is_new_to_everybody(tmp_path, mods, monkeypatch):
    """Not one that is not the module's, one that has a record, or one that somebody may do something with."""
    h = organization(tmp_path)
    kept_by_schemes(h, monkeypatch)
    fill(h)
    lee, kai = M(h, "lee"), M(h, "kai")
    to_two(mods)
    rooms_with_shelves(mods)
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")
    v = h.propose("type", lee, remarks.dumps(shelf("Rack", "RCK")))["version"]   # the organization's own, under the same scheme
    h.approve(kai, "type", "Rack", v)

    def compared():
        given = h.types_to_hand_over(h._module_target("files")[1])
        return {t for may in h._who_may_now(given).values() for t in may if t in ("Shelf", "Rack", "Box")}

    def let(who):
        asked = h.propose_access(lee, ("scheme", "rooms"), who)
        h.approve_policy(kai, asked["kind"], asked["key"], asked["version"])

    def stopped(says):
        held = everything(h)
        with pytest.raises(Invalid) as err:
            h.upgrade_module(lee, "files")
        assert any(says in p for p in err.value.problems) and everything(h) == held
    for mid in ("files", "tags"):
        h.approve_module_code(kai, mid)
    assert compared() == {"Rack", "Box"}
    stopped("Mia Clark: Rack: [], and it would be ['view']")
    let({"create": ["keepers"], "edit": ["keepers"]})
    assert compared() == {"Rack", "Box", "Shelf"}
    top = made(h.create_record(lee, "Shelf", {"name": "Top", "owned_by": {"reference": made(h.create_record(lee, "Room", {"name": "Hall"}))}}))
    let({"create": [], "edit": []})
    assert not any(h.allowed(m, a, ("type", "Shelf")) for m in h.members() for a in ACTIONS) and h.db.records.exists({"_id": top})
    assert compared() == {"Rack", "Box", "Shelf"}
    stopped("the scheme rooms has access lists or records of its own")


def test_a_type_somebody_could_open_already_is_not_opened_further(tmp_path, mods, monkeypatch):
    h = organization(tmp_path)
    kept_by_schemes(h, monkeypatch)
    fill(h)
    lee, kai = M(h, "lee"), M(h, "kai")
    to_two(mods)
    rooms_with_shelves(mods)
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")
    asked = h.propose_access(lee, ("scheme", "rooms"), {**LISTS["dens"], "view": ["staff", "clerks", "readers"]})
    h.approve_policy(kai, asked["kind"], asked["key"], asked["version"])
    moved = Hub._move_schemes

    def lets_in(self, g):
        moved(self, g)
        self.authz.write([("scheme:rooms", "editor", "group:staff#member")])
    for mid in ("files", "tags"):
        h.approve_module_code(kai, mid)
    held = everything(h)
    with monkeypatch.context() as m:
        m.setattr(Hub, "_move_schemes", lets_in)
        with pytest.raises(Invalid, match="would change who may do what") as err:
            h.upgrade_module(lee, "files")
    assert "Mia Clark: Shelf: ['view'], and it would be ['edit', 'view']" in err.value.problems and everything(h) == held
    assert h.upgrade_module(lee, "files")["retyped"] == {"Room": 3}


def test_who_may_limit_goes_along_and_a_change_of_it_stops_the_hand_over(tmp_path, mods, monkeypatch):
    h = organization(tmp_path)
    kept_by_schemes(h, monkeypatch)
    fill(h)
    lee, kai = M(h, "lee"), M(h, "kai")
    asked = h.propose_access(lee, ("scheme", "dens"), {"limit": ["keepers"]})
    h.approve_policy(kai, asked["kind"], asked["key"], asked["version"])
    was = {m["id"]: bool(h.may(m, "limit", "Den")) for m in h.members()}
    assert {who for who, may_ in was.items() if may_} == {"lee", "kai"}
    to_two(mods)
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")
    for mid in ("files", "tags"):
        h.approve_module_code(kai, mid)
    moved = Hub._move_schemes

    def loses(self, g):
        moved(self, g)
        self.authz.delete([("scheme:rooms", "limiter", "group:keepers#member")])
    held = everything(h)
    with monkeypatch.context() as m:
        m.setattr(Hub, "_move_schemes", loses)
        with pytest.raises(Invalid, match="would change who may do what") as err:
            h.upgrade_module(lee, "files")
    assert any(p.startswith("Lee Fraser: Room: ['create', 'delete', 'edit', 'limit',") for p in err.value.problems) and everything(h) == held
    h.upgrade_module(lee, "files")
    assert {m["id"]: bool(h.may(m, "limit", "Room")) for m in h.members()} == was
    assert h.scheme_lists("rooms")["limit"] == ["keepers"] == h.access_local()["schemes"]["rooms"]["limit"]


def test_a_query_or_a_view_somebody_kept_finds_the_type_by_what_it_was_called(tmp_path, mods):
    """By its id and its plural of then: for whoever may read it, and only while nothing else is called that."""
    h = organization(tmp_path)
    fill(h)
    names = ("Den", "dens")

    h.save_view(M(h, "lee"), remarks.dumps({"id": "all-dens", "title": "Dens", "widget": [
        {"kind": "count", "title": "Dens", "type": "Record", "where": "record.type in ['Dens']"}]}))

    def found():
        [count] = views.compute(h, M(h, "lee"), h.view("all-dens"))
        assert count["total"] == 3, count
        return [query.run(h, M(h, "lee"), f'type = "{n}" ORDER BY name').total for n in names]
    assert found() == [3, 3]
    to_two(mods)
    upgrade(h)
    assert found() == [3, 3]
    for hub in (h, Hub(tmp_path / "state")):
        assert [query.find_type(hub, M(hub, "lee"), n).id for n in (*names, "Rooms")] == ["Room"] * 3
        assert [query.find_type(hub, M(hub, who), n) for who, n in (("joe", "Den"), ("lee", "Lodge"))] == [None, None]   # (Joe may read none)
    v = h.propose("type", M(h, "lee"), remarks.dumps({**shelf("Bunk", "BNK"), "scheme": "tags", "label": "Dens"}))["version"]
    h.approve(M(h, "kai"), "type", "Bunk", v)
    assert [query.find_type(h, M(h, "lee"), n).id for n in names] == ["Room", "Bunk"]


def test_work_under_way_and_what_people_set_go_on(tmp_path, mods):
    h = organization(tmp_path)
    refs = fill(h)
    lee, mia = M(h, "lee"), M(h, "mia")
    den, room = refs["open"], now(refs["open"])
    run = h.engine.start(lee, "files-tidy", record=den)["id"]
    h.following.follow(mia, den)
    h.db.members.set("mia", {"prefs": {"filters": [{"id": "f1", "name": "Mine", "type": "Den", "query": ""}], "shortcuts": ["Den"]}})
    for table in ("office_drafts", "office_replies"):
        h.db[table].insert({"_id": f"{den}|about", "ref": den, "field": "about"})
    to_two(mods)
    out = upgrade(h)
    assert out["proposed"] == []   # a definition that differs only in the names it says is no change to approve
    for hub in (h, Hub(tmp_path / "state")):
        assert hub.db.runs.get(run)["record"] == room
        assert hub.workflow("files-tidy")[0].record == "Room" and hub.workflow("files-tidy")[1]["was"]["id"] == "files-tidy"
        assert hub.view("files-places").widgets[0]["type"] == "Room"
        assert {f["type"] for f in hub.db.members.get("mia")["prefs"]["filters"]} == {"Room"}
        assert hub.db.members.get("mia")["prefs"]["shortcuts"] == ["Room"]
        assert [r["ref"] for r in hub.db.follows.find({"member": "mia"})] == [room]
        assert [r["ref"] for t in ("office_drafts", "office_replies") for r in hub.db[t].find({})] == [room, room]
        assert hub.pack.organization["shortcuts"] == hub.organization["shortcuts"] == ["Room", "Paper"]
        assert hub.pack.actions["tags.count"](None, None, None, {}, None) == {"summary": "Room"}   # tags was upgraded with it
    item = h.db.items.find_one({"run_id": run, "status": "open"})
    h.engine.claim(mia, item["id"])
    h.engine.complete(mia, item["id"], {"note": "Tidied"})
    assert h.db.runs.get(run)["status"] == "completed"


def test_a_failure_part_way_changes_nothing(tmp_path, mods, monkeypatch):
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    to_two(mods)
    lee, kai = M(h, "lee"), M(h, "kai")
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")
    for mid in ("files", "tags"):
        h.approve_module_code(kai, mid)
    real, moved, meanwhile = Hub._module_definitions, Hub._move_schemes, []

    def fails(self, m):   # the last thing: tags, upgraded with it, does not go in
        if m.id == "tags" and self.db.records.exists({"type": "Room"}):
            with ThreadPoolExecutor(1) as another:   # who asks meanwhile is told what is in force
                meanwhile.append((self.renamed_type("Den"), another.submit(self.renamed_type, "Den").result()))
            raise RuntimeError("the machine stopped")
        return real(self, m)

    same = Hub._same_as_before

    def lets_in(self, g, before):   # somebody is on a list of the new type by the time who may do what is compared
        self.authz.write([(self.lists_for("Room"), "editor", "group:staff#member")])
        return same(self, g, before)
    for name, broken, says in (("_module_definitions", fails, "the machine stopped"), ("_same_as_before", lets_in, "would change who may do what")):
        held = everything(h)
        assert h.renamed_type("Den") == "Den"
        with monkeypatch.context() as m:
            m.setattr(Hub, name, broken)
            with pytest.raises((RuntimeError, Invalid), match=says) as err:
                h.upgrade_module(lee, "files")
        assert everything(h) == held
        assert may(h, refs.values()) == was and h.pack.access["schemes"]["dens"]["edit"] == ["keepers", "clerks"]
        assert h.record_type("Den").id == "Den" and h.type_renames() == {} and h.module_version("files") == "1"
        assert h.pack.actions["tags.count"](None, None, None, {}, None) == {"summary": "Den"}
    assert meanwhile == [("Room", "Den")]
    assert any("Mia Clark: Room: ['view'], and it would be ['edit', 'view']" in p for p in err.value.problems)
    assert h.upgrade_module(lee, "files")["retyped"] == {"Room": 3}
    assert may(h, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}


def test_it_is_whole_whichever_of_its_transactions_is_lost(tmp_path, mods, monkeypatch):
    h = organization(tmp_path)
    fill(h)
    to_two(mods)
    lee, kai = M(h, "lee"), M(h, "kai")
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")
    for mid in ("files", "tags"):
        h.approve_module_code(kai, mid)
    h = whole_or_not_at_all(tmp_path / "state", monkeypatch, lambda h: h.upgrade_module(M(h, "lee"), "files"))
    assert h.module_version("tags") == "2" and h.db.records.count({"type": "Room"}) == 3 and not h.db.records.exists({"type": "Den"})


def test_all_that_waits_is_upgraded_in_the_order_it_builds_on_and_nothing_twice(tmp_path, mods):
    h = organization(tmp_path)
    fill(h)
    to_two(mods)
    lee, kai = M(h, "lee"), M(h, "kai")
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")   # (after files, whose next version builds on the next one of it)
    for mid, more in (("rooms", {"version": "2"}), ("files", {"requires": ["rooms>=2"]})):
        at = mods / mid / "module.json"
        said = json.loads(at.read_text())
        at.write_text(json.dumps({**said, "module": {**said["module"], **more}}))
    for mid in ("rooms", "files", "tags"):
        h.approve_module_code(kai, mid)
    assert [x["id"] for x in h.what_waits()["parts"]] == ["rooms", "files", "tags"]
    out = h.upgrade_all_that_waits(lee)
    assert [m["module"] for m in out["modules"]] == ["rooms", "files"]   # files took tags with it
    assert [h.module_version(mid) for mid in ("rooms", "files", "tags")] == ["2", "2", "2"] and h.what_waits()["parts"] == []


def test_refused_in_words_with_nothing_written(tmp_path, mods, monkeypatch):
    h = organization(tmp_path)
    kept_by_schemes(h, monkeypatch)
    fill(h)
    lee, kai = M(h, "lee"), M(h, "kai")

    def refused(says, error=Invalid):
        for mid in h.modules_here():
            if h.module_plan(mid)["needs_review"]:
                h.approve_module_code(kai, mid)
        was = everything(h)
        with pytest.raises(error) as err:
            h.upgrade_module(lee, "files")
        assert says in " ".join([str(err.value), *getattr(err.value, "problems", [])])
        assert everything(h) == was
    files_two(mods)
    rooms(mods)
    refused("the files module 2 builds on rooms: install it first")
    h.install_module(lee, "rooms")
    refused("the code of the tags module names Den, and there is no newer version of it here")
    tags(mods, 2, "Room")
    src = remarks.loads(h._active_row("type", "Box")["source"])
    v = h.propose("type", lee, remarks.dumps({**src, "label": "Crate"}))["version"]
    refused(f"version {v} of the type Box waits for approval")
    h.withdraw(lee, "type", "Box", v)
    asked = h.propose_access(lee, ("scheme", "dens"), {"view": ["staff"]})
    refused("waits for approval: approve or decline it first")
    h.withdraw_policy(lee, asked["kind"], asked["key"], asked["version"])
    asked = h.propose_access(lee, ("scheme", "rooms"), {"view": ["everyone"]})
    h.approve_policy(kai, asked["kind"], asked["key"], asked["version"])
    refused("the scheme rooms has access lists or records of its own, and its lists are not those of dens")
    asked = h.propose_access(lee, ("scheme", "rooms"), {"view": []})
    h.approve_policy(kai, asked["kind"], asked["key"], asked["version"])
    h.approve_module_code(kai, "tags")
    assert h.upgrade_module(lee, "files")["retyped"] == {"Room": 3}


@pytest.mark.parametrize("room, says", [
    ({"members": {"field": "people", "restricted": "private"}}, "does not say the same as Den about who sees its records (members)"),
    ({"field": [f for f in place("Room", "Room", "RM", "rooms")["field"] if f["name"] != "groups"], "members": {"field": "people", "restricted": "private"}},
     "Room has not every field Den has, of the same type (groups)")])
def test_a_type_that_says_otherwise_who_sees_it_takes_nothing_over(tmp_path, mods, room, says):
    h = organization(tmp_path)
    fill(h)
    to_two(mods)
    rooms(mods, **room)
    with pytest.raises(Invalid) as err:
        upgrade(h)
    assert any(says in p for p in err.value.problems) and h.db.records.count({"type": "Den"}) == 3


def test_records_nobody_was_kept_out_of_may_go_to_a_type_that_can_be_private(tmp_path, mods):
    """The den had no word for private: every one is open after, and the first that says so from then on is not."""
    plain = {k: v for k, v in place("Den", "Den", "DEN", "dens").items() if k != "members"}
    plain["field"] = [f for f in plain["field"] if f["name"] == "name"]
    module(mods, "files", 1, schemes=[("dens", ["Den"]), ("papers", ["Box", "Paper"])], types=[plain, box("Den"), paper("Den")],
           workflows=[flow("Den")])
    h = organization(tmp_path)
    lee = M(h, "lee")
    den = made(h.create_record(lee, "Den", {"name": "Open"}))
    kept = made(h.create_record(lee, "Paper", {"title": "Paper", "owned_by": {"reference": den}}))
    was = may(h, [den, kept])
    to_two(mods)
    upgrade(h)
    assert may(h, [now(den), kept]) == {(who, now(ref)): x for (who, ref), x in was.items()}
    h.update_record(lee, now(den), {**h.records.read(*now(den).split("/")), "private": True, "people": ["lee"]})
    assert not any(may(h, [now(den), kept])["mia", r][1] for r in (now(den), kept)) and h.verify()["problems"] == []


def test_what_the_organization_says_of_the_type_stays_said(tmp_path, mods):
    h = organization(tmp_path, types={"Den": {"label": "Cabin", "plural": "Cabins"}})
    refs = fill(h)
    lee, kai = M(h, "lee"), M(h, "kai")
    src = remarks.loads(h._active_row("type", "Den")["source"])
    v = h.propose("type", lee, remarks.dumps({**src, "field": [*[f for f in src["field"] if f["name"] != "colour"], {"name": "floor", "label": "Floor", "type": "number"}]}))["version"]
    h.approve(kai, "type", "Den", v)
    h.update_record(lee, refs["open"], {**h.records.read(*refs["open"].split("/")), "floor": 2})
    to_two(mods)
    assert upgrade(h)["proposed"] == []
    for hub in (h, Hub(tmp_path / "state")):
        rt = hub.record_type("Room")
        assert (rt.label, rt.plural, rt.key, rt.scheme) == ("Cabin", "Cabins", "RM", "rooms") and {"floor", "colour"} <= {f["name"] for f in rt.fields}
        assert hub.records.read(*now(refs["open"]).split("/"))["floor"] == 2 and hub.pack_problem is None
        assert [(o["id"], o["module"], o["newer"]) for o in hub.overlay_overrides()] == [("Room", "rooms", False)]
    assert h.create_record(lee, "Room", {"name": "New"})["meta"]["key"] == "RM-1"


def test_the_records_the_new_versions_ship_are_made_and_change_nobody_s_reach(tmp_path, mods):
    """They come with the module that hands over and with the one that goes along, and are nothing anybody had before."""
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    to_two(mods)
    for mid, ref, said in (("files", "Room/files-hall", {"name": "Hall"}), ("tags", "Tag/tags-first", {"word": "First"})):
        at = mods / mid / "records" / f"{ref}.json"
        at.parent.mkdir(parents=True)
        at.write_text(remarks.dumps(said))
    assert upgrade(h)["along"] == ["tags"]
    assert may(h, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}
    assert {r["_id"]: r["waiting"] for r in h.db.shipped_records.find({})} == {"Room/files-hall": None, "Tag/tags-first": None, "View/files-places": None}
    for ref in ("Room/files-hall", "Tag/tags-first"):
        assert h.records.read(*ref.split("/"))["meta"]["versionId"] == "1"


def test_one_signed_before_as_the_new_type_stays_signed(tmp_path, mods, monkeypatch):
    h = organization(tmp_path)
    kept_by_schemes(h, monkeypatch)
    refs = fill(h)
    to_two(mods)
    lee, kai = M(h, "lee"), M(h, "kai")
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")
    asked = h.propose_access(lee, ("scheme", "rooms"), {**LISTS["dens"], "view": ["staff", "clerks", "readers"]})
    h.approve_policy(kai, asked["kind"], asked["key"], asked["version"])
    room = made(h.create_record(lee, "Room", {"name": "Already"}))
    was = {r: h._record_digest(h.records.read(*r.split("/"))) for r in (room, refs["open"])}
    upgrade(h, install=False)
    for hub in (h, Hub(tmp_path / "state")):
        assert {r: hub._record_digest(hub.records.read(*now(r).split("/"))) for r in was} == was
    assert {r["id"] for r in h.search_records(lee, "Room")} == {room.split("/")[1], *(refs[n].split("/")[1] for n in ("open", "closed", "ours"))}


# ---------------------------------------------------------------------------------------------- the organization around it
def test_another_process_follows_and_the_overlay_goes_on_as_it_is(tmp_path, mods):
    h = organization(tmp_path)
    refs = fill(h)
    other = Hub(tmp_path / "state")   # the web server, while a command upgrades
    was = may(other, refs.values())
    to_two(mods)
    upgrade(h)
    other.sync_modules()
    want = {(who, now(ref)): x for (who, ref), x in was.items()}
    assert may(other, [now(r) for r in refs.values()]) == want and other.pack.access["schemes"] == h.pack.access["schemes"]
    gate = other.gate("named")
    assert (gate.types, gate.title, gate.message) == (["Room"], "The Den is named", "Name the Den first.")
    # the overlay, which still says den and dens, is read by the names there are now: nothing of it is to be put in force again
    with pytest.raises(Invalid, match="is the one in force"):
        h.upgrade_pack(M(h, "lee"))
    # and one that says the new names, or the old with another change, changes nobody's access
    for version, words in ((2, {"events": [{"id": "x.y", "label": "Y"}]}),
                           (3, {"access": {**(p := remarks.loads((tmp_path / "overlays/harbour/pack.json").read_text()))["access"], "schemes": {
                               {"dens": "rooms"}.get(k, k): v for k, v in p["access"]["schemes"].items()}}})):
        d = overlay(tmp_path, version, requires=("files", "tags", "rooms"), **words)
        h = Hub(tmp_path / "state")
        h.review_pack(M(h, "kai"), str(d))
        out = h.upgrade_pack(M(h, "lee"))
        said = h.db.events.find_one({"action": "organization.upgraded"}, sort=[("seq", -1)])["data"]
        assert said["grants_added"] == said["grants_revoked"] == out["proposed"] == []
        assert may(Hub(tmp_path / "state"), [now(r) for r in refs.values()]) == want


def test_an_overlay_that_replaced_the_type_gives_it_back_to_the_module_that_has_it_now(tmp_path, mods):
    def own(version):
        d = overlay(tmp_path, version)
        (d / "types").mkdir()
        (d / "types" / "Den.json").write_text(remarks.dumps(place("Den", "Cabin", "DEN", "dens")))
        return d
    d = own(1)
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    refs = fill(h)
    was = may(h, refs.values())
    to_two(mods)
    upgrade(h)
    h = Hub(tmp_path / "state")
    assert h.record_type("Room").label == "Cabin" and [(o["id"], o["module"]) for o in h.overlay_overrides()] == [("Room", "rooms")]
    h.review_pack(M(h, "kai"), str(own(2)))   # its text has not changed: nothing is proposed over what the type says by now
    assert h.upgrade_pack(M(h, "lee"))["proposed"] == [] and h.record_type("Room").label == "Cabin"
    d = overlay(tmp_path, version=3, requires=("files", "tags", "rooms"), hand_over=[{"to": "rooms", "types": ["Room"]}])
    h.review_pack(M(h, "kai"), str(d))
    assert h.upgrade_pack(M(h, "lee"))["handed_over"]["modules"]["rooms"]["back"] == ["type Room"]
    for hub in (h, Hub(tmp_path / "state")):
        assert hub.record_type("Room").label == "Room" and hub.overlay_overrides() == [] and hub.verify()["problems"] == []
        assert may(hub, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}


def test_an_organization_gets_a_module_its_base_starts_to_require(tmp_path, mods, monkeypatch):
    base = tmp_path / "base"
    shutil.copytree(packmod.BASE_DIR, base)
    monkeypatch.setattr(packmod, "BASE_DIR", base)
    said = remarks.raw((base / "base.json").read_text())
    (base / "base.json").write_text(remarks.dumps({**said, "requires": []}))
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    (base / "base.json").write_text(remarks.dumps({**said, "requires": ["rooms"]}))
    to_two(mods)
    h = Hub(tmp_path / "state")   # the new Nova: the organization goes on as it was, and is told what waits
    assert "base organization" in h.pack_problem and h.module_problems == {"rooms": "the organization pack names it, but it was never installed"}
    assert may(h, refs.values()) == was and h.module_version("files") == "1"
    upgrade(h)
    h = Hub(tmp_path / "state")
    h.review_pack(M(h, "kai"))
    h.upgrade_pack(M(h, "lee"))
    h = Hub(tmp_path / "state")
    assert h.pack_problem is None and h.module_problems == {} and h.verify()["problems"] == []
    assert may(h, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}


@pytest.mark.parametrize("before", [True, False], ids=["saved before", "saved after"])
def test_an_export_loads_and_goes_on(tmp_path, mods, monkeypatch, before):
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    if not before:
        to_two(mods)
        upgrade(h)
    monkeypatch.delenv("NOVA_ANCHORS", raising=False)
    cli.main(["--state", str(tmp_path / "state"), "seed", "save", str(tmp_path / "seed")])
    if before:
        to_two(mods)
    other = f"nova_test_seed_{secrets.token_hex(4)}"
    monkeypatch.setenv("NOVA_SECRET", "another-secret")
    try:
        cli.main(["--state", str(tmp_path / "state-two"), "seed", "load", str(tmp_path / "seed"), "--database", other, *pinned(tmp_path / "seed")])
        monkeypatch.setenv("NOVA_DATABASE_NAME", other)
        two = Hub(tmp_path / "state-two")
        assert two.db.name == other and two.verify()["ok"] and two.pack_problem is None and two.module_problems == {}
        if before:   # it runs what it carried, and the upgrade is as anywhere
            assert may(two, refs.values()) == was
            upgrade(two)
        assert may(two, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}
        assert '"types": ["Room"]' in two.pack.gate_sources["named"]   # what the overlay in it says is read by the new names too
    finally:
        client_for(TEST_URI).drop_database(other)


def test_a_new_organization_never_had_the_old_type(tmp_path, mods):
    to_two(mods)
    d = overlay(tmp_path, requires=("rooms", "files", "tags"), access={"organization": {"policy_owner": ["keepers"], "member_admin": ["keepers"]}, "schemes": {
        **{k: v for k, v in LISTS.items() if k != "dens"}, "rooms": LISTS["dens"]}, "workflows": {}})
    h = Hub(tmp_path / "state", pack=str(d))
    h.install(str(d))
    h = Hub(tmp_path / "state")
    assert h.type_renames() == {} and h.record_type("Den") is None and h.hand_over_plan(h.module_read("files"))["handed_over"] == []
    d = overlay(tmp_path, 2, requires=("rooms", "files", "tags"), access=h.pack.access)
    h.review_pack(M(h, "kai"), str(d))
    assert h.upgrade_pack(M(h, "lee"))["version"] == "2"


def test_the_plan_says_what_goes_where(tmp_path, mods, capsys):
    h = organization(tmp_path)
    to_two(mods)
    plan = h.module_plan("files")
    assert plan["handed_over"] == ["Den becomes Room, of the rooms module, with its records", "the access lists of dens become those of rooms"]
    assert plan["along"] == ["tags"] and plan["code_names"] == [] and plan["removed"] == []
    cli.main(["--state", str(tmp_path / "state"), "module", "plan", "files"])
    said = capsys.readouterr().out
    assert "Den becomes Room" in said and "tags" in said


def test_a_module_that_names_it_in_its_definitions_alone_goes_on(tmp_path, mods):
    tags(mods, 1, code=None)
    h = organization(tmp_path)
    refs = fill(h)
    was = may(h, refs.values())
    rooms(mods)
    files_two(mods)
    lee, kai = M(h, "lee"), M(h, "kai")
    h.approve_module_code(kai, "rooms")
    h.install_module(lee, "rooms")
    h.approve_module_code(kai, "files")
    assert h.upgrade_module(lee, "files")["along"] == [] and h.module_version("tags") == "1"
    for hub in (h, Hub(tmp_path / "state")):
        assert hub.module_problems == {} and hub.record_type("Tag").field("of")["target"] == ["Room"]
        assert hub.record_type("Room").field("colour") and hub.records.read(*now(refs["open"]).split("/"))["colour"] == "red"
        assert may(hub, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}


def test_the_old_name_means_the_new_type_and_no_other(tmp_path, mods):
    h = organization(tmp_path)
    refs = fill(h)
    to_two(mods)
    upgrade(h)
    lee, kai = M(h, "lee"), M(h, "kai")
    made(h.create_record(lee, "Room", {"name": "New"}))
    src = remarks.raw(h._active_row("type", "Room")["source"])
    v = h.propose("type", lee, remarks.dumps({**src, "label": "Chamber", "plural": "Chambers"}))["version"]   # keyed DEN and RM, and both stand
    h.approve(kai, "type", "Room", v)
    assert h.record_type("Room").label == "Chamber" and h.record_type("Den").id == "Room"
    with pytest.raises(Invalid) as err:
        h.propose("type", lee, remarks.dumps(place("Den", "Another", "NEW", "rooms")))
    assert "Den is what Room was called here" in " ".join(err.value.problems)
    module(mods, "files", 3, requires=["rooms"], schemes=[("lairs", ["Den"]), ("papers", ["Box", "Paper"])], workflows=[flow("Room")], views=[view("Room")],
           types=[place("Den", "Den", "DEN", "lairs"), box("Room"), paper("Room")])   # a version that has one of that name again
    h.approve_module_code(kai, "files")
    with pytest.raises(Invalid) as err:
        h.upgrade_module(lee, "files")
    assert "Den is what Room was called here" in " ".join(err.value.problems) and h.module_version("files") == "2"
    assert h.records.read("Den", refs["open"].split("/")[1])["resourceType"] == "Room"


def test_the_pages_say_it_and_old_addresses_open_it(tmp_path, mods):
    h = organization(tmp_path)
    refs = fill(h)
    to_two(mods)
    page = _get(h, "lee", "/modules/files")
    assert "Den becomes Room, of the rooms module, with its records" in page and "Modules upgraded with it" in page
    upgrade(h)
    assert "becomes Room" not in _get(h, "lee", "/modules/files")
    for address in (refs["open"], now(refs["open"])):
        assert "Open" in _get(h, "lee", f"/records/{address}"), address
    # what is done from a page opened by its old address is done to the record there is now
    assert f'action="/records/{now(refs["open"])}/follow"' in _get(h, "mia", f"/records/{refs['open']}")
    assert _post(h, "mia", f"/records/{refs['open']}/follow")[0] == 303 and "mia" in h.following.following_ids(now(refs["open"]))
    assert h.find_key(M(h, "lee"), "DEN-1")["ref"] == now(refs["open"])
    listed = _get(h, "mia", "/records/Den?as=list")
    assert "Open" in listed and "Closed" not in listed


# ---------------------------------------------------------------------------------------------- what is private stays so, whatever is renamed
def test_a_directive_that_says_the_old_names_still_withholds(hub):
    _no_directive_in_force(hub)
    ref = _file_of_ellen(hub)
    _lockbox(hub, ref, withhold_classes=["workshop-visits"])
    for said, setting, names in (("withhold_classes", hub.SCHEME_RENAMES, {"old-visits": "workshop-visits"}), ("withhold_types", hub.RENAMES, {"OldVisit": "Visit"})):
        for c in hub.records.search("Consent", limit=None):
            if c.get("status") == "active":
                hub.db.records.update({"_id": f"Consent/{c['id']}"}, {"$unset": {"data.withhold_classes": "", "data.withhold_types": ""}})
                hub.db.records.update({"_id": f"Consent/{c['id']}"}, {"$set": {f"data.{said}": list(names)}})
        hub.db.set_setting(setting, names)
        hub._forget_renames()
        hub.restrictions.reset()
        assert hub.restrictions.masks_for(M(hub, "liam"), hub.record_type("Visit"))["subjects"] == {ref}, said


def test_a_module_s_own_rename_keeps_what_is_private_private(tmp_path, mods):
    """The module renames the type itself (``replaces_types``): a type of its papers that the organization changed, which still names the
    old one until the module's text is approved, is under the new one meanwhile."""
    h = organization(tmp_path)
    refs = fill(h)
    ours = {**remarks.loads(h._active_row("type", "Paper")["source"]), "summary": "What is written down."}
    h.approve(M(h, "kai"), "type", "Paper", h.propose("type", M(h, "lee"), remarks.dumps(ours))["version"])
    was = may(h, refs.values())
    module(mods, "files", 2, schemes=[("dens", ["Room"]), ("papers", ["Box", "Paper"])],
           types=[place("Room", "Room", "RM", "dens"), box("Room"), paper("Room")], workflows=[flow("Room")], views=[view("Room")])
    path = mods / "files" / "module.json"
    doc = json.loads(path.read_text())
    path.write_text(json.dumps({**doc, "module": {**doc["module"], "replaces_types": {"Room": "Den"}}}))
    h.approve_module_code(M(h, "kai"), "files")
    out = h.upgrade_module(M(h, "lee"), "files")
    assert [p["id"] for p in out["proposed"]] == ["Paper"] and "type Box" in out["changed"]
    assert remarks.loads(h._active_row("type", "Paper")["source"])["owner"] == ["Den", "Box"]
    assert may(h, [now(r) for r in refs.values()]) == {(who, now(ref)): x for (who, ref), x in was.items()}


# ---------------------------------------------------------------------------------------------- the words of it
def test_only_an_id_is_renamed_never_a_word():
    src = remarks.dumps({"id": "x", "help": "A Den is a place", "label": "Den", "choices": ["Den"], "scheme": "dens", "target": ["Den"], "of": "Denim",
                         "context": ["record:dens", "type:Den@open", "tree:Den/1"], "when": "record.of == 'Den' and record.Den == 1", "word": "dens",
                         "by": {"Den": {"scheme": "dens"}}})
    got = remarks.loads(renamed_text(src, {"Den": "Room"}, {"dens": "rooms"}))
    assert got == {"id": "x", "help": "A Den is a place", "label": "Den", "choices": ["Den"], "scheme": "rooms", "target": ["Room"], "of": "Denim",
                   "context": ["record:rooms", "type:Room@open", "tree:Room/1"], "when": "record.of == 'Room' and record.Den == 1", "word": "dens",
                   "by": {"Room": {"scheme": "rooms"}}}
    assert renamed_text('{"id":   "y"}', {"Den": "Room"}, {}) == '{"id":   "y"}'   # one that names none is the very text


def test_a_bad_declaration_is_refused_in_words(mods):
    rooms(mods)
    for table, says in (({"to": "rooms", "types": {"Den": "Room"}}, "is a list of tables"),
                        ([{"to": "tags", "types": {"Den": "Room"}}], "is not a module this one requires"),
                        ([{"to": "rooms", "types": {"Box": "Room"}}], "is an id this version no longer has"),
                        ([{"to": "rooms", "types": ["Den"]}], "says the id each had here and the id it has there"),
                        ([{"to": "rooms", "schemes": {"dens": "rooms"}}], "say which types go to rooms"),
                        ([{"to": "rooms", "types": {"Den": "Room"}, "views": {}}], "it may say to, types and schemes, not views")):
        module(mods, "files", 2, requires=["rooms"], schemes=[("papers", ["Box", "Paper"])], types=[box("Room"), paper("Room")], hand_over=table)
        with pytest.raises(ValueError, match=says):
            packmod.load_module(str(mods / "files"), run_code=False)
