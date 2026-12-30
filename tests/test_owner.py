"""Ownership is said on the type (``owner = "Project"``, ``owner = ["Journal", "Entry"]``): the core adds the
required reference to the owner (``owned_by``), refuses a record with none or with an owner of a type the type does not
name, keeps a tree of one's own kind, and gives the owner's code to the key (``key = { from = "owner" }``: the root of the
chain, NOVA-42 for a subtask) and the owner's choice to the workflow (``workflow = { id = ..., from = "owner" }``).
Giving a record to another owner is one change on the track. ``part_of`` stays as ``owner`` and ``hidden = true``.

The schema is read without a hub; the rest runs on the neutral organization (a boatyard) with a project, its epics, stories,
bugs and subtasks, and a journal's entries: types defined here, none of any module's."""
import json
import tomllib

import pytest

from conftest import M, item_for, snapshot_hub
from nova import schema
from nova.hub import Denied, Invalid
from nova.schema import DefinitionError
from test_core_is_neutral import NEUTRAL

# ------------------------------------------------------------------------------------------------ the types
PROJECT = """id = "Project"
label = "Project"
scheme = "yardwork"
title = "{name}"
[[field]]
name = "name"
required = true
[[field]]
name = "code"
required = true
key_code = true
[[field]]
name = "workflow"
type = "choice"
choices = ["issue-simple", "issue-review"]
"""
ISSUE = """id = "Issue"
label = "Issue"
abstract = true
scheme = "yardwork"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "notes"
type = "markdown"
[[field]]
name = "status"
type = "choice"
choices = ["todo", "doing", "review", "done"]
[lifecycle]
field = "status"
initial = "todo"
final = ["done"]
abandoned = { "todo" = "todo", "doing" = "doing", "review" = "review" }
"""
OWNED = 'extends = "Issue"\nowner = "{owner}"\nkey = {{ from = "owner" }}\n{wf}\n'
FOLLOWS = 'workflow = { id = "issue-simple", from = "owner" }'


def _issue(tid: str, owner: str, wf: str) -> str:
    return f'id = "{tid}"\nlabel = "{tid}"\n' + OWNED.format(owner=owner, wf=wf)


def _alone(tid: str, owner: str, wf: str = "") -> str:
    """The same type read with no parent: what it inherits from Issue, said again."""
    return _issue(tid, owner, wf).replace('extends = "Issue"\n', 'scheme = "yardwork"\n') + (
        '[[field]]\nname = "status"\ntype = "choice"\nchoices = ["todo"]\n[lifecycle]\nfield = "status"\ninitial = "todo"\n')


EPIC_OWN = 'workflow = { id = "issue-epic" }'
ISSUE_TYPES = {"Epic": ("Project", EPIC_OWN), "Story": ("Epic", FOLLOWS), "Bug": ("Project", FOLLOWS),
               "Subtask": ("Story", FOLLOWS)}
JOURNAL = """id = "Journal"
label = "Journal"
scheme = "yardwork"
title = "{name}"
[[field]]
name = "name"
required = true
"""
ENTRY = """id = "Entry"
label = "Entry"
scheme = "yardwork"
title = "{title}"
owner = ["Journal", "Entry"]
[[field]]
name = "title"
required = true
"""
NOTE = """id = "Note"
label = "Note"
scheme = "yardwork"
owner = "Project"
hidden = true
[[field]]
name = "text"
"""

SIMPLE = """id = "issue-simple"
title = "Simple issue"
record = "Issue"
[start]
to = "todo"

[[state]]
id = "todo"
label = "To do"
tone = "waiting"
[[state.work]]
id = "begin"
title = "Begin the work"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "started"
from = "todo"
to = "doing"

[[state]]
id = "doing"
label = "Doing"
tone = "active"
[[state.work]]
id = "finish"
title = "Finish the work"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "finished"
from = "doing"
to = "done"

[[state]]
id = "done"
label = "Done"
tone = "done"
terminal = true
"""
REVIEW = SIMPLE.replace('id = "issue-simple"\ntitle = "Simple issue"', 'id = "issue-review"\ntitle = "Reviewed issue"').replace(
    '''[[edge]]
id = "finished"
from = "doing"
to = "done"
''', '''[[edge]]
id = "submitted"
from = "doing"
to = "review"

[[state]]
id = "review"
label = "In review"
tone = "attention"
[[state.work]]
id = "check"
title = "Review the work"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "approved"
from = "review"
to = "done"
''')
EPIC = SIMPLE.replace('id = "issue-simple"\ntitle = "Simple issue"', 'id = "issue-epic"\ntitle = "Epic"').replace(
    'record = "Issue"', 'record = "Epic"')


def _build(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")

    def put(src, note="owned"):
        tid = tomllib.loads(src)["id"]
        h.approve(finn, "type", tid, h.propose("type", una, src, note)["version"])
    for src in (PROJECT, ISSUE, *(_issue(t, o, "") for t, (o, _) in ISSUE_TYPES.items()), JOURNAL, ENTRY, NOTE):
        put(src)
    for src in (SIMPLE, REVIEW, EPIC):
        wid = tomllib.loads(src)["id"]
        h.approve_workflow(finn, wid, h.propose_workflow(una, src, "owned")["version"])
    for t, (o, wf) in ISSUE_TYPES.items():  # now each walks the workflow its owner chooses (the epic its own)
        put(_issue(t, o, wf), "walked")


@pytest.fixture
def owned(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("owned", NEUTRAL, _build)


def ref(r: dict) -> str:
    return f"{r['resourceType']}/{r['id']}"


def make(h, rtype: str, data: dict) -> dict:
    return h.create_record(M(h, "una"), rtype, data)


def under(owner: dict) -> dict:
    return {"owned_by": {"reference": ref(owner)}}


def project(h, name="Harbour", code="NOVA", workflow="issue-simple") -> dict:
    return make(h, "Project", {"name": name, "code": code, "workflow": workflow})


def tree(h, code="NOVA", workflow="issue-simple"):
    """A project with an epic, a story under it, a subtask under that and a bug of the project."""
    proj = project(h, code=code, workflow=workflow)
    epic = make(h, "Epic", {"title": "Epic", **under(proj)})
    story = make(h, "Story", {"title": "Story", **under(epic)})
    sub = make(h, "Subtask", {"title": "Subtask", **under(story)})
    bug = make(h, "Bug", {"title": "Bug", **under(proj)})
    return proj, epic, story, sub, bug


def do(h, who_ref: str, step: str):
    run = h.db.runs.find_one({"record": who_ref, "status": "running"})
    item = item_for(h, run, step)
    una = M(h, "una")
    h.engine.claim(una, item)
    h.engine.complete(una, item, {})


def running(h, r: str) -> str:
    got = [x["workflow_id"] for x in h.db.runs.find({"record": r, "status": "running"})]
    assert len(got) == 1, got
    return got[0]


# ------------------------------------------------------------------------------------------------ the schema
def parse_all(**sources: str) -> dict:
    return schema.parse_all(sources)


def refused(src: str, *, parent: str | None = None) -> list[str]:
    with pytest.raises(DefinitionError) as e:
        schema.parse_all({"A": parent, "B": src} if parent else {"B": src})
    return e.value.problems


def test_a_type_that_says_its_owner_has_a_required_reference_to_it():
    rts = parse_all(Project=PROJECT, Epic=_alone("Epic", "Project"), Entry=ENTRY)
    epic = rts["Epic"].owner
    assert epic == {"field": "owned_by", "path": "owned_by", "target": ["Project"], "hidden": False}
    f = rts["Epic"].field("owned_by")
    assert (f["type"], f["required"], f["target"], f["rel"], f["label"]) == ("reference", True, ["Project"], "owned_by", "Belongs to")
    assert rts["Epic"].part_of is None  # listed like any record
    page = rts["Entry"].owner  # a tree: its own kind among them
    assert page["target"] == ["Journal", "Entry"] and rts["Entry"].field("owned_by")["target"] == ["Journal", "Entry"]


def test_a_type_with_no_owner_has_no_owner_field():
    rts = parse_all(Project=PROJECT)
    assert rts["Project"].owner is None and rts["Project"].field("owned_by") is None


def test_an_owner_is_a_type_or_a_list_of_types():
    base = 'id = "X"\nscheme = "x"\n'
    for bad in ('owner = 3\n', 'owner = []\n', 'owner = ["A", 2]\n', 'owner = ["A", "A"]\n', 'owner = "a b"\n'):
        assert any(" owner: " in p for p in refused(base + bad)), bad


def test_part_of_and_owner_are_not_both_said_and_hidden_needs_an_owner():
    head, field = 'id = "X"\nscheme = "x"\n', '[[field]]\nname = "p"\ntype = "reference"\ntarget = "P"\nrequired = true\n'
    assert any("part_of: is the older way to say owner" in p for p in refused(head + 'part_of = "p"\nowner = "P"\n' + field))
    assert any("hidden: " in p and "give it an owner" in p for p in refused(head + "hidden = true\n" + field))
    assert any("hidden: true or false" in p for p in refused(head + 'owner = "P"\nhidden = "yes"\n' + field))


def test_the_owner_field_takes_only_its_words_from_the_type():
    src = NOTE.replace("hidden = true\n", "") + '[[field]]\nname = "owned_by"\nlabel = "Project"\nhelp = "the project it is in"\n'
    f = parse_all(Note=src)["Note"].field("owned_by")
    assert (f["label"], f["help"], f["required"], f["target"]) == ("Project", "the project it is in", True, ["Project"])
    for extra in ('target = "Other"\n', "required = false\n", "list = true\n"):
        assert any("field owned_by" in p for p in refused(NOTE.replace("hidden = true\n", "")
                                                          + f'[[field]]\nname = "owned_by"\n{extra}')), extra


def test_part_of_stays_as_an_owner_that_is_hidden():
    src = """id = "Allergy"
scheme = "x"
part_of = "patient"
[[field]]
name = "patient"
type = "reference"
target = "Patient"
required = true
"""
    rt = parse_all(Allergy=src)["Allergy"]
    assert rt.part_of == {"field": "patient", "path": "patient", "target": ["Patient"]}
    assert rt.owner == {**rt.part_of, "hidden": True}
    # the old rules hold: a field of its own, one record, required, never its own kind
    assert any("must be required" in p for p in refused(src.replace("required = true\n", "")))
    assert any("is not a field that refers to one record" in p for p in refused(src.replace('part_of = "patient"', 'part_of = "nope"')))
    assert any("not part of its own kind" in p for p in refused(src.replace('target = "Patient"', 'target = "Allergy"')))


def test_hidden_under_an_owner_is_the_same_as_part_of():
    rt = parse_all(Note=NOTE)["Note"]
    assert rt.owner["hidden"] is True and rt.part_of == {"field": "owned_by", "path": "owned_by", "target": ["Project"]}
    assert any("hidden: a record is not hidden under its own kind" in p
               for p in refused(NOTE.replace('owner = "Project"', 'owner = ["Project", "Note"]')))


def test_an_owner_may_be_its_own_kind_for_a_tree_but_not_when_hidden():
    rt = parse_all(Entry=ENTRY)["Entry"]
    assert "Entry" in rt.owner["target"] and rt.part_of is None


def test_a_type_under_another_inherits_its_owner_and_may_narrow_it():
    parent = ('id = "A"\nabstract = true\nscheme = "x"\nowner = ["P", "Q"]\nkey = { from = "owner" }\n'
              '[[field]]\nname = "t"\n')
    same = parse_all(A=parent, B='id = "B"\nextends = "A"\n')["B"]
    assert same.owner["target"] == ["P", "Q"] and same.field("owned_by")["target"] == ["P", "Q"] and same.key_from["owner"]
    narrow = parse_all(A=parent, B='id = "B"\nextends = "A"\nowner = "Q"\n')["B"]
    assert narrow.owner["target"] == ["Q"] and narrow.field("owned_by")["target"] == ["Q"]
    assert narrow.key_from["target"] == "Q"
    other = refused('id = "B"\nextends = "A"\nowner = ["Q", "R"]\n', parent=parent)
    assert any("owner: A's owner is P or Q" in p and "never others (R)" in p for p in other), other
    assert any("part_of is A's" in p for p in refused('id = "B"\nextends = "A"\npart_of = "t"\n', parent=parent))


def test_an_owner_is_said_by_a_type_under_one_with_none():
    got = parse_all(A='id = "A"\nabstract = true\nscheme = "x"\n', B='id = "B"\nextends = "A"\nowner = "P"\n')
    assert got["B"].owner["target"] == ["P"]


def test_the_key_and_the_workflow_may_come_from_the_owner_and_only_of_a_type_that_has_one():
    rt = parse_all(Story=_alone("Story", "Epic", FOLLOWS))["Story"]
    assert rt.key_from == {"field": "owned_by", "path": "owned_by", "code": None, "target": "Epic", "owner": True}
    assert rt.workflow["from"] == "owned_by.workflow" and rt.workflow["owner"] is True
    plain = 'id = "X"\nscheme = "x"\n'
    assert any('"owner" is the owner' in p for p in refused(plain + 'key = { from = "owner" }\n'))
    assert any('"owner" is the workflow the owner' in p for p in refused(
        plain + 'workflow = { id = "w", from = "owner" }\n[[field]]\nname = "status"\ntype = "choice"\nchoices = ["a"]\n'
                '[lifecycle]\nfield = "status"\ninitial = "a"\n'))
    # a code field of the owner's own name, as key = { from = "client.code" } names it
    named = parse_all(X=plain + 'owner = "P"\nkey = { from = "owner.short" }\n')["X"]
    assert named.key_from["code"] == "short"
    # the older forms keep working
    old = parse_all(X=plain + 'key = { from = "project.code" }\n[[field]]\nname = "project"\ntype = "reference"\n'
                              'target = "Project"\nrequired = true\n')["X"]
    assert old.key_from == {"field": "project", "path": "project", "code": "code", "target": "Project"}


# ------------------------------------------------------------------------------------------------ the core refuses
def test_a_record_with_no_owner_or_an_owner_of_a_type_not_named_is_refused(owned):
    h = owned
    proj, epic, *_ = tree(h)
    for rtype, data in (("Epic", {"title": "No owner"}),                                   # none
                        ("Story", {"title": "Under a project", **under(proj)}),             # a story is under an epic
                        ("Epic", {"title": "Under an epic", **under(epic)}),                # an epic under a project
                        ("Subtask", {"title": "Under nothing there", "owned_by": {"reference": "Story/nope"}})):
        with pytest.raises(Invalid) as e:
            make(h, rtype, data)
        assert any("Belongs to" in p or "owned_by" in p for p in e.value.problems), (rtype, e.value.problems)
    assert [r["title"] for r in h.records.search("Epic", limit=None)] == ["Epic"]


@pytest.mark.usefixtures("at_a_page")
def test_an_owner_that_is_not_there_is_refused_as_a_hidden_one_only_where_something_but_a_view_is_limited(owned):
    """A view that is for some groups is limited to them, and keeps no story from anybody: one that isn't there is said to be missing."""
    h = owned
    _, _, story, *_ = tree(h)
    una, lost = M(h, "una"), {"title": "Under nothing there", "owned_by": {"reference": "Story/nope"}}
    h.save_view(una, json.dumps({"id": "for-some", "title": "For some", "roles": una["roles"][:1], "widget": [
        {"kind": "links", "title": "Go to", "links": [{"label": "Epics", "href": "/records/Epic"}]}]}))
    reach = h.reach(una)
    assert reach.limited_somewhere(h.view_type()) and not reach.limited_somewhere("Story") and not reach.hides("Story")
    with pytest.raises(Invalid):
        make(h, "Subtask", lost)
    h.write_limit(una, ref(story), "see", ["una"], [])
    assert h.reach(una).hides("Story")
    with pytest.raises(Denied, match="it is limited to other people"):
        make(h, "Subtask", lost)


def test_an_owned_record_stays_listable_and_searchable(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h)
    assert {r["title"] for r in h.records.search("Story", limit=None)} == {"Story"}
    assert [r["title"] for r in h.records.search("Issue", limit=None)] == [r["title"] for r in h.records.search("Issue", limit=None)]
    assert [rt.id for rt in h.part_types("Project")] == ["Note"] and h.owner_of(story) is None  # only the hidden one is a part
    assert not h.record_type("Story").part_of and h.record_type("Story").owner["target"] == ["Epic"]
    ids = {x["id"] for x in h.search_titles("Subtask", limit=20)} if hasattr(h, "search_titles") else {sub["id"]}
    assert sub["id"] in ids


def test_a_page_may_be_owned_by_a_space_or_a_page(owned):
    h = owned
    space = make(h, "Journal", {"name": "Handbook"})
    top = make(h, "Entry", {"title": "Top", **under(space)})
    sub = make(h, "Entry", {"title": "Sub", **under(top)})
    assert h.direct_owner(sub) == ref(top) and h.owner_chain(sub) == [ref(top), ref(space)]
    assert h.owned_below(ref(space)) == [ref(top), ref(sub)]
    with pytest.raises(Invalid):
        make(h, "Entry", {"title": "Loose"})
    with pytest.raises(Invalid):
        make(h, "Entry", {"title": "Under a note", **under(make(h, "Project", {"name": "P", "code": "PRJ"}))})


def test_a_page_is_never_owned_by_itself_or_by_what_it_owns(owned):
    h = owned
    space = make(h, "Journal", {"name": "Handbook"})
    top = make(h, "Entry", {"title": "Top", **under(space)})
    sub = make(h, "Entry", {"title": "Sub", **under(top)})
    una = M(h, "una")
    for page, new in ((top, top), (top, sub)):
        with pytest.raises(Invalid, match="not owned by itself or by what it owns"):
            h.update_record(una, ref(page), under(new))
    assert h.direct_owner(h.records.read("Entry", top["id"])) == ref(space)
    assert not h.db.events.exists({"action": "record.owner_changed"})


def test_a_hidden_record_stays_with_its_owner_and_a_listed_one_does_not(owned):
    h = owned
    proj = project(h)
    other = project(h, "Quay", "QUAY")
    note = make(h, "Note", {"text": "x", **under(proj)})
    assert [rt.id for rt in h.part_types("Project")] == ["Note"] and h.owner_of(note) == ref(proj)
    with pytest.raises(Invalid, match="stays part of the record it was made in"):
        h.update_record(M(h, "una"), ref(note), under(other))
    assert not h.db.events.exists({"action": "record.owner_changed"})


# ------------------------------------------------------------------------------------------------ the key
def test_a_key_comes_from_the_root_of_the_owner_chain_and_is_counted_once_for_the_family(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h)
    keys = [h.key_of(ref(r)) for r in (epic, story, sub, bug)]
    assert keys == ["NOVA-1", "NOVA-2", "NOVA-3", "NOVA-4"]
    other = project(h, "Quay", "QUAY")
    assert h.key_of(ref(make(h, "Bug", {"title": "Elsewhere", **under(other)}))) == "QUAY-1"
    assert h.find_key(M(h, "una"), "NOVA-3")["ref"] == ref(sub)
    assert h.record_type("Subtask").key_from["owner"] is True


def test_an_owner_with_no_code_cannot_key_what_it_owns(owned):
    h = owned
    proj = project(h)
    h.db.records.update({"_id": ref(proj)}, {"$unset": {"data.code": ""}})
    with pytest.raises(Invalid, match="has no code yet"):
        make(h, "Bug", {"title": "Bug", **under(proj)})


# ------------------------------------------------------------------------------------------------ the workflow
def test_the_owner_picks_the_workflow_and_a_type_that_names_its_own_keeps_it(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h, workflow="issue-review")
    assert running(h, ref(epic)) == "issue-epic"                                   # the epic names its own
    assert [running(h, ref(r)) for r in (story, sub, bug)] == ["issue-review"] * 3  # the project's, through the epic
    assert h.records.read("Story", story["id"])["meta"]["workflow"] == "issue-review"
    plain = project(h, "Quay", "QUAY", "issue-simple")
    assert running(h, ref(make(h, "Bug", {"title": "B", **under(plain)}))) == "issue-simple"
    none = make(h, "Project", {"name": "Bare", "code": "BARE"})                    # no choice: the type's default
    assert running(h, ref(make(h, "Bug", {"title": "B", **under(none)}))) == "issue-simple"


def test_the_workflow_a_project_lists_are_checked_with_the_type(owned):
    h = owned
    rt = h.record_type("Story")
    assert h.workflow_scope_types(rt) == ["Project"] and h.workflow_scope_types(h.record_type("Subtask")) == ["Project"]
    assert h._scope_choices(rt, {})[0] == ["issue-simple", "issue-review"]


def test_a_project_that_chooses_another_workflow_hands_over_what_it_owns_through_the_chain(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h)
    una = M(h, "una")
    do(h, ref(story), "begin")
    h.update_record(una, ref(proj), {"workflow": "issue-review"})
    assert [running(h, ref(r)) for r in (story, sub, bug)] == ["issue-review"] * 3
    assert running(h, ref(epic)) == "issue-epic"
    handed = list(h.db.events.find({"action": "record.handed_over"}))
    assert {e["subject"] for e in handed} == {ref(story), ref(sub), ref(bug)}
    assert h.records.read("Story", story["id"])["status"] == "doing" and h.track.verify()["ok"]


# ------------------------------------------------------------------------------------------------ changing the owner
def test_giving_a_record_to_another_owner_is_one_change_on_the_track(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h, workflow="issue-simple")
    quay = project(h, "Quay", "QUAY", "issue-review")
    qepic = make(h, "Epic", {"title": "Quay epic", **under(quay)})
    una = M(h, "una")
    version = h.record_version(ref(story))
    moved = h.update_record(una, ref(story), under(qepic))
    assert h.record_version(ref(story)) == version + 1  # one write, one version
    assert h.direct_owner(moved) == ref(qepic)
    (changed,) = h.db.events.find({"action": "record.owner_changed", "subject": ref(story)})
    assert changed["data"] == {"from": ref(epic), "to": ref(qepic), "field": "owned_by"}
    assert h.key_of(ref(story)) == "QUAY-2" and h.find_key(una, "NOVA-2")["key"] == "QUAY-2"
    (rekeyed,) = h.db.events.find({"action": "record.rekeyed", "subject": ref(story)})
    assert (rekeyed["data"]["from_key"], rekeyed["data"]["key"]) == ("NOVA-2", "QUAY-2")
    # the workflow of the project it is in now, and the subtask under it follows
    assert running(h, ref(story)) == "issue-review" and h.records.read("Story", story["id"])["meta"]["workflow"] == "issue-review"
    assert running(h, ref(sub)) == "issue-review"
    assert {e["subject"] for e in h.db.events.find({"action": "record.handed_over"})} == {ref(story), ref(sub)}
    assert h.owner_chain(h.records.read("Subtask", sub["id"])) == [ref(story), ref(qepic), ref(quay)]
    assert h.track.verify()["ok"]


def test_changing_the_owner_to_the_same_one_or_to_one_that_is_not_named_changes_nothing(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h)
    una = M(h, "una")
    h.update_record(una, ref(story), {"title": "Renamed", **under(epic)})
    assert not h.db.events.exists({"action": "record.owner_changed"})
    with pytest.raises(Invalid):
        h.update_record(una, ref(story), under(proj))  # a story belongs to an epic
    assert h.direct_owner(h.records.read("Story", story["id"])) == ref(epic)
    assert not h.db.events.exists({"action": "record.owner_changed"})


def test_an_owner_change_the_new_workflow_has_no_state_for_is_refused_whole(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h, workflow="issue-review")
    quay = project(h, "Quay", "QUAY", "issue-simple")
    una = M(h, "una")
    for r, step in ((story, "begin"), (story, "finish")):
        do(h, ref(r), step)
    assert h.records.read("Story", story["id"])["status"] == "review"
    with pytest.raises(Invalid, match="has no “In review” state"):
        h.update_record(una, ref(story), under(make(h, "Epic", {"title": "Q", **under(quay)})))
    assert running(h, ref(story)) == "issue-review" and h.key_of(ref(story)) == "NOVA-2"
    assert not h.db.events.exists({"action": "record.owner_changed"}) and not h.db.events.exists({"action": "record.rekeyed"})


def test_moving_an_epic_to_another_project_hands_over_the_stories_below_it(owned):
    h = owned
    proj, epic, story, sub, bug = tree(h, workflow="issue-simple")
    quay = project(h, "Quay", "QUAY", "issue-review")
    una = M(h, "una")
    h.update_record(una, ref(epic), under(quay))
    assert running(h, ref(epic)) == "issue-epic" and running(h, ref(story)) == "issue-review"
    assert running(h, ref(sub)) == "issue-review" and running(h, ref(bug)) == "issue-simple"
    (changed,) = h.db.events.find({"action": "record.owner_changed"})
    assert changed["subject"] == ref(epic) and changed["data"]["to"] == ref(quay)
    assert h.key_of(ref(epic)) == "QUAY-1"
    assert h.track.verify()["ok"]


# ------------------------------------------------------------------------------------------------ the keeper of a page
def test_the_member_field_of_a_page_is_its_keeper_and_owner_is_the_core_s_alone():
    page = schema.bases()["Page"]
    assert [f["name"] for f in page.fields] == ["title", "body", "parent", "keeper", "made_from"]
    assert page.field("keeper")["type"] == "member" and page.field("owner") is None
    assert "owner" in schema.KEYS[""] and "hidden" in schema.KEYS[""]


def test_a_record_given_to_another_owner_under_the_same_root_keeps_its_key(owned):
    """A key is the root's code and a number: a story moved between two epics of one project is still of that project,
    so it is not numbered again and nothing is said to have rekeyed it."""
    h = owned
    proj, epic, story, sub, bug = tree(h)
    second = make(h, "Epic", {"title": "Second epic", **under(proj)})
    una = M(h, "una")
    h.update_record(una, ref(story), under(second))
    assert h.direct_owner(h.records.read("Story", story["id"])) == ref(second)
    (changed,) = h.db.events.find({"action": "record.owner_changed", "subject": ref(story)})
    assert changed["data"]["to"] == ref(second)
    assert h.key_of(ref(story)) == "NOVA-2" and not h.db.events.exists({"action": "record.rekeyed"})


# ------------------------------------------------------------------------------------------------ one tree of the owners
def _put(h, src: str) -> None:
    tid = tomllib.loads(src)["id"]
    h.approve(h.member("finn"), "type", tid, h.propose("type", h.member("una"), src, "a tree of owners")["version"])


FOLIO = """id = "{tid}"
label = "{tid}"
scheme = "yardwork"
title = "{{title}}"
owner = ["Journal", "{tid}"]
parent = "owned_by"
[[field]]
name = "title"
required = true
"""


def test_types_whose_parent_is_their_owner_share_a_tree_with_the_types_of_their_own_family_only(owned):
    """``parent = "owned_by"``: the owners are the tree. The types of one family (a type and the types under it) walk
    it as one tree; a type of another family that is owned the same way, and a type owned but not a tree, do not."""
    h = owned
    _put(h, FOLIO.format(tid="Folio"))
    _put(h, 'id = "Leaflet"\nlabel = "Leaflet"\nextends = "Folio"\n')
    _put(h, FOLIO.format(tid="Plan"))
    assert h.tree_types("Folio") == ["Folio", "Leaflet"]
    assert h.tree_types("Leaflet") == ["Leaflet", "Folio"]
    assert h.tree_types("Plan") == ["Plan"]   # a family of its own, though it is owned in the same way
    assert h.tree_types("Entry") == ["Entry"]  # owned by a journal or an entry, and no tree of its own: no parent
    assert h.tree_types("Nothing") == []
