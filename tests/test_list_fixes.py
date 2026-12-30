"""What the 2026-12-10 review asked of lists, notices and references, held on the boatyard (tests/packs/neutral): a
notice from a workflow is told only to people who can see its record, the workflow check reads a notice's params when
the workflow is written, a reference named in words reads only types the reader may read (and a field that may point
anywhere names by key), a board works out where its cards are once, All work reads its records together, and a stage
board puts work in the state it is in."""
import json

import pytest

from conftest import notices_told
from nova import engine as engmod
from nova import views as viewmod
from nova import views_query
from nova import workflows as wfmod
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401 - the boatyard, built once

CREW = {"id": "Crew", "label": "Crew", "scheme": "yardwork", "title": "{name}",
        "members": {"field": "members", "override": ["yard-lead"], "restricted": "private"},
        "field": [{"name": "name", "required": True},
                  {"name": "members", "type": "member", "list": True, "agents": True},
                  {"name": "private", "type": "boolean"}]}
CHORE = {"id": "Chore", "label": "Chore", "scheme": "yardwork", "title": "{what}", "access": {"scope": "crew"},
         "field": [{"name": "what", "required": True},
                   {"name": "crew", "type": "reference", "target": ["Crew"], "required": True}]}


def _a_crew_chore(hub, ids):
    """The Hull gang is private and lists Bo; its chore is seen by Bo and by the yard lead (the override role), and not by
    Mel at the dock office. Returns a run whose record is the chore."""
    una, finn = hub.member("una"), hub.member("finn")
    for doc in (CREW, CHORE):
        hub.approve(finn, "type", doc["id"], hub.propose("type", una, json.dumps(doc), "a crew's chores")["version"])
    crew = hub.create_record(una, "Crew", {"name": "Hull gang", "private": True, "members": ["bo"]})
    chore = hub.create_record(una, "Chore", {"what": "Scrape the hull", "crew": {"reference": f"Crew/{crew['id']}"}})
    ref = f"Chore/{chore['id']}"
    assert hub.reach(hub.member("mel")).keeps_from(ref) and not hub.reach(hub.member("bo")).keeps_from(ref)
    return {**hub.engine.run(ids["run"]), "record": ref}


def _told(hub, run, title):
    return sorted(r["assignee"] or f"role:{r['role']}" for r in notices_told(hub,
        {"run_id": run["id"], "kind": "notice", "title": title}))


# ------------------------------------------------------------------------------------------ notice.send and reach
def test_a_notice_to_a_role_is_told_only_to_people_who_can_see_the_record_and_names_only_them(yard):  # noqa: F811
    hub, ids = yard
    run = _a_crew_chore(hub, ids)
    send = engmod.CORE_ACTIONS["notice.send"]
    mel = hub.member("mel")
    out = send(hub.engine, run, None, {"to": ["role:shipwright", "member:mel"], "text": "Hull is ready"}, mel)
    assert out["told"] == ["Bo Zwicker"] and out["summary"] == "Told Bo Zwicker"
    assert _told(hub, run, "Hull is ready") == ["bo"]        # Mel was named, and could not see it: nor is he said to be told


def test_a_notice_nobody_in_reach_would_see_goes_to_the_escalation_role_by_name(yard):  # noqa: F811
    hub, ids = yard
    run = _a_crew_chore(hub, ids)
    out = engmod.CORE_ACTIONS["notice.send"](hub.engine, run, None, {"to": "role:dock-office", "text": "Nobody sees this"},
                                             hub.member("mel"))
    assert out["told"] == [] and "next in line" in out["summary"]
    assert _told(hub, run, "Nobody sees this") == ["finn", "una"]   # the yard lead reaches the chore; Mel does not


# ------------------------------------------------------------------------------------------ the workflow check
def _flow(to, text="Hello"):
    return json.dumps({"id": "yard-tell", "title": "Tell", "record": "Job",
                       "start": {"label": "Told", "do": [{"id": "tell", "action": "notice.send",
                                                          "params": {"to": to, "text": text}}]}})


def test_the_workflow_check_reads_a_notice_s_to_and_text_when_the_workflow_is_written(yard):  # noqa: F811
    hub, _ = yard
    for to, text, said in (("role:nobody-holds-this", "Hi", "no such group"), ("ghost", "Hi", "no such member"),
                           ([], "Hi", "who is told"), ("role:shipwright", "  ", "has none")):
        with pytest.raises(wfmod.DefinitionError) as e:
            hub.check_workflow(_flow(to, text))
        assert any(said in p and "notice.send" in p for p in e.value.problems), (to, e.value.problems)
    assert hub.check_workflow(_flow(["role:shipwright", "member:mel", "bo", "{{record.holder}}"])).id == "yard-tell"


# ------------------------------------------------------------------------------------------ a reference in words
def test_a_reference_named_by_title_reads_only_a_type_the_reader_may_read_and_any_record_names_by_key(yard):  # noqa: F811
    hub, ids = yard
    holder = {"target": ["Holder"]}
    ida = hub.title(hub.records.read("Holder", ids["Holder"]))
    bo, portal = hub.member("bo"), hub.member("dock-portal")   # the portal writes jobs and reads no berth holder
    assert views_query.named_refs(hub, bo, holder, ida) == [f"Holder/{ids['Holder']}"]
    assert views_query.named_refs(hub, portal, holder, ida) == []          # not even that it exists
    anywhere = {"target": ["*"]}
    assert views_query.named_refs(hub, bo, anywhere, ida) == []           # any record: by key only
    assert views_query.named_refs(hub, bo, anywhere, ids["key"]) == [f"Job/{ids['Job']}"]


# ------------------------------------------------------------------------------------------ one reading of the stops
def test_a_board_works_out_where_its_cards_are_once(yard, monkeypatch):  # noqa: F811
    hub, ids = yard
    asked = []
    real = hub.stops_of
    monkeypatch.setattr(hub, "stops_of", lambda member, recs: asked.append(len(list(recs))) or real(member, recs))
    one, wrong = viewmod.widget({"kind": "board", "type": "Job", "group_by": "stage"}, 0)
    assert not wrong, wrong
    got = viewmod.compute(hub, hub.member("mel"), viewmod.View(id="t", title="T", widgets=[one]))[0]
    assert list(got["groups"]) == ["estimating", "agreeing"] and len(asked) == 1


def test_all_work_reads_its_records_in_one_read(yard, monkeypatch):  # noqa: F811
    hub, ids = yard
    app = App(hub, dev=True)
    calls = []
    real = hub.records.read_many
    monkeypatch.setattr(hub.records, "read_many", lambda refs: calls.append(sorted(refs)) or real(refs))
    code, _, body = app.handle("GET", "/runs?status=any", {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")
    assert code == 200 and any(len(c) >= 2 and all(r.startswith("Job/") for r in c) for c in calls), calls


# ------------------------------------------------------------------------------------------ the stage board
def test_work_at_a_state_with_no_work_of_its_own_is_in_that_state_s_column(yard, monkeypatch):  # noqa: F811
    hub, ids = yard
    iid = ids["items"][0]
    item = hub.engine.item(iid)
    hub.db.runs.set(item["run_id"], {"at": "done"})   # its run is at a state that has no work of its own
    step = hub.workflow("yard-job")[0].step(item["step_id"])
    monkeypatch.setattr(step, "at_state", None)       # and the step says no state
    assert hub.workflow("yard-job")[0].step(item["step_id"]).at_state is None
    app = App(hub, dev=True)
    code, _, body = app.handle("GET", "/board?group=step&workflow=yard-job", {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")
    page = body.decode()
    col = page.split('data-col="stage-done"', 1)[1].split("</section>", 1)[0]
    first = page.split('data-col="stage-estimating"', 1)[1].split("</section>", 1)[0]
    assert code == 200 and f'data-card="{iid}"' in col and f'data-card="{iid}"' not in first  # a card is the item, which opens on its record's page
