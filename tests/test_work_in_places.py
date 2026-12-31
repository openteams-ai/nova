"""What the core gives a type whose records are the work kept in places, to any depth (#510, phase 9): a place's code made from its
name (``nova/codes.py``), a record kept too deep refused in words, a section left behind when what was in it goes elsewhere, and a
workflow that gives a record back to whoever did the work (``record.assign``)."""
import json
import re

import pytest

from conftest import M
from gates_yard import a_yard, write
from nova import codes, schema
from nova.hub import Invalid
from nova.owners import MAX_OWNER_DEPTH
from nova.schema import DefinitionError
from test_module_added_pages import _get

CODE = {"name": "code", "label": "Code", "key_code": True, "made_from": "name", "max_length": 8}
DOCK = {"id": "Dock", "key": "DOCK", "label": "Dock", "scheme": "yardwork", "title": "{name}",
        "field": [{"name": "name", "required": True}, CODE]}
RACK = {"id": "Rack", "key": "RACK", "label": "Rack", "scheme": "yardwork", "title": "{name}", "owner": ["Dock"],
        "field": [{"name": "name", "required": True}]}
CHORE = {"id": "Chore", "label": "Chore", "scheme": "yardwork", "title": "{what}", "owner": ["Dock", "Chore"], "parent": "owned_by",
         "key": {"from": "owner"}, "workflow": {"id": "yard-chore"},
         "field": [{"name": "what", "required": True},
                   {"name": "rack", "label": "Rack", "type": "reference", "target": ["Rack"], "rel": "rack", "section": True, "same": "owned_by"},
                   {"name": "looked_at_by", "type": "member"},
                   {"name": "stage", "type": "choice", "choices": ["todo", "looking", "done"]}],
         "lifecycle": {"field": "stage", "initial": "todo", "terminal": ["done"], "abandoned": {"todo": "todo", "looking": "looking"}, "transition": [
             {"from": ["looking"], "to": "done", "by": "workflow", "label": "Good", "stamp": ["looked_at_by"]},
             {"from": ["done"], "to": "looking", "label": "Look again"},
             {"from": ["done"], "to": "todo", "label": "Reopen"}]}}
FLOW = {"id": "yard-chore", "title": "A chore", "record": "Chore", "start": {"to": "todo"},
        "state": [{"id": "todo", "label": "To do", "work": [
                      {"id": "do", "title": "Do it", "kind": "task", "assign_to": "{{record.meta.assignee}}",
                       "fields": [{"name": "who", "type": "member", "agents": True}]}]},
                  {"id": "looking", "label": "Looking", "work": [
                      {"id": "look", "title": "Look at it", "kind": "task", "assign_to": "finn", "fields": [{"name": "note", "type": "text"}]}]},
                  {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "look-at", "label": "Ask for a look", "from": "todo", "to": "looking"},
                 {"id": "as-is", "label": "As it is", "from": "todo", "to": "done"},
                 {"id": "good", "label": "Good", "from": "looking", "to": "done",
                  "do": [{"id": "back-to", "action": "record.assign", "params": {"to": "{{do.who}}", "or_stay": True}}]},
                 {"id": "again", "label": "Again", "from": "looking", "to": "todo",
                  "do": [{"id": "again-to", "action": "record.assign", "params": {"to": "{{do.by}}", "or_stay": True}}]}]}


def built(tmp_path_factory, monkeypatch, key="work-in-places", dock=DOCK, exits=None):
    def edit(doc):
        doc["access"]["workflows"]["yard-chore"] = {"start": ["shipwright", "yard-lead"], **({"exits": exits} if exits else {})}
    return a_yard(tmp_path_factory.getbasetemp() / key, monkeypatch, key=key, edit=edit,
                  files={"types/Dock.json": dock, "types/Rack.json": RACK, "types/Chore.json": CHORE, "workflows/yard-chore.json": FLOW})


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return built(tmp_path_factory, monkeypatch)


def make(hub, rtype, who="bo", **data) -> str:
    return f"{rtype}/{hub.create_record(M(hub, who), rtype, data)['id']}"


def chore(hub, place, what="Sweep", **more) -> str:
    return make(hub, "Chore", what=what, owned_by={"reference": place}, **more)


def stored(hub, ref) -> dict:
    return hub.records.read(*ref.split("/", 1))


# ------------------------------------------------------------------------------------------ a code made from a name
@pytest.mark.parametrize("name, code", [
    ("Website", "WEB"), ("Customer portal", "CP"), ("The 2026 plan of the north yard", "TPOT"), ("Café Élan", "CE"), ("Q", "Q"),
    ("O'Brien", "OBR"), ("2026", "DOC"), ("日本", "DOC"), ("", "DOC")])
def test_a_code_reads_as_the_name_does(name, code):
    assert codes.made_from(name, "Dock", lambda c: False) == code and schema.TYPE_KEY.fullmatch(code)


def test_a_code_that_is_taken_gets_a_number_and_stays_short_enough():
    held = {"WEB", *(f"WEB{n}" for n in range(2, 12))}
    assert codes.made_from("Website", "Dock", held.__contains__) == "WEB12"
    assert schema.TYPE_KEY.fullmatch(codes.made_from("Website", "Dock", lambda c: not c.endswith("1000")))


def test_a_place_nobody_gave_a_code_has_one_that_is_nobody_elses(hub):
    ours = hub.organization_code()
    names = ["North slip", "Nets", "Navigation school", "Dockside", "Dock", ours.title(), "North shed"]
    got = [stored(hub, make(hub, "Dock", name=n))["code"] for n in names]
    assert got[:4] == ["NS", "NET", "NS2", "DOC"] and len(set(got)) == len(got)
    assert not set(got) & {rt.key for rt in hub.record_types().values()} and ours not in got
    assert stored(hub, make(hub, "Dock", name="South", code="S9"))["code"] == "S9"          # one that is given is kept
    with pytest.raises(Invalid):
        make(hub, "Dock", name="South again", code="S9")


def test_it_is_a_code_like_any_other_until_something_is_keyed_by_it(hub):
    dock = make(hub, "Dock", name="Website")
    hub.update_record(M(hub, "bo"), dock, {"code": "SITE"})
    assert stored(hub, dock)["code"] == "SITE"
    hub.update_record(M(hub, "bo"), dock, {"code": ""})                                      # cleared: it keeps the one it has
    assert stored(hub, dock)["code"] == "SITE"
    hub.update_record(M(hub, "bo"), dock, {"name": "Another name"})
    assert stored(hub, dock)["code"] == "SITE"
    assert hub.key_of(chore(hub, dock)) == "SITE-1"
    with pytest.raises(Invalid, match="cannot have that code"):
        hub.update_record(M(hub, "bo"), dock, {"code": "WEB"})


def test_a_place_from_before_it_had_a_code_is_given_one_when_work_is_first_added(hub):
    dock = make(hub, "Dock", name="Old shed")
    hub.db.records.update({"_id": dock}, {"$unset": {"data.code": ""}})                      # as it was before the field was there
    hub.db.counters.delete({"_id": "key:OS"})
    before = stored(hub, dock)
    assert not before.get("code")
    top = chore(hub, dock)
    assert hub.key_of(top) == "OS-1" and hub.key_of(chore(hub, top)) == "OS-2"
    after = stored(hub, dock)
    assert after["code"] == "OS" and int(after["meta"]["versionId"]) == int(before["meta"]["versionId"]) + 1
    (ev,) = hub.db.events.find({"subject": dock, "action": "record.updated"})
    assert ev["actor"] == "hub" and ev["data"]["changed"] == ["code"]


@pytest.mark.parametrize("field, words", [
    ({"key_code": True, "made_from": "nothing"}, "'nothing' is not a field of one line of text"),
    ({"made_from": "name"}, "made_from is for a key_code field"),
    ({"key_code": True}, "key_code is for a required string field")])
def test_a_type_that_says_it_wrongly_is_refused(field, words):
    with pytest.raises(DefinitionError) as e:
        schema.parse(json.dumps({**DOCK, "field": [DOCK["field"][0], {"name": "code", **field}]}))
    assert words in " ".join(e.value.problems)


@pytest.mark.parametrize("alone", [False, True])
@pytest.mark.parametrize("coded", [True, False])
def test_the_code_may_be_a_field_that_a_module_adds_to_anothers_type(tmp_path, monkeypatch, coded, alone):
    """The module of the work adds the code to the module of the places; both go in at once, or the second on its own later."""
    mods, every = tmp_path / "no-modules", {a: ["everyone"] for a in ("view", "create", "edit", "delete", "move")}
    for mid, types, requires in (("docks", {"Dock": {**DOCK, "field": DOCK["field"][:1]}}, []), ("errands", {"Errand": {
            "id": "Errand", "label": "Errand", "title": "{what}", "owner": ["Dock", "Errand"], "parent": "owned_by", "key": {"from": "owner"},
            "field": [{"name": "what", "required": True}]}}, ["docks"])):
        write(mods / mid / "module.json", {"module": {"id": mid, "name": mid.title(), "version": "1", "requires": requires},
                                           "schemes": [{"id": mid, "name": mid.title()}]})
        for tid, doc in types.items():
            write(mods / mid / "types" / f"{tid}.json", {**doc, "scheme": mid})
    if coded:
        write(mods / "errands" / "extends" / "types" / "Dock.json", {"field": [CODE]})

    def edit(doc):
        doc["requires"] = ["docks"] if alone else ["docks", "errands"]
        doc["access"]["schemes"].update(docks=every, **({} if alone else {"errands": every}))

    def made():
        hub = a_yard(tmp_path, monkeypatch, edit=edit)
        if alone:
            hub.approve_module_code(M(hub, "finn"), "errands")
            hub.install_module(M(hub, "una"), "errands")
        return hub
    if not coded:
        with pytest.raises(Invalid) as why:
            made()
        assert "no owner of Dock up its chain has a field marked \"key_code\": true" in " ".join(why.value.problems)
        return
    hub = made()
    dock = make(hub, "Dock", name="Website")
    assert stored(hub, dock)["code"] == "WEB"
    if not alone:
        assert hub.key_of(make(hub, "Errand", what="Buy rope", owned_by={"reference": dock})) == "WEB-1"


# ------------------------------------------------------------------------------------------ how deep
def chain(hub, dock, n) -> list[str]:
    out = [dock]
    for i in range(n):
        out.append(chore(hub, out[-1], f"Level {i + 1}"))
    return out[1:]


def test_work_is_keyed_by_its_place_to_the_last_level_and_refused_past_it(hub):
    dock = make(hub, "Dock", name="Website")
    levels = chain(hub, dock, MAX_OWNER_DEPTH)
    assert [hub.key_of(r) for r in levels] == [f"WEB-{n}" for n in range(1, MAX_OWNER_DEPTH + 1)]
    n = hub.records.count("Chore")
    for who in (M(hub, "bo"), hub.engine.automation_actor({"id": "r1", "workflow_id": "yard-chore", "version": 1, "title": "A chore"})):
        with pytest.raises(Invalid, match=f"kept at most {MAX_OWNER_DEPTH} levels deep: keep it higher up"):
            hub.create_record(who, "Chore", {"what": "One more", "owned_by": {"reference": levels[-1]}})
    assert hub.records.count("Chore") == n


def test_a_move_counts_what_is_under_the_record(hub):
    dock = make(hub, "Dock", name="Website")
    levels = chain(hub, dock, MAX_OWNER_DEPTH - 2)
    lone, tall = chore(hub, dock, "Lone"), chore(hub, dock, "Tall")
    chore(hub, chore(hub, tall, "Under it"), "Under that")
    places = hub.places()
    assert places.problem(hub.record_type("Chore"), levels[-1], rec=stored(hub, lone)) == ""
    assert "kept at most" in places.problem(hub.record_type("Chore"), levels[-1], rec=stored(hub, tall))
    before = stored(hub, tall)
    with pytest.raises(Invalid, match="kept at most"):
        hub.place(M(hub, "bo"), tall, levels[-1])
    with pytest.raises(Invalid, match="kept at most"):
        hub.update_record(M(hub, "bo"), tall, {"owned_by": {"reference": levels[-1]}})
    assert stored(hub, tall) == before
    hub.place(M(hub, "bo"), tall, levels[-2])
    hub.place(M(hub, "bo"), lone, levels[-1])
    assert kept_in(hub, lone) == levels[-1]


# ------------------------------------------------------------------------------------------ a section left behind
def test_what_goes_under_other_work_leaves_the_section_of_its_place(hub):
    dock = make(hub, "Dock", name="Website")
    rack = make(hub, "Rack", name="Paint", owned_by={"reference": dock})
    top, one, two = (chore(hub, dock, w, rack={"reference": rack}) for w in ("Top", "One", "Two"))
    hub.place(M(hub, "bo"), one, top)
    hub.update_record(M(hub, "bo"), two, {"owned_by": {"reference": top}})
    for r in (one, two):
        assert "rack" not in stored(hub, r) and kept_in(hub, r) == top
    assert stored(hub, one)["meta"]["versionId"] == "1"
    with pytest.raises(Invalid):                                                             # one named in the same write is checked
        hub.update_record(M(hub, "bo"), one, {"owned_by": {"reference": dock}, "rack": {"reference": make(
            hub, "Rack", name="Elsewhere", owned_by={"reference": make(hub, "Dock", name="Other")})}})
    hub.update_record(M(hub, "bo"), one, {"owned_by": {"reference": dock}, "rack": {"reference": rack}})
    hub.update_record(M(hub, "bo"), one, {"what": "One, better"})                             # where it is did not change: it stays
    assert schema.ref_of(stored(hub, one)["rack"]) == rack


# ------------------------------------------------------------------------------------------ given back
def work(hub, ref) -> dict:
    (run,) = hub.db.runs.find({"record": ref, "status": "running"})
    (item,) = hub.db.items.find({"run_id": run["id"], "status": {"$in": ["open", "claimed"]}, "kind": "task"})
    return item


def step(hub, by, ref, edge, **answer):
    hub.engine.complete(M(hub, by), work(hub, ref)["id"], {**answer, "outcome": edge})


def kept_in(hub, ref) -> str:
    return schema.ref_of(stored(hub, ref)["owned_by"])


def told(hub, ref, action) -> list[dict]:
    return hub.db.events.find({"subject": ref, "action": action}, sort="seq")


def has(hub, ref) -> str:
    return stored(hub, ref)["meta"]["assignee"]


def test_a_workflow_gives_the_record_back_to_whoever_did_the_work(hub):
    ref = chore(hub, make(hub, "Dock", name="Website"))
    step(hub, "bo", ref, "look-at", who="bo")
    assert has(hub, ref) == "finn"
    step(hub, "finn", ref, "again", note="Sweep the corners")
    assert has(hub, ref) == "bo" and work(hub, ref)["assignee"] == "bo"           # and so is the work, by the record
    step(hub, "bo", ref, "look-at", who="bo")
    v = stored(hub, ref)["meta"]["versionId"]
    step(hub, "finn", ref, "good", note="")
    assert has(hub, ref) == "bo" and stored(hub, ref)["stage"] == "done"
    assert int(stored(hub, ref)["meta"]["versionId"]) == int(v) + 1                          # its state's, not who has it
    last = told(hub, ref, "record.assigned")[-1]
    assert last["data"] == {"from": "finn", "to": "bo"} and last["actor"] != "finn"


def test_the_work_goes_with_the_record_by_whoever_may_give_that(hub):
    ref = chore(hub, make(hub, "Dock", name="Website"))
    assert (has(hub, ref), work(hub, ref)["assignee"]) == ("bo", "bo")
    hub.assign(M(hub, "mel"), ref, "una")                                                    # neither bo nor whoever answers for late work
    assert (has(hub, ref), work(hub, ref)["assignee"]) == ("una", "una")
    step(hub, "una", ref, "look-at", who="una")
    with pytest.raises(Invalid, match="has the work on it now"):                             # a look is finn's: it does not go with the record
        hub.assign(M(hub, "mel"), ref, "bo")
    assert (has(hub, ref), work(hub, ref)["assignee"]) == ("finn", "finn")


def test_whoever_cannot_have_it_any_more_does_not_stop_the_workflow(hub):
    ref = chore(hub, make(hub, "Dock", name="Website"))
    step(hub, "bo", ref, "look-at", who="yard-agent")
    step(hub, "finn", ref, "good", note="")
    assert has(hub, ref) == "finn" and stored(hub, ref)["stage"] == "done"
    finn, agent = M(hub, "finn")["name"], hub.member("yard-agent")["name"]
    said = f"Stayed with {finn}", f"{agent} is not a person: a record is with a person"
    (ev,) = told(hub, ref, "record.stayed")                                                  # on the track, and in words wherever its history is read
    assert ev["data"] == {"with": "finn", "why": said[1]} and ev["actor"].startswith("workflow:")
    assert [(r["change"], r["note"]) for r in hub.history_rows(M(hub, "una"), ref) if r["change"].startswith("Stayed")] == [said]
    assert ": ".join(said) in [r["text"] for r in hub.record_timeline(M(hub, "una"), ref)]
    assert ": ".join(said) in re.sub(r"<[^>]+>", "", _get(hub, "una", f"/records/{ref}?tab=history&hv=stages")).replace("&#x27;", "'")
