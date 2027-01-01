"""Reaching a person's fields from a record that names them (#627, phase 4): ``reporter.manager``, ``assignee.location``, in a
workflow's conditions and placeholders, in a gate, and in the automation that gives a record to someone (``nova/person_paths.py``).
Searches and views are ``test_person_search.py``'s."""
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import M, notices_told, scheme_delete
from gates_yard import FIELDS, a_task, a_yard, job_flow, job_type
from test_gates_asked import do, facts, stored, to_checking, use

from nova import expr, gates, kinds, person_paths, schema, visibility
from nova.hub import Denied, Hub, HubError, Invalid
from nova.people import member_type_source
from nova.person_paths import People
from nova.web.server import App, cond_words
from nova.workflows import DefinitionError

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

OWN = [{"name": "location", "label": "Location", "type": "choice", "choices": ["pier", "town"]},
       {"name": "buddies", "label": "Buddies", "type": "member", "list": True},
       {"name": "salary", "label": "Salary", "type": "number", "scheme": "books"}]
MEMBER = json.dumps({**json.loads(member_type_source()), "remark": ["The yard's."], "field": OWN})


# ------------------------------------------------------------------------------------------------- the rule, with no database
def someone(mid, manager=None, status="active", **more):
    return {"id": mid, "resourceType": "Member", "name": mid, "kind": "person", "status": status, "manager": manager, **more}


class Desk:
    """Sam's manager is Lee, whose manager Kim was switched off; Ann has none."""
    types = {"Job": schema.parse(json.dumps(job_type())), "Member": schema.parse(MEMBER)}

    def __init__(self):
        folk = [someone("sam", "lee", location="pier", salary=10), someone("lee", "member:kim", location="town"), someone("kim", status="disabled"), someone("ann")]
        self.db = SimpleNamespace(members={m["id"]: m for m in folk})
        self.reads = []
        self.records = SimpleNamespace(read_many=self._read)

    def _read(self, refs):
        self.reads.append(refs)
        return {f"Member/{i}": m for i, m in self.db.members.items() if f"Member/{i}" in refs}

    def _worked_out(self, key, work):
        return {}   # no permission specification says anything of a field here

    def record_type(self, tid):
        return self.types.get(tid)
    record_type_for_reading = record_type

    def may_read(self, member, tid):
        return member["id"] != "bot"

    def redact(self, member, rec):
        return {k: v for k, v in rec.items() if k != "salary" or member["id"] == "lee"}


def job(assignee="ann", reporter="sam", **more):
    return {"resourceType": "Job", "id": "1", "meta": {"assignee": assignee, "reporter": reporter}, **more}


JOB = Desk.types["Job"]


@pytest.mark.parametrize("path, rec, got", [
    ("reporter", job(), "sam"), ("reporter.manager", job(), "lee"), ("reporter.manager.manager", job(), "kim"), ("reporter.location", job(), "pier"),
    ("reporter.manager.location", job(), "town"), ("assignee.manager", job(), None), ("assignee.manager.location", job(), None),
    ("keeper.manager", job(keeper="member:sam"), "lee"), ("keeper.manager", job(), None), ("holder.manager", job(), None), ("helpers.manager", job(helpers=["sam"]), None)])
def test_a_record_reaches_the_people_it_names_and_what_is_known_of_them(path, rec, got):
    assert expr.lookup({"record": People(Desk()).reading(rec)}, f"record.{path}") == got


def test_a_condition_compares_people_reached_either_way():
    holds = lambda src, rec: expr.holds(src, {"record": People(Desk()).reading(rec)})  # noqa: E731
    assert holds("record.assignee == record.reporter.manager", job(assignee="lee")) and not holds("record.assignee == record.reporter.manager", job())
    assert holds("record.reporter.manager in ['lee', 'ann'] and record.reporter.location == 'pier'", job())


def test_a_types_own_field_of_that_name_is_the_one_meant():
    fields = [{"name": "reporter", "type": "string"}, {"name": "assignee", "type": "member"}, *FIELDS]
    rt = schema.parse(json.dumps(job_type(field=fields)))
    said = People(Desk()).reading({**job(assignee="ann"), "assignee": "sam"}, rt)
    assert [expr.lookup({"record": said}, p) for p in ("record.reporter", "record.reporter.manager", "record.assignee.manager")] == [None, None, "lee"]


@pytest.mark.parametrize("path, person, words", [
    ("reporter.manager", True, None), ("reporter.location", False, None), ("keeper", False, None), ("holder.reference", False, None),
    ("reporter.location", True, "the reporter's location is not a person"), ("reporter.maneger", False, "(did you mean \"manager\"?)"),
    ("reporter.name.manager", False, "the reporter's name is not a person"), ("keeper.buddies", False, "may be several values"),
    ("reporter.manager.manager.manager.manager", False, "goes too far"), ("assignee.salary", False, "only some may see the assignee's salary")])
def test_what_is_written_is_checked(path, person, words):
    why = person_paths.problem(Desk(), JOB, path, person=person)
    assert why is None if words is None else words in why


def test_a_field_with_an_access_list_of_its_own_is_never_read_for_everyone_and_by_a_reader_as_they_may():
    """One that got its list after the workflow was written: the workflow stops, in words, and goes on nothing."""
    with pytest.raises(expr.ExprError, match="only some may see the reporter's salary"):
        expr.lookup({"record": People(Desk()).reading(job())}, "record.reporter.salary")
    of = lambda who: expr.lookup({"record": People(Desk(), {"id": who}).reading(job())}, "record.reporter.salary")  # noqa: E731
    assert (of("lee"), of("ann")) == (10, None)
    assert expr.lookup({"record": People(Desk(), {"id": "bot"}).reading(job())}, "record.reporter.manager") is None   # who may see none of them


@pytest.mark.parametrize("path, rec, who, why", [
    ("reporter.manager", job(), "lee", None), ("assignee.manager", job(), None, "the assignee has no manager"),
    ("reporter.manager.manager", job(), "kim", "the reporter's manager's manager is switched off"),
    ("assignee.manager.manager", job(), None, "the assignee has no manager"), ("keeper.manager", job(), None, "it has no keeper")])
def test_nobody_is_said_in_words_that_name_no_one(path, rec, who, why):
    assert People(Desk()).who(JOB, rec, path) == (who, why)


def test_each_person_is_read_once_and_many_at_once():
    desk = Desk()
    people = People(desk)
    people.load(["sam", "ann", None, "nobody"])
    for rec in (job(), job(assignee="sam"), job(reporter="ann")):
        expr.holds("record.assignee.location == 'pier' or record.reporter.location == 'pier'", {"record": people.reading(rec)})
    assert desk.reads == [["Member/ann", "Member/nobody", "Member/sam"]]


def test_a_record_read_whole_is_the_record_as_it_is_kept():
    got = expr.lookup({"record": People(Desk()).reading(job())}, "record")
    assert type(got) is dict and got == job()


def test_words_say_whom_a_condition_reads():
    wf = SimpleNamespace(record="Job", inputs=[], steps=[])
    assert cond_words(wf, "record.assignee == record.reporter.manager", Desk.types.get) == "when the assignee is the reporter's manager"


def test_what_a_placeholder_gives_and_who_may_see_it_are_known():
    """Whom a record names is a person to whatever asks for one; a field of theirs is guarded by the members' records' own access."""
    of = lambda path, rt=JOB: kinds.read(path, inputs=[], rt=rt)  # noqa: E731
    own = schema.parse(json.dumps(job_type(field=[{"name": "reporter", "type": "string"}, *FIELDS])))
    assert of("record.reporter")["type"] == "member" and of("record.reporter", own)["type"] == "string"
    wf = SimpleNamespace(record="Job", inputs=[], steps=[])
    act = SimpleNamespace(params={"who": "{{record.reporter}}", "to": "{{record.reporter.manager}}"})
    assert visibility.param_reads(wf, act, JOB) == ([("who", "record.reporter", {"yardwork"}), ("to", "record.reporter.manager", {"yardwork", "access-members"})], [])


# ------------------------------------------------------------------------------------------------- in an organization
WATCH = {"id": "yard-watch", "title": "Hand it up", "record": "Job", "trigger": {"event": "record.created:Job", "where": "record.reporter.location != 'town'"},
         "start": {"label": "Go", "do": [{"id": "hand", "title": "Give it to their manager", "action": "record.assign",
                                          "params": {"to": "{{record.reporter.manager}}"}}]}}


def people_yard(tmp_path_factory, monkeypatch):
    """The yard: Mel, who takes the jobs in, reports to Bo. Its people have a place they work from, and a salary that only the lead sees."""
    def edit(doc):
        doc["schemes"].append({"id": "books", "name": "Books", "record_types": []})
        doc["access"]["schemes"]["books"] = {k: ["yard-lead"] for k in ("view", "create", "edit", "delete", "move")}
        doc["access"]["workflows"]["yard-watch"] = {"start": ["yard-lead"]}
    h = a_yard(tmp_path_factory.getbasetemp() / "paths", monkeypatch, key="person-paths", edit=edit)
    out = h.propose("type", M(h, "una"), MEMBER, "")
    h.approve(M(h, "finn"), "type", "Member", out["version"])
    reports_to(h, "mel", "bo")
    return h


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return people_yard(tmp_path_factory, monkeypatch)


def reports_to(hub, who, manager):
    hub.update_record(M(hub, "una"), f"Member/{who}", {"manager": manager})


def off(hub, who):
    hub._set_status(M(hub, "una"), hub.member(who), "disabled", "left", {"hand_over": {}, "stop": []}, keep=False)


def own_gate(hub, must, about="person", gid="own"):
    out = hub.propose("gate", M(hub, "una"), json.dumps({"id": gid, "title": gid, "about": about, "types": ["Record"], "must": must, "message": "Ask further up."}))
    hub.approve(M(hub, "finn"), "gate", gid, out["version"])


UP = {"gate": "named-in", "fields": ["reporter.manager"]}


def test_a_gate_lets_only_the_reporters_manager_through(hub):
    use(hub, job_flow([UP]))
    ref = to_checking(hub, keeper="una")
    before = facts(hub, ref)
    for who in ("una", "mel"):   # its keeper, and who asked for it
        with pytest.raises(Denied) as e:
            do(hub, who, ref, "pass")
        assert str(e.value).endswith("may not take 'Pass': only the reporter's manager makes this move")
    assert facts(hub, ref) == before
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


@pytest.mark.parametrize("fields, manager, words", [
    (["reporter.manager"], None, "only the reporter's manager makes this move, and the reporter has no manager"),
    (["reporter.manager"], "bo", "only the reporter's manager makes this move, and the reporter's manager is switched off"),
    (["keeper", "reporter.manager"], None, "only someone named in Keeper or the reporter's manager makes this move")])
def test_a_gate_nobody_can_open_says_why(hub, fields, manager, words):
    use(hub, job_flow([{"gate": "named-in", "fields": fields}]))
    ref = to_checking(hub)
    reports_to(hub, "mel", manager)
    if manager:
        off(hub, manager)
    assert str(pytest.raises(Denied, do, hub, "una", ref, "pass").value).endswith(f"may not take 'Pass': {words}")


@pytest.mark.parametrize("path, kept, let", [("reporter.manager", "bo", "una"), ("assignee", "una", "bo")])
def test_whom_a_record_names_is_kept_back_by_a_gate_of_ones_own_and_not_by_one_that_cannot_find_them(hub, monkeypatch, path, kept, let):
    flow = job_flow([{"gate": "not-earlier", "fields": [path]}])
    with pytest.raises(Invalid) as e:
        use(hub, flow)
    assert e.value.problems == [f"edge pass: gate not-earlier: fields: a Yard job has no field {path!r} of its own, and this gate reads no other: name one that "
                                f"holds a person, or put a gate of your own on the way out, which may say record.{path} == me, or != me"]
    with monkeypatch.context() as was:   # as one approved before that was refused
        was.setattr(gates.GatesMixin, "_setting_problems", lambda *a: [])
        use(hub, flow)
    ref = to_checking(hub)
    hub.records.assign(*ref.split("/"), "una")
    before = facts(hub, ref)
    for who in (kept, let):
        with pytest.raises(HubError) as no:
            do(hub, who, ref, "pass")
        assert f"it keeps someone back by {path!r}, which it cannot read" in str(no.value)
    assert facts(hub, ref) == before
    own_gate(hub, f"record.{path} != me")   # what the refusal says to use instead
    use(hub, job_flow([{"gate": "own"}]))
    ref = to_checking(hub)
    hub.records.assign(*ref.split("/"), "una")
    assert str(pytest.raises(Denied, do, hub, kept, ref, "pass").value).endswith("Ask further up")
    do(hub, let, ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_an_organizations_own_gate_reads_people_and_says_who_is_missing(hub):
    own_gate(hub, "record.reporter.manager == me")
    own_gate(hub, "record.assignee == record.reporter.manager", "record", "with-them")
    use(hub, job_flow([{"gate": "own"}, {"gate": "with-them"}]))
    ref = to_checking(hub)
    held = lambda who: hub.records.assign(*ref.split("/"), who)  # noqa: E731 - who has it, and not the work on it
    held("mel")
    assert str(pytest.raises(Denied, do, hub, "una", ref, "pass").value).endswith("Ask further up")
    assert "Ask further up" in str(pytest.raises(Invalid, do, hub, "bo", ref, "pass").value)   # it is not with Bo yet
    reports_to(hub, "mel", None)
    assert str(pytest.raises(Denied, do, hub, "bo", ref, "pass").value).endswith("Ask further up (the reporter has no manager)")
    reports_to(hub, "mel", "bo")
    held("bo")
    do(hub, "bo", ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


def test_the_move_itself_never_says_whose_the_record_is(hub):
    use(hub, job_flow([UP]))
    ref = to_checking(hub)
    with pytest.raises(HubError):
        hub.update_record(M(hub, "una"), ref, {"stage": "working", "meta": {"reporter": "bo", "assignee": "una"}})
    assert hub.reporter_of(stored(hub, ref)) == "mel" and stored(hub, ref)["stage"] == "checking"


def step(**over):
    flow = job_flow()
    flow["state"][0]["work"][0].update(over)
    return flow


@pytest.mark.parametrize("doc, words", [
    (step(assign_to="{{record.reporter.maneger}}"), "assign_to: record.reporter.maneger: a member has no field 'maneger'"),
    (step(assign_to="{{record.reporter.location}}"), "the reporter's location is not a person"),
    (step(default_to=["{{record.assignee.name}}"]), "default_to: record.assignee.name: the assignee's name is not a person"),
    (step(when="record.reporter.salary > 10"), "only some may see the reporter's salary"),
    (step(when="record.reportr == 'mel'"), "Yard job has no field 'reportr'"),
    ({**WATCH, "trigger": {**WATCH["trigger"], "where": "record.keeper.salary > 10"}}, "trigger.where: record.keeper.salary: only some may see"),
    ({**WATCH, "start": {"do": [{"id": "hand", "title": "Up", "action": "record.assign", "params": {"to": "{{record.reporter.location}}"}}]}}, "is not a person"),
    ({**WATCH, "start": {"do": [{"id": "say", "title": "Say", "action": "record.update", "params": {"set": {"what": "{{record.reporter.salary}}"}}}]}},
     "params: record.reporter.salary: only some may see"),
    (job_flow([{"gate": "named-in", "fields": ["reporter.location"]}]), "gate named-in: fields: the reporter's location is not a person"),
    (job_flow([{"gate": "field-value", "field": "reporter.location", "is": "filled"}]), "a Yard job has no field 'reporter.location'"),
    (step(gates=[{"gate": "not-earlier", "fields": ["reporter.manager"]}]), "gates: not-earlier: fields: the record has no field 'reporter.manager' of its own"),
    (step(gates=[{"gate": "not-earlier", "fields": ["reporter"]}]), "gate not-earlier: fields: a Yard job has no field 'reporter' of its own")])
def test_a_workflow_that_reads_what_is_not_there_or_not_everyones_is_refused(hub, doc, words):
    with pytest.raises(DefinitionError) as e:
        hub.check_workflow(json.dumps(doc))
    assert any(words in p for p in e.value.problems), e.value.problems


@pytest.mark.parametrize("must, words", [
    ("record.reporter.salary == 10", "only some may see the reporter's salary"), ("record.assignee.floor == 1", "a member has no field 'floor'")])
def test_a_gate_that_does_is_refused_too(hub, must, words):
    with pytest.raises(DefinitionError) as e:
        gates.parse(json.dumps({"id": "own", "title": "x", "about": "record", "types": ["Record"], "must": must, "message": "x"}), hub)
    assert any(words in p for p in e.value.problems), e.value.problems


def test_only_novas_own_gates_are_given_a_path():
    class Library(Desk, gates.GatesMixin):
        """The gates, asked of the desk's types."""
    def ask(gate, name):
        return Library()._setting_problems(gate, {"gate": gate.id, "fields": [name]}, None, Desk.types["Job"], {})
    own = gates.stock()["named-in"]
    assert ask(own, "reporter.manager") == [] and "the reporter's location is not a person" in ask(own, "reporter.location")[0]
    assert "has no field 'reporter.manager'" in ask(replace(own, id="yard-named"), "reporter.manager")[0]   # a module's code reads the record's own fields


class Asks(Desk, gates.GatesMixin):
    """The gates, asked of the desk's people about a job that Sam asked for and Ann has."""
    former_checks = lambda self, rt: []   # no types' history here
    not_by_refusal = Hub.not_by_refusal

    def __init__(self):
        super().__init__()
        self.db.runs, self.engine = SimpleNamespace(find=lambda *a, **k: []), SimpleNamespace(_did=lambda *a: False)

    def allowed(self, member, action, what):
        return False

    def named_refs(self, ref, field):
        return []

    def _worked_out(self, key, work):
        return {}   # no permission specification says anything of a field here

    def says(self, x, who, rt=JOB, **data):
        q = gates._Asked(self, someone(who), SimpleNamespace(id="yard-job", steps=[]), "Job/1", rt, job(**data), job(**data), None, frozenset(), People(self))
        return gates._ASKS[gates.stock()[x["gate"]].code](q, x)


@pytest.mark.parametrize("path, who", [("assignee", "ann"), ("reporter", "sam"), ("reporter.manager", "lee")])
@pytest.mark.parametrize("gate, setting", [(g.id, s["name"]) for g in gates.stock().values() for s in g.settings if s["type"] == "field"])
def test_a_stock_gate_is_let_name_a_person_only_where_its_code_finds_them(gate, setting, path, who):
    hub, own = Asks(), gates.stock()[gate]
    x = {"gate": gate, setting: [path] if next(s for s in own.settings if s["name"] == setting).get("many") else path}
    if not any(p.startswith(f"{setting}: ") for p in hub._setting_problems(own, x, None, JOB, {})):   # it may be written, so it is asked
        assert (hub.says(x, who) is True) != (hub.says(x, "kim") is True), "it answers the same whoever that is"


@pytest.mark.parametrize("asks, named", [
    ({"fields": ["reporter.manager"]}, "'reporter.manager'"), ({"fields": ["keeper", "assignee"]}, "'assignee'"), ({"fields": ["due"]}, "'due'"),
    ({"fields": ["payer.manager"]}, "a field of the record"), ({"wrote_in": ["gone", "holder"]}, "'gone'")])
def test_a_gate_that_keeps_back_someone_it_cannot_find_lets_nobody_through(asks, named):
    rt = schema.parse(json.dumps(job_type(field=[*FIELDS, {"name": "payer", "label": "Payer", "type": "member", "scheme": "books"}])))
    for who in ("ann", "sam", "lee", "kim"):
        got = Asks().says({"gate": "not-earlier", **asks}, who, rt)
        assert isinstance(got, gates.Refusal) and not got.never
        assert got.words == f"it keeps someone back by {named}, which it cannot read: nobody takes this way out until its workflow is mended"


@pytest.mark.parametrize("gate, setting, more", [
    ("in-group", "fields", {}), ("field-value", "field", {"is": "filled"}), ("date-compared", "field", {"is": "before"}),
    ("date-compared", "than", {"field": "due", "is": "before"})])
@pytest.mark.parametrize("path", ["reporter.manager", "assignee.location"])
def test_only_a_gate_that_asks_for_a_person_goes_through_one(gate, setting, more, path):
    """The group a field names, a value and a date are read from the record itself: never from what a member may say of themself."""
    class Library(Desk, gates.GatesMixin):
        """The gates, asked of the desk's types."""
    own = gates.stock()[gate]
    many = next(s for s in own.settings if s["name"] == setting).get("many")
    said = Library()._setting_problems(own, {"gate": gate, **more, setting: [path] if many else path}, None, Desk.types["Job"], {})
    assert any(w.startswith(f"{setting}: ") and f"has no field {path!r}" in w for w in said), said


# --------------------------------------------------------------------------------- the automation that gives a record to someone
def made(hub, by="mel", **data):
    """A job no run of its own walks, and what the watch made of it."""
    use(hub, WATCH)
    holder = hub.create_record(M(hub, "mel"), "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    rec = hub.create_record(M(hub, by), "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull", "stage": "asked", **data})
    ref = f"Job/{rec['id']}"
    return ref, hub.db.runs.find_one({"record": ref, "workflow_id": "yard-watch"})


def test_a_record_just_made_is_given_to_the_manager_of_who_asked_for_it(hub):
    ref, run = made(hub)
    now = stored(hub, ref)
    assert (hub.assignee_of(now), hub.reporter_of(now)) == ("bo", "mel") and run["status"] == "completed"
    assert not hub.db.events.find_one({"action": "record.updated", "subject": ref, "run_id": run["_id"]})   # no version of the record
    ev = hub.db.events.find_one({"action": "record.assigned", "subject": ref})
    assert ev["actor_kind"] == "automation" and ev["run_id"] == run["_id"] and ev["data"] == {"from": "mel", "to": "bo"}


@pytest.mark.parametrize("why", ["the reporter has no manager", "is switched off"])
def test_with_no_manager_or_one_who_left_it_stays_where_it_is_and_the_step_says_so(hub, why):
    if "no manager" in why:
        reports_to(hub, "mel", None)
    else:
        off(hub, "bo")
    ref, run = made(hub)
    assert hub.assignee_of(stored(hub, ref)) == "mel" and run["status"] != "completed"   # (only one that says or_stay goes on)
    said = [json.dumps(ev["data"]) for ev in hub.db.events.find({"run_id": run["_id"]})]
    assert any(why in x for x in said), said


def test_a_workflow_starts_only_where_the_reporters_place_says(hub):
    hub.update_record(M(hub, "una"), "Member/mel", {"location": "town"})
    ref, run = made(hub)
    assert run is None and hub.assignee_of(stored(hub, ref)) == "mel"


def test_it_never_takes_a_record_from_someone_who_has_work_on_it_nor_moves_a_members_own(hub):
    ref = to_checking(hub)
    item = next(i for i in hub.db.items.find({"kind": "gate", "status": "open"}))
    hub.engine.claim(M(hub, "una"), item["_id"])
    robot = hub.engine.automation_actor(hub.db.runs.find_one({"record": ref}))
    with pytest.raises(Invalid, match="has the work on it now"):
        hub.assign_by_workflow(robot, ref, "bo")
    with pytest.raises(Invalid, match="a person has their own record"):
        hub.assign_by_workflow(robot, "Member/mel", "bo")
    with pytest.raises(Invalid, match="is not a person"):
        hub.assign_by_workflow(robot, ref, "yard-agent")
    assert hub.assignee_of(stored(hub, ref)) == "una" and hub.assignee_of(stored(hub, "Member/mel")) == "mel"


# ------------------------------------------------------------------------------------------------- who does a step
def alone(**over):
    """Work that no group takes: one person's own, the manager of who asked."""
    flow = job_flow()
    flow["state"][0]["work"] = [a_task("ask-for", assign_to="{{record.reporter.manager}}", **over)]
    return flow


def test_a_step_goes_to_the_reporters_manager(hub):
    use(hub, alone())
    ref = f"Job/{a_yard_job(hub)}"
    item = hub.db.items.find_one({"run_id": hub.db.runs.find_one({"record": ref})["_id"], "kind": "task"})
    assert item["assignee"] == "bo" and hub.assignee_of(stored(hub, ref)) == "bo"


def test_work_for_a_group_is_offered_to_them_first(hub):
    use(hub, step(persons_only=True, default_to=["{{record.assignee.manager}}", "{{record.reporter.manager}}"]))
    ref = f"Job/{a_yard_job(hub)}"
    item = hub.db.items.find_one({"run_id": hub.db.runs.find_one({"record": ref})["_id"], "kind": "task"})
    wf = hub.workflow("yard-job")[0]
    asked = hub.engine.assignable(wf.id, wf.title, next(s for s in wf.steps if s.id == "ask-for"), about=ref)
    assert item["assignee"] == "bo" and asked["default"] == "bo"


def a_yard_job(hub):
    holder = hub.create_record(M(hub, "mel"), "Holder", {"name": "Ida Rafuse", "berth": "C14", "phone": "902 555 0142"})
    return hub.create_record(M(hub, "mel"), "Job", {"holder": {"reference": f"Holder/{holder['id']}"}, "what": "Antifoul the hull", "stage": "asked"})["id"]


@pytest.mark.parametrize("why", ["the reporter has no manager", "the reporter's manager is switched off"])
def test_a_step_for_nobody_is_not_left_waiting_unseen(hub, why):
    for g in ("yard-lead", "shipwright", "dock-office", "online-desk"):   # no group takes the way out: it is one person's own work
        scheme_delete(hub, [("scheme:yardwork", "mover", f"group:{g}#member")])
    use(hub, alone())
    if "no manager" in why:
        reports_to(hub, "mel", None)
    else:
        off(hub, "bo")
    a_yard_job(hub)
    told = [n["title"] for n in notices_told(hub, {"kind": "notice"})]
    assert any(why in t and "is waiting" in t for t in told), told


# ------------------------------------------------------------------------------------------------- writing one
def test_the_workflow_editor_offers_them_and_the_pages_say_them_in_words(hub):
    app = App(hub, dev=True)
    assert app._catalog(M(hub, "una"))["people"] == [["record.assignee", "the assignee"], ["record.reporter", "the reporter"],
                                                      ["record.assignee.manager", "the assignee's manager"], ["record.reporter.manager", "the reporter's manager"]]
    use(hub, WATCH)
    from nova.web.flow_details import _Ctx
    ctx = _Ctx(app, hub.workflow("yard-watch")[0])
    act = {"action": "record.assign", "params": {"to": "{{record.reporter.manager}}"}}
    assert app._do_sentence(ctx, act) == "Gives this record to the reporter's manager."
