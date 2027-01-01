"""A picture asked for in words (``nova/drawing_agent.py``, ``nova/web/draw_pages.py``, issue #511), with a scripted model. What matters: the
agent is never given a record or its name, though the place is closed to it; what it answers is checked as whoever asked; and nothing is
kept until they save it."""
import json
import re
import urllib.parse

import pytest

from conftest import M
from mcp_yard import call, ok, refused
from nova import acting, drawing_agent, drawings, export, models, pictures
from nova.agents.runner import AgentRunner, LocalClient
from nova.hub import Denied, Invalid, NotFound
from nova.web.server import App
from test_pictures import CODE, JOBS, Plans
from yard_world import SITE, approved

AGENT = "scribe-agent"
BARS = {"title": "Points by status", "data": [{"query": "type = Job", "by": "status", "totals": "sum(points) as size"}], "chart": "bars", "code": ""}
DRAWN = {"title": "Boxes", "data": [{"query": "type = Job ORDER BY title", "columns": "record, points as size"}], "chart": "", "code": CODE.replace("i, width: 30", "i, width: r.size")}


class Box(Plans):
    """The yard, with an agent whose approved profile lets it draw. ``sent``: each prompt its model was sent, whole."""

    def __init__(self, hub, monkeypatch):
        super().__init__(hub)
        self.sent, self.answers, call = [], [], models.Standin.__call__
        was = M(hub, AGENT)["profile"]["skills"]
        asked = hub.propose_agent_profile(M(hub, "rana"), AGENT, {"skills": [*was, drawing_agent.SKILL]})
        hub.approve_agent_profile(M(hub, "amara"), AGENT, asked["version"])

        def spy(standin, model, system, prompt, *a, **kw):
            self.sent.append(system + "\n" + prompt)
            return call(standin, model, system, prompt, *a, **kw)
        monkeypatch.setattr(models.Standin, "__call__", spy)

    def works(self, *answers) -> int:
        """The agent does what its inbox asks it to draw, once, its model answering these in turn. (The workshop has other work for it too.)"""
        left, client = list(answers), LocalClient(self.hub, AGENT)
        whole = client.inbox
        client.inbox = lambda: [i for i in whole() if (i.get("output") or {}).get("drawing_for")]
        gateway = models.ModelGateway(self.hub, standins={drawing_agent.SKILL: lambda ctx: left.pop(0)})
        return AgentRunner(client, gateway, lambda *a: None).work_once()

    def ask(self, words: str = "Who has the most points?", *, who: str = "liam", ref: str | None = None, **more) -> dict:
        ref = ref or self.open
        return self.run(drawing_agent.ask(self.hub, M(self.hub, who), ref, words, **more))

    def run(self, run: dict | str) -> dict:
        return self.hub.db.runs.get(run if isinstance(run, str) else run["id"])

    def got(self, run) -> dict:
        return self.run(run)["ctx"]["picture"]

    def save(self, run: dict, who: str = "liam", **more) -> str:
        return drawing_agent.save(self.hub, M(self.hub, who), self.run(run), "Plan", **more)

    def request(self, who: str, method: str, path: str, **form):
        body = urllib.parse.urlencode(form).encode()
        status, headers, out = App(self.hub, dev=True).handle(method, path, {"cookie": f"nova_as={M(self.hub, who)['id']}", "sec-fetch-site": "same-origin",
                                                                             "content-type": "application/x-www-form-urlencoded"}, body)
        return status, headers, out if isinstance(out, str) else out.decode()


@pytest.fixture
def box(hub, monkeypatch):
    return Box(hub, monkeypatch)


# ------------------------------------------------------------------------------------------------ what the agent is given
def test_it_draws_for_a_place_it_may_not_open_and_is_sent_no_record_and_no_name(box):
    hub = box.hub
    with pytest.raises(Denied):
        hub.read_record(M(hub, AGENT), box.shut)
    run = box.ask("Points for each status", who="amara", ref=box.shut)
    assert box.works(BARS) == 1 and box.got(run)["answer"]["title"] == "Points by status"
    [sent] = box.sent
    assert "Points for each status" in sent and '"points"' in sent and "In hand" in sent
    held = [r for t in ("Yard", "Site", "Job") for r in hub.search_records(M(hub, "amara"), t, limit=50)]
    assert len(held) == 13
    for r in held:
        for v in (r["id"], r.get("title"), r.get("name"), hub.key_of(f"{r['resourceType']}/{r['id']}"), r.get("cost")):
            assert not v or not re.search(rf"\b{re.escape(str(v))}\b", sent), v
    assert "Shut" not in json.dumps([dict(e) for e in hub.track.list(run_id=run["id"], limit=50)])   # nor is the place on what is said of the work
    plan = box.save(run, "amara")
    assert hub.direct_owner(hub.read_record(M(hub, "amara"), plan)) == box.shut and "200" in box.page("amara", plan).panes["data"]


def test_it_is_offered_the_fields_the_asker_may_read_as_a_person_reads_them(box):
    of = lambda who, t: next(x for x in drawing_agent.offer(box.hub, M(box.hub, who), box.open) if x["type"] == t)
    amara, jo = ({f["name"]: f for f in of(who, "Job")["fields"]} for who in ("amara", "jo"))
    assert "cost" in amara and "cost" not in jo
    assert amara["cost"] == {"name": "cost", "label": "Cost", "kind": "number", "unit": "CAD"}
    assert amara["status"]["choices"][0] == "To do" and amara["helps"]["holds"] == "Site" and amara["who"]["holds"] == "a person" and amara["tags"]["many"]
    offered = [x["type"] for x in drawing_agent.offer(box.hub, M(box.hub, "liam"), box.open)]
    assert offered[0] == "Job" and not {"Plan", "Visualization", "Drawing"} & set(offered)   # what is there comes first
    box.ask(who="jo")
    box.works(BARS)
    assert '"points"' in box.sent[0] and '"cost"' not in box.sent[0]   # the agent itself may read a cost


def test_types_past_the_room_are_given_by_name_alone(box):
    offer = lambda most: drawing_agent.offer(box.hub, M(box.hub, "amara"), box.open, most=most)  # noqa: E731
    whole = offer(10**9)
    sizes = [len(json.dumps(t)) for t in whole]
    n = max(range(1, len(whole) - 1), key=lambda i: sizes[i])   # the longest one doesn't fit, by a character: each after it would, and has none either
    got = offer(sum(sizes[:n + 1]) - 1)
    assert got[:n] == whole[:n] and all("fields" in t for t in whole)
    assert got[n:] == [{"type": t["type"], "label": t["label"]} for t in whole[n:]]


# ------------------------------------------------------------------------------------------------ what it answers
def test_an_answer_that_would_not_work_goes_back_once_with_why(box):
    wrong = {**BARS, "data": [{**BARS["data"][0], "totals": "sum(weight) as size"}]}
    run = box.ask()
    box.works(wrong, BARS)
    assert len(box.sent) == 2 and "not accepted" in box.sent[1] and "weight" in box.sent[1] and box.got(run)["answer"]["chart"] == "bars"
    again = box.ask()
    box.works(wrong, wrong)
    assert box.got(again)["answer"] is None and "weight" in box.got(again)["why"] and not drawing_agent.waits(box.hub, box.run(again))


@pytest.mark.parametrize("change, why", [
    ({"chart": ""}, "or else code"), ({"title": ""}, "title:"),
    ({"data": []}, "one request or more"), ({"chart": "lines"}, "say what its totals are by"), ({"chart": "", "code": "let a = 1"}, "called draw"),
    ({"chart": "", "code": "draw(data, {width: 600})"}, "called draw"),
    ({"data": [{**JOBS, "place": "SIT-1"}]}, "its place is here or everywhere")],
    ids=["neither", "no-title", "no-data", "no-steps", "no-draw", "draw-not-defined", "a-place"])
def test_an_answer_is_taken_only_when_it_could_be_drawn(box, change, why):
    run = box.ask()
    with pytest.raises(Invalid) as exc:
        drawing_agent.take(box.hub, M(box.hub, AGENT), box.got(run)["item"], {**BARS, "data": [{**BARS["data"][0], "by": ""}] if "lines" in change.values() else BARS["data"], **change})
    assert why in " | ".join(exc.value.problems) and drawing_agent.waits(box.hub, box.run(run))


def test_of_a_chart_and_code_the_chart_is_kept_where_it_can_show_the_data(box):
    of = lambda **more: box.works({**BARS, "code": DRAWN["code"], **more}) and box.got(run)["answer"]
    run = box.ask()
    got = of()
    assert (got["chart"], got["code"], got["needs"]) == ("bars", "", [])
    run = box.ask()
    got = of(chart="lines", data=DRAWN["data"])   # a line has nothing to run along
    assert got["chart"] == "" and got["code"] == DRAWN["code"]


def test_a_change_that_changes_nothing_goes_back_and_is_said(box):
    done = box.ask()
    box.works(BARS)
    there = lambda run: box.request("liam", "GET", f"/records/{box.open}/draw?asked={run['id']}")[2]   # noqa: E731
    change = box.ask("Those in hand", after=done["id"])
    box.works(BARS, {**BARS, "data": [{**BARS["data"][0], "query": 'type = Job AND status = "In hand"'}]})
    assert "the picture is as it was" in box.sent[-1] and "In hand" in box.got(change)["answer"]["data"][0]["query"]
    named = box.ask("Call it Work", after=done["id"])
    box.works({**BARS, "title": "Work"})
    assert "Only its title is different." in there(named) and "Only its title" not in there(change) + there(done)
    twice = box.ask("Those in hand", after=done["id"])
    box.works(BARS, BARS)
    assert box.got(twice)["answer"] is None and "the picture is as it was" in there(twice)


def test_a_refusal_names_no_record_to_the_agent(box):
    """A name that several records have is said with their names to a person, who may read them."""
    box.ask(who="amara")
    box.works({**BARS, "data": [{**BARS["data"][0], "query": 'type = Job AND helps = "site"'}]}, BARS)
    assert "is not the name of exactly one site" in box.sent[1] and not re.search(r"Open site|Shut site|Far site", box.sent[1])


def test_only_the_agent_that_was_asked_answers_and_only_whoever_asked_sees_it(box):
    run = box.ask()
    for who in ("sam", "intake-agent"):
        with pytest.raises(Denied):
            drawing_agent.take(box.hub, M(box.hub, who), box.got(run)["item"], BARS)
    for who, says in (("amara", 404), ("sam", 403)):   # amara may ask for a picture there too; sam may not
        with pytest.raises(NotFound):
            drawing_agent.asked(box.hub, M(box.hub, who), box.open, run["id"])
        assert box.request(who, "GET", f"/records/{box.open}/draw?asked={run['id']}")[0] == says
    second = box.ask("Something else")   # the first is not waited for any more
    assert not drawing_agent.waits(box.hub, box.run(run)) and drawing_agent.waits(box.hub, second)
    for who in (AGENT, "amara"):
        with pytest.raises(Denied), acting.acting_for(box.hub, M(box.hub, "amara"), "a chat"):
            box.ask(who=who)


def test_no_other_way_to_the_work_tells_what_was_asked_or_where(box):
    """Asked by one who may open the place (Liam), a policy owner who may not (Rana) and one who is neither (Jo), before the answer and after: the
    lists and pages of work, Your work, the agent's queue, the track, what is exported, and a chat. A policy owner sees on the track that a
    picture was asked for, by whom and when."""
    hub = box.hub
    hub.update_record(M(hub, "amara"), box.shut, {"people": ["amara", "liam"]})
    run = box.ask("Count the starlings", who="amara", ref=box.shut)
    rid, item, seq = run["id"], box.got(run)["item"], run["root_event"]
    told, place = ("starlings", "Magpies", "sum(points)"), ("Shut site", box.shut.split("/")[1], hub.key_of(box.shut))
    lists = ["/runs?status=any", "/runs?status=any&q=picture", "/api/runs", "/", "/api/inbox", "/board", f"/team/{AGENT}/queue",
             "/search?q=starling", "/search?q=picture", "/records/Site"]
    itself = [f"/runs/{rid}", f"/api/runs/{rid}", f"/items/{item}", f"/api/items/{item}/context"]
    track = [f"/api/events?run={rid}", f"/api/events/{seq}/chain", f"/track/{seq}", f"/team/{AGENT}"]   # an agent's page has what it did, for a policy owner
    whole_track = ["/api/events", "/track", f"/access?subject={box.shut}", f"/access?subject={box.shut}&format=csv"]   # the place's own events too

    for path in (*lists, *itself[:2], *track, *whole_track):   # each is a way that is there: the asker, a policy owner too, is answered
        assert box.request("amara", "GET", path)[0] == 200, path

    def nowhere(secrets, said, way):
        assert not [x for x in secrets if x in said], way
    for answered in (False, True):
        if answered:
            assert box.works({**BARS, "title": "Magpies"}) == 1 and box.got(run)["answer"]["title"] == "Magpies"
        assert rid in box.request("amara", "GET", "/api/runs")[2]   # the asker's own list has it
        for who in ("liam", "rana", "jo"):
            secrets = (*told, *(place if who != "liam" else ()))
            for path in [*lists, *itself, *track, *whole_track]:
                status, _, said = box.request(who, "GET", path)
                nowhere(told if path in whole_track else secrets, said, (who, path))
                if path in lists:
                    nowhere((rid, item), said, (who, path))
                assert status in ((403, 404) if path in itself else (200, 403, 404)), (who, path, status)
            for model in (False, True):
                chat = lambda tool, **args: call(hub, who, tool, args, sid="core", model=model)
                assert ok(chat("query_records", query='text ~ "starlings"'))["total"] == 0
                refused(chat("find_by_key", key=hub.item_key(item)), "not_found")
                refused(chat("read_item", item=item), "not_found", "denied")
                nowhere((*secrets, item), json.dumps(ok(chat("list_inbox"))), who)
        [asked] = json.loads(box.request("rana", "GET", f"/api/events/{seq}/chain")[2])["chain"]
        assert (asked["action"], asked["actor"], asked["data"]) == ("picture.asked", "amara", {"hidden": "content kept from you"})
        files, _ = export.everything(hub, M(hub, "rana"))
        nowhere(told, b"".join(files.values()).decode(), "everything")


def test_an_asker_who_may_no_longer_open_the_place_gets_nothing(box):
    run = box.ask(who="amara", ref=box.shut)
    box.hub.update_record(M(box.hub, "amara"), box.shut, {"people": ["rana"]})
    assert box.works(BARS) == 1 and box.sent == [] and box.got(run)["answer"] is None and not drawing_agent.waits(box.hub, box.run(run))


# ------------------------------------------------------------------------------------------------ what is kept
def test_its_code_is_kept_as_a_draft_a_model_wrote_and_runs_for_nobody_else(box):
    hub, liam = box.hub, M(box.hub, "liam")
    run = box.ask("Boxes")
    box.works(DRAWN)
    assert hub.search_records(liam, "Drawing", limit=5) == [] and hub.search_records(liam, "Plan", limit=5) == []
    plan = box.save(run)
    assert box.save(run) == plan   # pressed twice
    [drawing] = hub.search_records(liam, "Drawing", limit=5)
    ref = f"Drawing/{drawing['id']}"
    assert drawing["status"] == drawings.DRAFT and drawings.by_model(hub, ref) and [(n["column"], n["kind"]) for n in drawing["needs"]] == [("size", "number")]
    rec = hub.read_record(liam, plan)
    assert rec["about"] == "Boxes" and not drawings.by_model(hub, plan) and pictures.home(hub.record_type("Plan"), rec) == box.open
    assert box.page("liam", plan).given["code"] == DRAWN["code"] and box.page("sam", plan).given is None


def test_a_change_starts_from_the_picture_and_keeps_the_place_a_person_chose(box):
    plan = box.plan(chart="bars", about="Points for each job", data=[{**JOBS, "place": box.far}])
    run = box.ask("By status instead", ref=plan)
    box.works(BARS)
    assert "Points for each job" in box.sent[0] and "ORDER BY title" in box.sent[0] and box.far not in box.sent[0]
    assert box.save(run, title="Points") == plan
    rec = box.hub.read_record(M(box.hub, "liam"), plan)
    assert (rec["title"], rec["about"], rec["data"][0]["place"], rec["data"][0]["by"]) == ("Points", "Points for each job\n\nBy status instead", box.far, "status")


def test_changing_a_draft_of_ones_own_writes_that_draft_and_leaves_one_that_others_use(box):
    run = box.ask("Boxes")
    box.works(DRAWN)
    plan = box.save(run)
    drawing = box.hub.read_record(M(box.hub, "liam"), plan)["drawing"]
    taller = lambda n: DRAWN["code"].replace("height: 30", f"height: {n}")   # noqa: E731

    def changed(n):
        run = box.ask("Taller", ref=plan)
        box.works({**DRAWN, "code": taller(n)})
        return box.hub.read_record(M(box.hub, "liam"), box.save(run))["drawing"]
    assert changed(40) == drawing and box.hub.read_record(M(box.hub, "liam"), drawing["reference"])["code"] == taller(40)
    box.plan(drawing=drawing)
    assert changed(50) != drawing


# ------------------------------------------------------------------------------------------------ the page
def test_the_page_asks_waits_shows_and_saves(box):
    path = f"/records/{box.open}/draw"
    status, _, page = box.request("liam", "GET", path)
    assert status == 200 and "What do you want to see?" in page and "never given a record" in page
    assert f'href="{path}"' in box.request("liam", "GET", f"/records/{box.open}")[2]
    status, headers, _ = box.request("liam", "POST", path, do="ask", words="Boxes")
    there = headers["Location"]
    page = box.request("liam", "GET", there)[2]
    poll = re.search(r'data-asked="([^"]+)"', page)[1]
    assert status == 303 and "is drawing it" in page and json.loads(box.request("liam", "GET", poll)[2]) == {"waits": True}
    item = box.got(there.partition("asked=")[2])["item"]
    assert box.request("sam", "POST", f"/api/items/{item}/drawn")[0] == 404   # (work that is not theirs to open)
    box.works(DRAWN)
    assert json.loads(box.request("liam", "GET", poll)[2]) == {"waits": False}
    status, headers, page = box.request("liam", "GET", there)
    assert "frame-src" in headers["Content-Security-Policy"] and "data-box" in page and 'id="draw-failed"' in page and "What should be different?" in page
    status, headers, _ = box.request("liam", "POST", there, do="save", after=there.partition("asked=")[2], kind="Plan", title="Big boxes")
    assert status == 303 and box.hub.read_record(M(box.hub, "liam"), headers["Location"].removeprefix("/records/"))["title"] == "Big boxes"


def test_code_that_fails_goes_back_once_with_the_kind_of_error_and_its_line(box):
    run = box.ask("Boxes")
    box.works(DRAWN)
    there = f"/records/{box.open}/draw?asked={run['id']}"
    status, headers, _ = box.request("liam", "POST", there, do="failed", after=run["id"], kind="TypeError: Roof", line="2")
    second = headers["Location"].partition("asked=")[2]
    assert status == 303 and box.got(second)["failed"] == {"kind": "Error", "line": 2} and box.got(second)["words"] == ["Boxes"]
    box.works(DRAWN, {**DRAWN, "code": DRAWN["code"].replace("height: 30", "height: 40")})   # the same code would stop again
    assert "the picture is as it was" in box.sent[2] and "stopped with Error on line 2, which is:\n" + DRAWN["code"].split("\n")[1] in box.sent[1]
    assert 'id="draw-failed"' not in box.request("liam", "GET", headers["Location"])[2]
    assert box.request("liam", "POST", there, do="failed", after=second, kind="TypeError", line="2")[0] == 422


def test_words_nothing_came_of_are_still_in_the_box_and_still_about_the_picture_they_would_change(box):
    wrong, there = {**BARS, "title": ""}, lambda run: box.request("liam", "GET", f"/records/{box.open}/draw?asked={run['id']}")[2]
    first = box.ask("Points for each status")
    box.works(wrong, wrong)
    page = there(first)
    assert "could not draw it" in page and "What do you want to see?" in page and ">Points for each status</textarea>" in page and 'name="after"' not in page
    done = box.ask("Points for each status")
    box.works(BARS)
    assert "></textarea>" in there(done)   # (what was drawn isn't asked for again)
    change = box.ask("Those open", after=done["id"])
    box.works(wrong, wrong)
    page = there(change)
    assert "What should be different?" in page and ">Those open</textarea>" in page and f'name="after" value="{change["id"]}"' in page
    again = box.got(box.ask("Those in hand", after=change["id"]))
    assert again["before"]["title"] == "Points by status" and again["words"] == ["Points for each status", "Those in hand"]


def test_there_is_a_box_only_where_a_picture_may_be_kept_and_an_agent_that_draws_is_needed(hub):
    plans = Plans(hub)
    ask = lambda who, ref: App(hub, dev=True).handle("GET", f"/records/{ref}/draw", {"cookie": f"nova_as={M(hub, who)['id']}"}, b"")
    status, _, page = ask("liam", plans.open)
    assert status == 200 and b"No agent draws pictures here yet" in page and b"<textarea" not in page
    assert ask("liam", plans.yard)[0] == 403   # a yard owns no plan
    assert ask("liam", plans.shut)[0] in (403, 404)
    with pytest.raises(Invalid, match="no agent draws"):
        drawing_agent.ask(hub, M(hub, "liam"), plans.open, "Boxes")
    assert hub.skill(drawing_agent.SKILL).instructions == drawing_agent.HOW


def test_the_agent_is_told_that_the_place_asked_in_needs_no_condition(hub):
    """A local model asked for "the tasks of this space" wrote a condition on a record called that, and drew nothing, until the skill said
    so and one of its examples was asked in those words."""
    Plans(hub)
    told = " ".join(hub.skill(drawing_agent.SKILL).instructions.split())
    assert '"this space", "this project" or "here" needs no condition' in told
    assert '"How many points does each person have open in this space?"' in told


def test_a_place_that_takes_nothing_new_has_no_box(hub):
    plans = Plans(hub)
    approved(hub, SITE.replace('key = "SIT"\n', 'key = "SIT"\nadds_when = "record.name != \'Shut site\'"\n'))
    may = lambda ref: drawing_agent.kinds(hub, M(hub, "amara"), hub.read_record(M(hub, "amara"), ref))   # noqa: E731
    assert (may(plans.open), may(plans.shut)) == (["Plan"], [])
