"""A folder type that says ``[package]`` governs the records below it (the core's one mechanism for a controlled bundle:
a month's file, a proposal, a released set of templates). Its lifecycle state decides what may be done below it: each
state is one of four holds, editable (the usual grants), locked (only a run about the package itself writes below it),
frozen (no one does) and let go (it no longer governs: what is below follows its own workflows). While it governs, what is
below has its own workflow suspended and its own state moved only by the package's; it waits for work open below it; one
signature covers a manifest of everything below, each record with the version and hash it had.

Everything here is made up for the boatyard (the neutral organization): a Binder (the package, in a Shelf), a Section
(a folder in it) and a Leaf (a page in it, walked by its own workflow, with another to fill it in). Nothing is any
module's."""
import shutil
import tomllib

import pytest

from conftest import M, item_for, off_the_list, set_access, snapshot_hub
from nova import schema
from nova.hub import Denied, Hub, Invalid
from nova.schema import DefinitionError
from test_core_is_neutral import NEUTRAL

# ------------------------------------------------------------------------------------------------ the types
SHELF = """id = "Shelf"
label = "Shelf"
scheme = "yardwork"
title = "{name}"
[[field]]
name = "name"
required = true
"""
BINDER = """id = "Binder"
extends = "Folder"
owner = "Shelf"
key = "BND"
label = "Binder"
plural = "Binders"
scheme = "yardwork"
title = "{title}"
[navigator]
tops = "Shelves"
[[field]]
name = "title"
required = true
[[field]]
name = "parent"
type = "reference"
target = ["Binder"]
rel = "parent"
[[field]]
name = "status"
type = "choice"
choices = ["drafting", "review", "released", "closed"]
[lifecycle]
terminal = ["closed"]
field = "status"
initial = "drafting"
[[lifecycle.transition]]
from = ["drafting"]
to = "review"
label = "Send for review"
[[lifecycle.transition]]
from = ["review"]
to = "drafting"
label = "Send back"
[[lifecycle.transition]]
from = ["drafting", "review"]
to = "released"
label = "Release"
[[lifecycle.transition]]
from = ["released"]
to = "drafting"
label = "Revise"
[[lifecycle.transition]]
from = ["drafting", "released"]
to = "closed"
label = "Close"
[[signature]]
meaning = "approved"
[package]
contents = ["Section", "Leaf"]
editable = ["drafting"]
locked = ["review"]
frozen = ["closed"]
let_go = ["released"]
signed = "approved"
sign_before = ["released", "closed"]
"""
SECTION = """id = "Section"
extends = "Folder"
owner = ["Binder", "Section"]
key = "SEC"
label = "Section"
plural = "Sections"
scheme = "yardwork"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "parent"
type = "reference"
target = ["Section"]
rel = "parent"
"""
LEAF = """id = "Leaf"
extends = "Page"
owner = ["Shelf", "Binder", "Section", "Crate"]
key = "LEF"
label = "Leaf"
plural = "Leaves"
scheme = "yardwork"
title = "{title}"
layout = "record"
[[field]]
name = "title"
required = true
[[field]]
name = "parent"
type = "reference"
target = ["Section"]
rel = "parent"
[[field]]
name = "status"
type = "choice"
choices = ["draft", "final", "withdrawn"]
[lifecycle]
terminal = ["final", "withdrawn"]
field = "status"
initial = "draft"
final = ["final"]
[[lifecycle.transition]]
from = ["draft"]
to = "withdrawn"
label = "Withdraw"
"""
CRATE = """id = "Crate"
extends = "Folder"
owner = ["Shelf", "Section"]
key = "CRT"
label = "Crate"
plural = "Crates"
scheme = "yardwork"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "parent"
type = "reference"
target = ["Crate"]
rel = "parent"
[[field]]
name = "status"
type = "choice"
choices = ["open", "shut"]
[lifecycle]
terminal = ["shut"]
field = "status"
initial = "open"
[[lifecycle.transition]]
from = ["open"]
to = "shut"
[package]
contents = ["Leaf"]
editable = ["open"]
frozen = ["shut"]
"""
OWN = 'workflow = { id = "leaf-flow" }\n'

LEAF_FLOW = """id = "leaf-flow"
title = "Write a leaf"
record = "Leaf"
[start]
to = "draft"
[[state]]
id = "draft"
label = "Draft"
tone = "active"
[[state.work]]
id = "write"
title = "Write it"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "written"
from = "draft"
to = "final"
[[state]]
id = "final"
label = "Final"
tone = "done"
terminal = true
"""
LEAF_FILL = """id = "leaf-fill"
title = "Fill a leaf"
record = "Leaf"
[start]
to = "filling"
[[state]]
id = "filling"
label = "Filling"
[[state.work]]
id = "fill"
title = "Fill it in"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "filled"
from = "filling"
to = "filled"
[[state]]
id = "filled"
label = "Filled"
terminal = true
"""
BINDER_FLOW = """id = "binder-flow"
title = "Work the binder"
record = "Binder"
[start]
to = "drafting"
[[state]]
id = "drafting"
label = "Drafting"
[[state.work]]
id = "check"
title = "Check the binder"
kind = "task"
[[state.work.fields]]
name = "note"
type = "text"
[[edge]]
id = "checked"
from = "drafting"
to = "review"
[[state]]
id = "review"
label = "Review"
terminal = true
"""


def _build(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")

    def put_type(src):
        tid = tomllib.loads(src)["id"]
        try:
            v = h.propose("type", una, src, "binders")["version"]
        except Invalid as exc:
            raise AssertionError(f"{tid}: {exc.problems}") from None
        h.approve(finn, "type", tid, v)

    def put_flow(src, exit):
        """A workflow, and its lists: the yard lead starts it and takes the exit out of its one task."""
        wid = tomllib.loads(src)["id"]
        h.approve_workflow(finn, wid, h.propose_workflow(una, src, "binders")["version"])
        set_access(h, wid, start=["yard-lead"], exits={exit: ["yard-lead"]}, by="una", approved_by="finn")
    for src in (SHELF, BINDER, SECTION, CRATE, LEAF):
        put_type(src)
    for src, exit in ((LEAF_FLOW, "written"), (LEAF_FILL, "filled"), (BINDER_FLOW, "checked")):
        put_flow(src, exit)
    put_type(LEAF.replace('layout = "record"\n', 'layout = "record"\n' + OWN))   # now each leaf is walked by its own workflow


@pytest.fixture
def yard(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("package-folder", NEUTRAL, _build)


# ------------------------------------------------------------------------------------------------ helpers
def ref(r: dict) -> str:
    return f"{r['resourceType']}/{r['id']}"


def under(owner: dict | str) -> dict:
    return {"owned_by": {"reference": owner if isinstance(owner, str) else ref(owner)}}


def make(h, rtype: str, data: dict, who: str = "una") -> dict:
    return h.create_record(M(h, who), rtype, data)


def binder(h, title="Annual file", **more) -> dict:
    shelf = make(h, "Shelf", {"name": f"Shelf for {title}"})
    return make(h, "Binder", {"title": title, **under(shelf), **more})


def shelf_of(h, b: dict) -> dict:
    """The shelf a binder is kept on: a record stays in the space it is kept in, so what moves in or out of a binder moves
    to and from this shelf, never to another."""
    return h.records.read("Shelf", schema.ref_of(h.records.read("Binder", b["id"])["owned_by"]).split("/", 1)[1])


def leaf(h, owner, title="Hull plan", who="una") -> dict:
    return make(h, "Leaf", {"title": title, **under(owner)}, who)


def move(h, r, to, who="una", **kw):
    return h.move_record(M(h, who), r if isinstance(r, str) else ref(r), to, **kw)


def edit(h, r, data, who="una", **kw):
    return h.update_record(M(h, who), r if isinstance(r, str) else ref(r), data, **kw)


def state(h, r) -> str:
    rec = h.records.read(*(r if isinstance(r, str) else ref(r)).split("/", 1))
    return rec["status"]


def runs_of(h, r, status="running") -> list[dict]:
    return list(h.db.runs.find({"record": r if isinstance(r, str) else ref(r), "status": status}))


def start(h, wid: str, r) -> dict:
    return h.engine.start(M(h, "una"), wid, record=r if isinstance(r, str) else ref(r))


def finish(h, run: dict, step: str) -> None:
    item = item_for(h, run, step)
    una = M(h, "una")
    h.engine.claim(una, item)
    h.engine.complete(una, item, {})


def sign(h, r, who="una"):
    return h.sign_record(M(h, who), r if isinstance(r, str) else ref(r), "approved")


def release(h, b: dict) -> None:
    sign(h, b)
    move(h, b, "released")


# ------------------------------------------------------------------------------------------------ the schema
def refused(src: str, **swap) -> list[str]:
    for old, new in swap.items():
        pass
    with pytest.raises(DefinitionError) as e:
        schema.parse_all({"B": src})
    return e.value.problems


def edited(old: str, new: str) -> str:
    assert old in BINDER, old
    return BINDER.replace(old, new, 1)


def test_a_package_says_its_holds_and_a_kind_of_it_keeps_them():
    rts = schema.parse_all({"Binder": BINDER})
    pk = rts["Binder"].package
    assert pk["contents"] == ["Section", "Leaf"] and pk["signed"] == "approved"
    assert pk["hold"] == {"drafting": "editable", "review": "locked", "closed": "frozen", "released": "let_go"}
    kind = BINDER.replace('id = "Binder"\nextends = "Folder"', 'id = "Ledger"\nextends = "Binder"').replace('key = "BND"\n', "")
    kind = "\n".join(line for line in kind.splitlines() if not line.startswith("[package]")
                     and not line.startswith(("contents", "editable", "locked", "frozen", "let_go", "signed", "sign_before")))
    kind = kind.split("[[field]]")[0] + "\n"   # a kind says no more of its own than its name and what it adds
    got = schema.parse_all({"Binder": BINDER, "Ledger": kind.replace('owner = "Shelf"\n', "").replace('tops = "Shelves"', "")
                            .replace("[navigator]\n", "")})
    assert got["Ledger"].package == pk   # a kind keeps its parent's holds


def test_a_kind_of_package_may_not_say_other_holds():
    kind = 'id = "Ledger"\nextends = "Binder"\n[package]\ncontents = ["Leaf"]\neditable = ["drafting"]\n'
    with pytest.raises(DefinitionError) as e:
        schema.parse_all({"Binder": BINDER, "Ledger": kind})
    assert any("package is Binder's" in p for p in e.value.problems)


@pytest.mark.parametrize("src, words", [
    (edited('let_go = ["released"]\n', ""), "every state has a hold"),
    (edited('frozen = ["closed"]', 'frozen = ["closed", "review"]'), "in both locked and frozen"),
    (edited('editable = ["drafting"]', 'editable = ["drafting", "gone"]'), "'gone' is not a state"),
    (edited('sign_before = ["released", "closed"]', 'sign_before = ["review"]'), "not a frozen or let_go state"),
    (edited('signed = "approved"\n', ""), "name the signature it needs"),
    (edited('contents = ["Section", "Leaf"]', "contents = []"), "the record types it governs"),
    (edited('contents = ["Section", "Leaf"]', 'contents = ["Binder"]'), "does not govern its own kind"),
    (edited('contents = ["Section", "Leaf"]', 'contents = "Leaf"'), "the record types it governs"),
    (edited('editable = ["drafting"]', 'editable = "drafting"'), "a list of lifecycle states"),
    (edited('locked = ["review"]', 'lockd = ["review"]'), 'unknown key "lockd"'),
    (BINDER.replace('extends = "Folder"', 'extends = "Page"'), "only a type under the core Folder"),
    (BINDER.replace('extends = "Folder"\n', ""), "only a type under the core Folder"),
], ids=["a state with no hold", "a state in two holds", "a hold names a state it has not",
        "sign_before in a locked state", "sign_before without signed", "no contents", "contents its own kind",
        "contents not a list", "a hold not a list", "a typo in the table", "under Page", "under no base"])
def test_a_package_that_is_unsound_is_refused_in_words(src, words):
    assert any(words in p for p in refused(src)), refused(src)


def test_a_package_needs_a_lifecycle_to_have_states_to_hold():
    bare = "\n".join(line for line in BINDER.splitlines() if not line.startswith(("signed", "sign_before")))
    cut = bare[:bare.index("[[field]]\nname = \"status\"")] + bare[bare.index("[[signature]]"):]
    assert any("needs a lifecycle" in p for p in refused(cut.replace('signed = "approved"', "")))


UNSIGNED = edited('[[signature]]\nmeaning = "approved"\n', "")


@pytest.mark.parametrize("src", [edited('signed = "approved"', 'signed = "agreed"'), UNSIGNED],
                         ids=["another meaning than its own", "a type with no signature"])
def test_a_package_whose_signed_is_no_signature_of_its_type_is_refused(yard, src):
    with pytest.raises(Invalid) as e:
        yard.propose("type", M(yard, "una"), src, "checking")
    assert any("not a signature the type carries" in p for p in e.value.problems), e.value.problems


def test_an_organizations_own_package_without_its_signature_is_refused_at_install(monkeypatch, tmp_path):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    pack = tmp_path / "unsigned-yard"
    shutil.copytree(NEUTRAL, pack)
    for name, src in (("Shelf", SHELF), ("Binder", UNSIGNED)):
        (pack / "types" / f"{name}.toml").write_text(src)
    with pytest.raises(Invalid) as e:
        Hub(None, pack=str(pack)).install(str(pack))
    assert any("not a signature the type carries" in p for p in e.value.problems), e.value.problems


def test_the_types_a_package_names_must_be_owned_below_it_and_packages_do_not_nest(yard):
    h, una, finn = yard, M(yard, "una"), M(yard, "finn")

    def problems(src: str) -> list[str]:
        with pytest.raises(Invalid) as e:
            h.propose("type", una, src, "checking")
        return e.value.problems
    stray = LEAF.replace('id = "Leaf"', 'id = "Stray"').replace('label = "Leaf"', 'label = "Stray"').replace('key = "LEF"', 'key = "STR"').replace(
        'owner = ["Shelf", "Binder", "Section", "Crate"]', 'owner = ["Shelf"]')
    h.approve(finn, "type", "Stray", h.propose("type", una, stray, "a type owned by a shelf only")["version"])
    wider = BINDER.replace('contents = ["Section", "Leaf"]', 'contents = ["Section", "Leaf", "Stray"]')
    assert any("Stray is not owned by Binder" in p for p in problems(wider))   # never below a binder
    # a type named as contents that is not there yet is checked when it arrives
    h.approve(finn, "type", "Binder", h.propose("type", una, BINDER.replace(
        'contents = ["Section", "Leaf"]', 'contents = ["Section", "Leaf", "Later"]'), "later")["version"])
    later = LEAF.replace('id = "Leaf"', 'id = "Later"').replace('label = "Leaf"', 'label = "Later"').replace('key = "LEF"', 'key = "LTR"').replace(
        'owner = ["Shelf", "Binder", "Section", "Crate"]', 'owner = ["Shelf"]')
    assert any("Later is not owned by Binder" in p for p in problems(later))
    nested = BINDER.replace('id = "Binder"', 'id = "Cabinet"').replace('label = "Binder"', 'label = "Cabinet"').replace('key = "BND"', 'key = "CAB"').replace(
        'owner = "Shelf"', 'owner = ["Shelf", "Binder"]').replace('tops = "Shelves"', 'tops = "Cabinets"')
    assert any("Cabinet is owned by Binder: packages do not nest" in p for p in problems(nested))
    holding = BINDER.replace('id = "Binder"', 'id = "Cabinet"').replace('label = "Binder"', 'label = "Cabinet"').replace('key = "BND"', 'key = "CAB"').replace(
        'contents = ["Section", "Leaf"]', 'contents = ["Section", "Leaf", "Binder"]')
    assert any("Binder is a package itself" in p for p in problems(holding))


def test_a_package_is_never_made_below_another_whatever_the_types_say(yard):
    h = yard
    b = binder(h)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    with pytest.raises(Invalid) as no:
        make(h, "Crate", {"title": "Spares", **under(sec)})
    assert "is not kept below" in " ".join(no.value.problems) and "never another template or document package" in " ".join(no.value.problems)
    crate = make(h, "Crate", {"title": "Spares", **under(make(h, "Shelf", {"name": "Else"}))})
    with pytest.raises(Invalid, match="a package holds documents and folders, never another"):   # nor moved there: refused at once, and not asked first
        edit(h, crate, under(sec))
    inside = leaf(h, crate, "Part list")   # a package of its own kind holds its own leaves
    assert h.package_of(h.records.read("Leaf", inside["id"])).ref == ref(crate)


def test_a_record_is_kept_at_the_top_of_what_its_type_may_be_kept_in_and_the_tree_cannot_name(yard):
    """A leaf may be kept in a binder, and only a section can be the folder it sits in: straight in the binder it is at the top there. In a
    section it sits in that section, said by hand or not. Undo: refuse every owner that is no space (``place_problems``)."""
    h = yard
    b = binder(h)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    top, low = leaf(h, b, "Cover note"), leaf(h, sec)
    assert schema.ref_of(top["owned_by"]) == ref(b) and not top.get("parent")
    assert schema.ref_of(low["parent"]) == ref(sec)
    with pytest.raises(Invalid) as no:   # kept in the section, and said to be at the top
        h.update_record(M(h, "una"), ref(low), {"parent": None, "title": "Hull plan 2", **under(sec)})
    assert "kept in a space" in " ".join(no.value.problems)


# ------------------------------------------------------------------------------------------------ what is below
def test_what_is_below_a_package_is_found_through_its_owners_at_any_depth(yard):
    h = yard
    b = binder(h)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    inner = make(h, "Section", {"title": "Wooden", **under(sec)})
    doc = leaf(h, inner)
    top = leaf(h, b, "Cover note")
    loose = leaf(h, make(h, "Shelf", {"name": "Other"}), "Loose")
    assert h.package_contents(ref(b)) == [ref(sec), ref(top), ref(inner), ref(doc)] or \
        sorted(h.package_contents(ref(b))) == sorted([ref(sec), ref(inner), ref(doc), ref(top)])
    pkg = h.package_of(h.records.read("Leaf", doc["id"]))
    assert (pkg.ref, pkg.state, pkg.hold) == (ref(b), "drafting", "editable") and pkg.governs
    assert sorted(pkg.contents) == sorted(h.package_contents(ref(b)))
    assert h.package_of(h.records.read("Leaf", loose["id"])) is None   # below a shelf: no package
    assert h.package_of(h.records.read("Binder", b["id"])) is None


def test_the_holder_is_who_has_the_open_work_of_a_run_about_the_package_else_its_keeper(yard):
    h = yard
    una = M(h, "una")
    b = binder(h, keeper=M(h, "finn")["id"])
    pkg = h.package_of(h.records.read("Leaf", leaf(h, b)["id"]))
    assert pkg.holder == M(h, "finn")["name"]   # no work open: the keeper
    run = start(h, "binder-flow", b)
    item = item_for(h, run, "check")
    h.engine.claim(una, item)
    assert h.package_of(h.records.read("Leaf", leaf(h, b, "Another")["id"])).holder == una["name"]


# ------------------------------------------------------------------------------------------------ the holds
def test_editable_is_the_usual_grants_and_a_new_leaf_is_not_walked_by_its_own_workflow(yard):
    h = yard
    b = binder(h)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    a = leaf(h, sec)
    edit(h, a, {"title": "Hull plan, rev A"})
    assert not h.db.runs.find_one({"record": ref(a)})   # suspended: nothing walks it while the binder governs
    loose = leaf(h, make(h, "Shelf", {"name": "Other"}), "Loose")
    assert len(runs_of(h, loose)) == 1   # outside a package it is walked as ever


def test_locked_refuses_adds_edits_moves_in_and_moves_out_in_words_naming_the_holder(yard):
    h = yard
    b = binder(h, keeper=M(h, "finn")["id"])
    a = leaf(h, b)
    outside = leaf(h, shelf_of(h, b), "Outside")
    move(h, b, "review")
    said = "Annual file" if not h.key_of(ref(b)) else h.key_of(ref(b))
    with pytest.raises(Invalid) as e:
        leaf(h, b, "Late addition")
    assert str(e.value) == f"{said} is review (locked): its leaves are not added while it is. {M(h, 'finn')['name']} holds it"
    with pytest.raises(Invalid, match="its leaves are not changed while it is"):
        edit(h, a, {"title": "Changed"})
    with pytest.raises(Invalid, match="its leaves are not moved out while it is"):
        edit(h, a, under(shelf_of(h, b)))
    with pytest.raises(Invalid, match="its leaves are not moved in while it is"):
        edit(h, outside, under(b))
    sec_owner = make(h, "Shelf", {"name": "Else"})
    assert state(h, a) == "draft" and h.records.read("Leaf", a["id"])["title"] == "Hull plan"
    assert sec_owner and h.records.read("Leaf", outside["id"]) is not None
    with pytest.raises(Invalid, match="its sections are not added"):
        make(h, "Section", {"title": "Late", **under(b)})


def test_locked_lets_a_run_about_the_package_write_below_it_and_no_other_run(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    mine = start(h, "binder-flow", b)
    other_leaf = leaf(h, make(h, "Shelf", {"name": "Other"}), "Outside")
    theirs = start(h, "leaf-fill", other_leaf)
    move(h, b, "review")
    edit(h, a, {"title": "Dated by the release"}, run_id=mine["id"])   # the package's own run
    assert h.records.read("Leaf", a["id"])["title"] == "Dated by the release"
    with pytest.raises(Invalid, match="not changed"):   # a run about something else is no one the lock lets by
        edit(h, a, {"title": "By another run"}, run_id=theirs["id"])
    assert h.records.read("Leaf", a["id"])["title"] == "Dated by the release"


def test_frozen_lets_no_one_write_below_it_not_even_its_own_run(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    mine = start(h, "binder-flow", b)
    sign(h, b)
    move(h, b, "closed")
    assert state(h, b) == "closed"
    for kw in ({}, {"run_id": mine["id"]}):
        with pytest.raises(Invalid, match=r"is closed \(frozen\): its leaves are not changed while it is"):
            edit(h, a, {"title": "Never"}, **kw)
    with pytest.raises(Invalid, match="its leaves are not added"):
        leaf(h, b, "Never added")
    assert h.records.read("Leaf", a["id"])["title"] == "Hull plan"


def test_a_pack_upgrade_is_let_through_a_lock_and_a_freeze(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    sign(h, b)
    move(h, b, "closed")
    h._upgrading = True
    try:
        edit(h, a, {"title": "Mended by an upgrade"})
    finally:
        h._upgrading = False
    assert h.records.read("Leaf", a["id"])["title"] == "Mended by an upgrade"


def test_a_package_state_moves_only_by_its_own_workflow_never_by_hand_while_it_governs(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    with pytest.raises(Denied, match="that package's own workflow moves it, not a person") as hand:
        move(h, a, "withdrawn")   # the screen says so before anyone tries
    with pytest.raises(Denied) as plain:
        edit(h, a, {"status": "withdrawn"})   # its state written without a move is refused in the same words
    assert str(plain.value) == str(hand.value) == f"it is in {h.key_of(ref(b))}, which is drafting: that package's own workflow moves it, not a person"
    other = start(h, "leaf-fill", a)
    with pytest.raises(Invalid, match="moved by that package's own workflow while it is drafting, not by hand"):
        edit(h, a, {"status": "withdrawn"}, run_id=other["id"])   # nor does work that is not the package's
    h.engine.stop(M(h, "una"), other["id"], "set aside", None)
    mine = start(h, "binder-flow", b)
    edit(h, a, {"status": "withdrawn"}, run_id=mine["id"])   # its run does
    assert state(h, a) == "withdrawn"
    options = {o["t"]["to"]: o["why"] for o in h.move_options(M(h, "una"), h.record_type("Leaf"), ref(a),
                                                               h.records.read("Leaf", a["id"]))}
    assert options == {} or all(w is None or "package" in w for w in options.values())


def test_a_leaf_with_work_of_its_own_open_does_not_move_into_a_package(yard):
    h = yard
    b = binder(h)
    out = leaf(h, shelf_of(h, b), "Outside")
    assert len(runs_of(h, out)) == 1
    with pytest.raises(Invalid, match=r"still in the work “Write a leaf” \(run \S+\): it joins .* when that is done"):
        edit(h, out, under(b))
    h.engine.stop(M(h, "una"), runs_of(h, out)[0]["id"], "set aside", None)
    edit(h, out, under(b))   # nothing walks it now
    assert h.package_of(h.records.read("Leaf", out["id"])).ref == ref(b)


def test_who_may_not_open_the_package_is_told_a_package_it_is_in_and_no_more(yard, monkeypatch):
    """No module here: whatever type a package is, the words a refusal is made of ask who they are for, once and in one place."""
    h = yard
    b = binder(h)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    a, out = leaf(h, sec), leaf(h, shelf_of(h, b), "Outside")
    old = make(h, "Binder", {"title": "Old file", **under(shelf_of(h, b))})
    low = make(h, "Section", {"title": "Loose", **under(old)})
    leaf(h, low, "Keel plan")
    release(h, old)   # let go: its leaf is walked by its own workflow again
    filling = start(h, "leaf-fill", a)   # work on it that is not the package's
    una, finn = M(h, "una"), M(h, "finn")   # a leaf is withdrawn from any state, so one could be made there but for the package
    h.approve(finn, "type", "Leaf", h.propose("type", una, LEAF.replace('layout = "record"\n', 'layout = "record"\n' + OWN).replace(
        'from = ["draft"]\nto = "withdrawn"', 'from = ["*"]\nto = "withdrawn"'), "from any state")["version"])
    acts = {"a package below it": lambda: make(h, "Crate", {"title": "Spares", **under(sec)}),
            "move it by hand": lambda: move(h, a, "withdrawn"),
            "write its state": lambda: edit(h, a, {"status": "withdrawn"}),
            "other work writes its state": lambda: edit(h, a, {"status": "withdrawn"}, run_id=filling["id"]),
            "make one in another state": lambda: make(h, "Leaf", {"title": "Mast plan", "status": "withdrawn", **under(sec)}),
            "one with work open": lambda: edit(h, out, under(sec)),
            "a folder with work open in it": lambda: edit(h, low, under(sec))}

    def said() -> dict[str, str]:
        got = {}
        for name, act in acts.items():
            with pytest.raises((Invalid, Denied)) as no:
                act()
            got[name] = " ".join([str(no.value), *(getattr(no.value, "problems", None) or [])])
        return got
    name = h.key_of(ref(b)) or "Annual file"
    assert not [n for n, w in said().items() if name not in w]
    with monkeypatch.context() as closed:
        off_the_list(h, closed, ("Binder", "Crate"))
        others = said()
    assert not [(n, x) for n, w in others.items() for x in (name, "Annual file", "BND", "Binder", "binder", "drafting") if x in w], others
    words = {"a package below it": "Crate is not kept below a package it is in: a package holds documents and folders, never another template or document package",
             "move it by hand": "it is moved by the workflow of a package it is in, not by a person",
             "write its state": "it is moved by the workflow of a package it is in, not by a person",
             "other work writes its state": "It is moved by the workflow of a package it is in, not by hand",
             "make one in another state": "it is moved by the workflow of a package it is in, not by a person",
             "one with work open": "): it is moved there when that is done", "a folder with work open in it": "). It is moved there when that is done"}
    assert not {n: w for n, w in others.items() if words[n] not in w}
    h.engine.stop(una, filling["id"], "set aside", None)
    release(h, b)
    off_the_list(h, monkeypatch, ("Binder", "Crate"))
    with pytest.raises(Invalid) as no:
        leaf(h, sec, "New")
    assert str(no.value).startswith("A package it is in takes nothing new.")


def test_a_folder_with_work_of_its_own_open_below_it_does_not_move_into_a_package(yard):
    h = yard
    old = binder(h, "Released file")
    new = make(h, "Binder", {"title": "Open file", **under(shelf_of(h, old))})   # on the same shelf: a record stays in its space
    sec = make(h, "Section", {"title": "Hulls", **under(old)})
    inner = make(h, "Section", {"title": "Wooden", **under(sec)})
    a, b = leaf(h, inner, "Hull plan"), leaf(h, inner, "Keel plan")
    release(h, old)   # let go: each leaf is walked by its own workflow again
    assert len(runs_of(h, a)) == 1 and len(runs_of(h, b)) == 1
    with pytest.raises(Invalid, match=r"Hulls has 2 records below it with work of its own open: .*“Write a leaf” "
                                      r"\(run \S+\).*\. It joins .* when that is done"):
        edit(h, sec, under(new))   # whichever way it is moved: its owner ...
    target = make(h, "Section", {"title": "Target", **under(new)})
    with pytest.raises(Invalid, match="has 2 records below it"):
        edit(h, sec, {"parent": {"reference": ref(target)}, **under(target)})   # ... and under a folder of it
    assert h.package_of(h.records.read("Section", sec["id"])).ref == ref(old) and h.package_contents(ref(new)) == [ref(target)]
    h.engine.stop(M(h, "una"), runs_of(h, a)[0]["id"], "set aside", None)
    with pytest.raises(Invalid, match=r"Hulls has 1 record below it with work of its own open: Keel plan is still"):
        edit(h, sec, under(new))
    h.engine.stop(M(h, "una"), runs_of(h, b)[0]["id"], "set aside", None)
    edit(h, sec, under(new))   # nothing walks them now
    assert h.package_of(h.records.read("Leaf", a["id"])).ref == ref(new)
    assert sorted(h.package_contents(ref(new))) == sorted([ref(target), ref(sec), ref(inner), ref(a), ref(b)])


def closed_to(h, monkeypatch, who: tuple[str, ...], *refs: str) -> None:
    """From now on ``who`` may not open these records; they open the others of their types as before."""
    kept = type(h).kept_from
    monkeypatch.setattr(type(h), "kept_from", lambda self, member, r, *a, **k:
                        (r in refs and (member or {}).get("id") in who) or kept(self, member, r, *a, **k))


def test_a_folder_not_moved_over_work_the_reader_may_not_open_says_there_is_some_and_whom_to_ask(yard, monkeypatch):
    h = yard
    una, finn = M(h, "una"), M(h, "finn")
    old = binder(h, "Released file")
    new = make(h, "Binder", {"title": "Open file", "keeper": finn["id"], **under(shelf_of(h, old))})
    h.assign(una, ref(new), finn["id"])
    sec = make(h, "Section", {"title": "Hulls", **under(old)})
    seen, a, b = (leaf(h, sec, t) for t in ("Hull plan", "Keel plan", "Mast plan"))
    release(h, old)
    runs = {r: runs_of(h, x)[0]["id"] for r, x in (("seen", seen), ("a", a), ("b", b))}

    def said() -> str:
        with pytest.raises(Invalid) as no:
            edit(h, sec, under(new))
        return str(no.value)
    assert "Hulls has 3 records below it" in said() and "Keel plan" in said() and "Mast plan" in said()
    gone = ("Keel plan", "Mast plan", ref(a), ref(b), runs["a"], runs["b"])
    asks = f"omething below it that may not be open to you has work of its own open (ask {finn['name']}, who has {h.key_of(ref(new)) or 'Open file'})."
    closed_to(h, monkeypatch, ("una",), ref(a), ref(b))
    now = said()
    assert now.startswith("Hulls has 1 record below it with work of its own open: Hull plan is still in the work") and f"S{asks}" in now
    assert not [w for w in gone if w in now] and now.endswith("when that is done")
    h.engine.stop(una, runs["seen"], "set aside", None)
    now = said()
    assert now.startswith(f"Hulls is not moved there yet: s{asks}") and not [w for w in (*gone, "Write a leaf", "2", "two") if w in now.replace(h.key_of(ref(new)) or "", "")]
    closed_to(h, monkeypatch, ("una", "finn"), ref(a), ref(b))         # nobody to name who could open it
    assert "has work of its own open. It joins" in said() and "ask" not in said() and "Finn" not in said()


def test_a_leaf_moved_out_of_a_package_is_picked_up_by_its_own_workflow(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    assert not runs_of(h, a)
    edit(h, a, under(shelf_of(h, b)))
    assert len(runs_of(h, a)) == 1 and state(h, a) == "draft"


# ------------------------------------------------------------------------------------------------ waiting
def test_a_package_waits_for_the_work_open_below_it_named_in_words(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b, "Cost volume")
    fill = start(h, "leaf-fill", a)
    for to in ("review",):
        with pytest.raises(Denied, match=r"waits: Cost volume is still in the work “Fill a leaf” \(run " + fill["id"]):
            move(h, b, to)
    sign(h, b)
    with pytest.raises(Denied, match="waits: Cost volume is still in the work"):
        move(h, b, "released")   # nor does a package let go while it waits
    assert state(h, b) == "drafting"
    finish(h, fill, "fill")
    move(h, b, "review")
    assert state(h, b) == "review"


def test_a_package_that_waits_for_work_the_reader_may_not_open_says_there_is_some_and_whom_to_ask(yard, monkeypatch):
    """The refusal of the move and the reason it is not offered are the same words: neither a title, the work, its run nor how many."""
    h = yard
    una, finn = M(h, "una"), M(h, "finn")
    b = binder(h)
    h.assign(una, ref(b), finn["id"])
    fills = {t: start(h, "leaf-fill", leaf(h, b, t)) for t in ("Cost volume", "Hull plan")}
    hidden = [r["record"] for r in fills.values()]
    rec, key = h.records.read("Binder", b["id"]), h.key_of(ref(b)) or "Annual file"

    def said(who: str = "una") -> str:
        with pytest.raises(Denied) as no:
            move(h, b, "review", who)
        rt = h.record_type("Binder")
        why = h.move_refusal(M(h, who), rt, ref(b), rec, rt.transition("drafting", "review"))   # what its page says of a move it does not offer
        assert why and why in str(no.value)
        return why
    assert "Cost volume is still in the work" in said() and "Hull plan is still in the work" in said()
    closed_to(h, monkeypatch, ("una",), hidden[0])
    half = said()
    asks = f"something in it that may not be open to you has work open (ask {finn['name']}, who has {key})"
    assert half.startswith(f"{key} waits: Hull plan is still in the work “Fill a leaf”") and half.endswith("; " + asks) and "Cost volume" not in half
    closed_to(h, monkeypatch, ("una",), *hidden)
    assert said() == f"{key} waits: {asks}"
    nobody = h.package_move_refusal(h.engine.automation_actor(fills["Hull plan"]), h.record_type("Binder"), ref(b), rec, "review")
    assert nobody == f"{key} waits: {asks}"
    closed_to(h, monkeypatch, ("una", "finn"), *hidden)
    assert said() == f"{key} waits: something in it that may not be open to you has work open"


def test_work_open_below_is_no_wait_while_the_package_stays_editable(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    start(h, "leaf-fill", a)
    edit(h, a, {"title": "Still being filled"})   # an editable package waits for no one
    assert state(h, b) == "drafting"


# ------------------------------------------------------------------------------------------------ let go and revision
def test_letting_go_starts_each_record_s_own_workflow_where_it_stands(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    inner = leaf(h, sec, "Wooden hulls")
    assert not runs_of(h, a) and not runs_of(h, inner)
    release(h, b)
    assert state(h, b) == "released"
    for r in (a, inner):
        got = runs_of(h, r)
        assert len(got) == 1 and got[0]["workflow_id"] == "leaf-flow"
        assert item_for(h, got[0], "write")   # the work it was waiting on is open again
    edit(h, a, {"title": "Free again"})   # no longer governed: the usual grants
    assert h.package_of(h.records.read("Leaf", a["id"])).hold == "let_go"


def test_a_released_package_goes_back_to_editable_and_holds_apply_again(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b, "Template")
    release(h, b)
    assert len(runs_of(h, a)) == 1
    move(h, b, "drafting")   # Revise
    assert state(h, b) == "drafting"
    assert runs_of(h, a) == [] and len(runs_of(h, a, "cancelled")) == 1   # the work on it is suspended again
    edit(h, a, {"title": "Template, revised"})
    assert not runs_of(h, a)
    late = leaf(h, b, "Added in revision")
    assert not runs_of(h, late)
    move(h, b, "review")
    with pytest.raises(Invalid, match="its leaves are not changed while it is"):
        edit(h, a, {"title": "Locked again"})
    move(h, b, "drafting")
    with pytest.raises(Denied, match="must be signed 'approved' again before it is released: Signed version"):
        move(h, b, "released")   # what was signed is not what it holds now
    release_again = sign(h, b)
    assert release_again["version"]
    move(h, b, "released")
    assert len(runs_of(h, a)) == 1 and len(runs_of(h, late)) == 1


# ------------------------------------------------------------------------------------------------ the signature
def test_a_package_settles_only_with_a_current_signature_over_everything_below_it(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b, "Cost volume")
    with pytest.raises(Denied, match=r"must be signed 'approved' before it is released: no one has signed it yet"):
        move(h, b, "released")
    sign(h, b)
    edit(h, a, {"title": "Cost volume, changed"})   # after signing
    with pytest.raises(Denied) as e:
        move(h, b, "released")
    assert "must be signed 'approved' again before it is released: Signed version" in str(e.value)
    assert "before Cost volume, changed changed" in str(e.value)
    assert state(h, b) == "drafting"
    sign(h, b)   # again: it covers what is there now
    move(h, b, "released")
    assert state(h, b) == "released"


def test_the_manifest_pins_each_record_s_version_and_hash_and_says_in_words_what_changed(yard):
    h = yard
    una = M(h, "una")
    b = binder(h)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    a = leaf(h, sec, "Cost volume")
    gone = leaf(h, b, "Old plan")
    s = sign(h, b)
    sig = h.signatures(una, ref(b))[0]
    assert sig["current"] and h.signed_covers(una, ref(b), sig) == "This version"
    manifest = sig["manifest"]
    assert set(manifest) == {ref(sec), ref(a), ref(gone)}
    assert manifest[ref(a)] == {"version": h.record_version(ref(a)), "digest": h._own_digest(h.records.read("Leaf", a["id"]))}
    event = h.db.events.find_one({"_id": s["event"]})
    assert event["data"]["signed"]["manifest"] == manifest   # on the signed event: what was signed cannot be changed after

    edit(h, a, {"title": "Cost volume, rev B"})
    added = leaf(h, b, "Budget")
    edit(h, gone, under(shelf_of(h, b)))
    sig = h.signatures(una, ref(b))[0]
    assert not sig["current"]
    words = h.signed_covers(una, ref(b), sig)
    assert words == (f"Signed version {sig['version']}, before Cost volume, rev B changed, Budget was added "
                     f"and Old plan was removed")
    # the contents exactly as signed, read back while they are revised again
    then = h.package_as_signed(una, ref(b), sig)
    assert then[ref(a)]["title"] == "Cost volume" and ref(added) not in then and then[ref(gone)]["title"] == "Old plan"
    edit(h, a, {"title": "Cost volume, rev C"})
    assert h.package_as_signed(una, ref(b), sig)[ref(a)]["title"] == "Cost volume"   # the pinned version, not the latest


def test_a_change_of_where_a_record_is_in_its_lifecycle_does_not_change_what_was_signed(yard):
    h = yard
    una = M(h, "una")
    b = binder(h)
    a = leaf(h, b)
    mine = start(h, "binder-flow", b)
    sign(h, b)
    edit(h, a, {"status": "withdrawn"}, run_id=mine["id"])   # its state is not what a signature covers
    assert h.signatures(una, ref(b))[0]["current"]


def test_a_signed_decision_s_own_run_carrying_it_out_below_keeps_the_signature_current(yard):
    h = yard
    una = M(h, "una")
    b = binder(h)
    a = leaf(h, b, "Cost volume")
    mine = start(h, "binder-flow", b)
    other = start(h, "leaf-fill", leaf(h, make(h, "Shelf", {"name": "Else"}), "Elsewhere"))
    s = sign(h, b)
    signed = h.db.events.find_one({"_id": s["event"]})["data"]["signed"]
    manifest = signed["manifest"]
    edit(h, a, {"title": "Dated by the release"}, run_id=mine["id"])   # the decision's own run carries it out below
    rec = h.records.read("Binder", b["id"])
    assert h._manifest_diff(ref(b), manifest, mine["id"]) == ([], [], [])   # what that run wrote is the decision's
    assert h._manifest_diff(ref(b), manifest, other["id"])[0] == [ref(a)]   # what another run wrote is not
    assert h._manifest_diff(ref(b), manifest, None)[0] == [ref(a)]
    assert h._covered_since(rec, signed["version"], mine["id"], signed["record_sha256"], manifest)   # a gate's signature stays current
    assert not h._covered_since(rec, signed["version"], other["id"], signed["record_sha256"], manifest)
    assert not h.signatures(una, ref(b))[0]["current"]   # a plain signature covers what it saw, no run carried it out


def test_a_package_move_that_is_itself_signed_with_the_meaning_needs_no_signature_first(yard):
    h = yard
    b = binder(h)
    # review is the state a person's signed move reaches in a type that signs it: here the move to released is the sign
    t = h.record_type("Binder")
    assert t.package["sign_before"] == ["released", "closed"]
    why = h.package_refusal(M(h, "una"), ref(b), h.records.read("Binder", b["id"]), "released", signs="approved")
    assert why is None
    assert "no one has signed it yet" in h.package_refusal(M(h, "una"), ref(b), h.records.read("Binder", b["id"]), "released")
    assert h.package_refusal(M(h, "una"), ref(b), h.records.read("Binder", b["id"]), "review") is None   # not a state that needs it


# ------------------------------------------------------------------------------------------------ who wrote it
def test_the_two_person_rule_covers_whatever_was_written_below_since_the_last_signature(yard):
    h = yard
    una, finn, bo = M(h, "una"), M(h, "finn"), M(h, "bo")
    b = binder(h)
    leaf(h, b, "Written by Finn", who="finn")
    assert h.package_writers(ref(b)) == [finn["id"]]
    why = h.not_by_refusal(["record.editors"], finn, ref(b))
    assert why and "whoever wrote or changed what this package holds does not also approve it" in why
    assert h.not_by_refusal(["record.editors"], bo, ref(b)) is None
    sign(h, b)
    assert h.package_writers(ref(b), since_at=h._signed_at(ref(b), "approved")) == []   # none since it was signed
    assert h.not_by_refusal(["record.editors"], finn, ref(b)) is None
    leaf(h, b, "Written by Una")
    assert h.not_by_refusal(["record.editors"], una, ref(b)) is not None


# ------------------------------------------------------------------------------------------------ office, page, tree
def test_the_office_opens_what_a_package_holds_locked_or_frozen_read_only(yard):
    from dmslib import wopi
    h = yard
    b = binder(h)
    a = leaf(h, b)
    office = wopi.Wopi.__new__(wopi.Wopi)
    office.hub = h
    rec = h.records.read("Leaf", a["id"])
    assert not office.locked(rec)
    move(h, b, "review")
    assert office.locked(rec)
    move(h, b, "drafting")
    assert not office.locked(rec)
    sign(h, b)
    move(h, b, "closed")
    assert office.locked(rec)
    outside = h.records.read("Leaf", leaf(h, make(h, "Shelf", {"name": "Other"}))["id"])
    assert not office.locked(outside)


def test_a_record_page_says_where_its_package_stands_and_a_package_only_what_its_signature_no_longer_covers(yard):
    h = yard
    una = M(h, "una")
    b = binder(h, keeper=M(h, "finn")["id"])
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    a = leaf(h, sec)
    leaf(h, b, "Second")
    key = h.key_of(ref(b))
    assert h.package_words(una, ref(a), h.records.read("Leaf", a["id"]), h.record_type("Leaf")) == \
        f"Part of {key}, drafting (editable), held by {M(h, 'finn')['name']}"
    rb = h.records.read("Binder", b["id"])
    assert h.package_words(una, ref(b), rb, h.record_type("Binder")) is None   # what it holds is listed on its page, a signature it waits for in its strip
    sign(h, b)
    assert h.package_words(una, ref(b), rb, h.record_type("Binder")) is None
    edit(h, a, {"title": "Hull plan B"})
    assert "before Hull plan B changed" in h.package_words(una, ref(b), rb, h.record_type("Binder"))
    move(h, b, "review")
    assert h.package_words(una, ref(a), h.records.read("Leaf", a["id"]), h.record_type("Leaf")).startswith(
        f"Part of {key}, review (locked)")
    shelf = make(h, "Shelf", {"name": "Plain"})
    assert h.package_words(una, ref(shelf), h.records.read("Shelf", shelf["id"]), h.record_type("Shelf")) is None


def test_a_state_labelled_with_an_acronym_keeps_it_in_the_words_a_refusal_and_a_page_say(yard, monkeypatch):
    """A state's label is lower-cased for the middle of a sentence without losing its acronym: "With the QA team" reads
    "with the QA team", never "with the qa team" (schema.mid_sentence), in a refusal and in the page's package words."""
    h = yard
    b = binder(h, keeper=M(h, "finn")["id"])
    a = leaf(h, b)
    rt = h.record_type("Binder")
    monkeypatch.setitem(rt.lifecycle, "labels", {**(rt.lifecycle.get("labels") or {}), "review": "With the QA team"})
    move(h, b, "review")
    said = h.package_words(M(h, "una"), ref(a), h.records.read("Leaf", a["id"]), h.record_type("Leaf"))
    assert said and "with the QA team (locked)" in said and "qa team" not in said
    with pytest.raises(Invalid) as e:
        leaf(h, b, "Late addition")
    assert "is with the QA team (locked)" in str(e.value) and "qa team" not in str(e.value)


def test_the_record_page_shows_the_package_words(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    move(h, b, "review")
    from nova.web.records_pages import RecordPages  # noqa: F401 - the page that says it
    una = M(h, "una")
    said = h.package_words(una, ref(a), h.records.read("Leaf", a["id"]), h.record_type("Leaf"))
    assert said and "review (locked)" in said


def test_the_space_tree_marks_a_locked_package_and_what_it_governs(yard):
    from nova.web import outline
    h = yard
    una = M(h, "una")
    b = binder(h, "Annual file")
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    a = leaf(h, sec, "Hull plan")
    shelf = h.records.read(*h.direct_owner(h.records.read("Binder", b["id"])).split("/", 1))

    class Pages:   # what the tree draws through, with the page's own words left plain
        hub = h

        @staticmethod
        def record_href(r): return f"/records/{r}"
        @staticmethod
        def key_tag_of(rec, title): return ""
        @staticmethod
        def _tree_tip(rec, **_): return ""
        @staticmethod
        def _state_tone(st, rt): return "success"
        @staticmethod
        def _state_loz(st, rt): return ""
        @staticmethod
        def _lower(s): return s.lower()
        @staticmethod
        def limits_on(me, refs): return {}
        @staticmethod
        def lock_beside(*_, **__): return ""
        @staticmethod
        def _owned_in(rt, rec): return False
        @staticmethod
        def _may_create(me, t): return False
        @staticmethod
        def open_to_add(rt, rec, **kw): return True
        @staticmethod
        def stop_lozenges(me, recs): return {}
        @staticmethod
        def reach_of(me): return h.reach(me)

    def drawn():
        return outline.outline_html(Pages, una, h.outline(una, "Shelf"), "Shelf")
    assert shelf and "locked" not in drawn() and "frozen" not in drawn()
    move(h, b, "review")
    html = drawn()
    assert html.count('class="loz moved ot-lock"') == 1   # said once, on the binder: the section and the leaf under it say nothing
    assert 'title="Annual file is locked for now: it is changed again once it is moved on or back">Locked</span>' in html
    assert "Part of Annual file" not in html
    move(h, b, "drafting")
    sign(h, b)
    move(h, b, "released")
    assert "locked" not in drawn() and "frozen" not in drawn()   # let go: as any other
    assert a


# ------------------------------------------------------------------------------------------------ reach: a scoped shelf
SCOPED_SHELF = SHELF + """[[field]]
name = "crew"
type = "member"
list = true
[[field]]
name = "private"
type = "boolean"
[members]
field = "crew"
restricted = "private"
"""


def _build_scoped(h):
    h.install(NEUTRAL)
    una, finn = h.member("una"), h.member("finn")
    for src in (SCOPED_SHELF, BINDER, SECTION, CRATE, LEAF):
        h.approve(finn, "type", tomllib.loads(src)["id"], h.propose("type", una, src, "binders")["version"])


def test_a_folder_that_moves_to_another_shelf_takes_what_is_below_it_into_that_shelf_s_reach(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    h = snapshot_hub("package-folder-scoped", NEUTRAL, _build_scoped)
    una = M(h, "una")
    a = make(h, "Shelf", {"name": "A", "crew": [una["id"]], "private": True})
    c = make(h, "Shelf", {"name": "C", "crew": [una["id"]], "private": True})
    b = make(h, "Binder", {"title": "File", **under(a)})
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    inner = leaf(h, sec, "Hull plan")
    scope = lambda r: h.db.records.get(ref(r)).get("scope")  # noqa: E731
    assert [scope(x) for x in (b, sec, inner)] == [ref(a)] * 3
    edit(h, b, under(c), agreed=True)   # the whole folder to another shelf, in one write (what it asks first: tests/test_move_space.py)
    assert [scope(x) for x in (b, sec, inner)] == [ref(c)] * 3
