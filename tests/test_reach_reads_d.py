"""Read paths that still leaked access scoped to a record's members (phase G, G7 lane d): the chart of a subject, the
mention picker, a reference typed by its title, the register form's duplicate check, a message addressed to one member
and the calendar's Busy block. The fixture is the neutral world of ``test_reach_work`` (a Team that lists its members,
a Job that falls under it and may be about a customer)."""
import json
import re

import pytest

from nova import schema
from nova.engine import _split_for_directive
from nova.hub import Denied
from nova.mentions import mentions_of
from tests.conftest import M
from tests.test_reach_work import _in_force, _item, _world
from test_web import call, server, token  # noqa: F401 - server is a fixture


def _customer(hub):
    return f"Customer/{hub.search_records(M(hub, 'amara'), 'Customer', limit=1)[0]['id']}"


# ------------------------------------------------------------------------------------------------------ the chart
def test_a_chart_holds_only_the_records_in_reach_and_counts_none_of_the_others(hub, server):  # noqa: F811
    """A subject's chart lists what is about them, grouped by data class. A job about the customer in a team the reader
    is not in is not listed, not counted as withheld, and its type, id and scope label are nowhere in the answer."""
    w = _world(hub)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    pat = _customer(hub)
    mine = hub.create_record(amara, "Job", {"title": "Pack the van too", "team": {"reference": w["alpha"]},
                                            "customer": {"reference": pat}})
    theirs = hub.update_record(amara, w["b"], {"customer": {"reference": pat}})
    ch = hub.file_of(liam, pat)
    jobs = [r for rs in ch["classes"].values() for r in rs if r["resourceType"] == "Job"]
    assert [r["id"] for r in jobs] == [mine["id"]] and ch["withheld"] == 0
    assert theirs["id"] not in json.dumps(ch, default=str) and "you are not in" not in json.dumps(ch, default=str)
    assert "withheld_note" not in ch
    # the override role (and a member of the team) reaches it; the same chart lists both
    both = [r["id"] for rs in hub.file_of(amara, pat)["classes"].values() for r in rs if r["resourceType"] == "Job"]
    assert sorted(both) == sorted([mine["id"], theirs["id"]])
    # over the API: the same
    code, body = call(server, "GET", f"/api/file/{pat}", token(hub, "liam"))
    assert code == 200 and theirs["id"] not in body and "you are not in" not in body
    assert json.loads(body)["withheld"] == 0


# ------------------------------------------------------------------------------------------- the mention picker
def test_the_mention_picker_refuses_a_record_out_of_reach_as_it_refuses_one_that_is_not_there(hub, server):  # noqa: F811
    """``GET /api/mentions/candidates``: out of reach is refused, and a record no one has is refused in the same
    words, so the answer says nothing of whether the record exists; in reach it lists the people."""
    w = _world(hub)
    liam, kim = M(hub, "liam"), M(hub, "kim")
    with pytest.raises(Denied) as hidden:
        mentions_of(hub).candidates(liam, w["b"])
    with pytest.raises(Denied) as gone:
        mentions_of(hub).candidates(liam, "Job/000000000000000000000000")
    assert str(hidden.value) == str(gone.value) and "Beta" not in str(hidden.value)
    assert {c["id"] for c in mentions_of(hub).candidates(kim, w["b"])} >= {"kim", "amara"}
    tk = token(hub, "liam")
    c1, b1 = call(server, "GET", f"/api/mentions/candidates?ref={w['b']}", tk)
    c2, b2 = call(server, "GET", "/api/mentions/candidates?ref=Job/000000000000000000000000", tk)
    assert (c1, b1) == (c2, b2) and c1 == 403 and "kim" not in b1
    assert call(server, "GET", f"/api/mentions/candidates?ref={w['a']}", tk)[0] == 200


# -------------------------------------------------------------------------------- a search with no one in particular
NOTE = '''id = "Note"
label = "Note"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "job"
type = "reference"
target = ["Job"]
'''


def test_a_search_with_no_member_hands_back_no_stub_and_a_typed_title_out_of_reach_is_not_found(hub, server):  # noqa: F811
    """``search_records(None, ...)`` has no one's reach to filter by; it never hands back what is closed (a stub of it
    says it is there). A reference typed by the title of a job in a team the reader is not in is answered as a title
    no job has."""
    w = _world(hub)
    _in_force(hub, NOTE)
    for text in (None, "Paint the shed"):
        got = hub.search_records(None, "Job", text=text, limit=None)
        assert not [r for r in got if (r.get("meta") or {}).get("withheld", {}).get("scope")], text
    assert hub.search_records(None, None, text="Paint the shed", limit=None) == []
    liam, kim = token(hub, "liam"), token(hub, "kim")
    out = {}
    for who, tk, title in (("hidden", liam, "Paint the shed"), ("missing", liam, "Mow the lawn")):
        code, body = call(server, "POST", "/records/Note", tk, form={"title": "n", "job": title})
        out[who] = (code, re.sub(re.escape(title), "T", re.sub(r"<[^>]*>|\s+", " ", body)))
    assert out["hidden"][0] == out["missing"][0] and out["hidden"][1] == out["missing"][1], out
    assert "not a record you may read" not in out["hidden"][1]
    code, _ = call(server, "POST", "/records/Note", kim, form={"title": "n", "job": "Paint the shed"})
    assert code in (200, 303) and schema.ref_of(hub.search_records(M(hub, "kim"), "Note", limit=None)[0]["job"]) == w["b"]


# ------------------------------------------------------------------------------------------------------ duplicates
CASE = '''id = "Case"
label = "Case"
scheme = "workshop-service"
extends = "Subject"
subject = true
[access]
scope = "team"
[[field]]
name = "team"
type = "reference"
target = ["Team"]
required = true
'''


def test_the_duplicate_check_of_a_register_form_looks_only_among_what_the_member_reaches(hub):
    """A subject type under a scope: a person registering a case with the name of one in a team they are not in is
    not shown it (the form lists each match by title), and one in their own team still is."""
    w = _world(hub)
    _in_force(hub, CASE)
    amara, liam = M(hub, "amara"), M(hub, "liam")
    hub.create_record(amara, "Case", {"name": "Nadia Ferris", "team": {"reference": w["beta"]}})
    mine = hub.create_record(amara, "Case", {"name": "Omar Stein", "team": {"reference": w["alpha"]}})
    again = lambda name, team: {"resourceType": "Case", "name": name, "team": {"reference": team}}  # noqa: E731
    assert hub.duplicates("Case", again("Nadia Ferris", w["alpha"]), liam) == []
    assert [d["id"] for d in hub.duplicates("Case", again("Omar Stein", w["alpha"]), liam)] == [mine["id"]]
    assert [d["name"] for d in hub.duplicates("Case", again("Nadia Ferris", w["beta"]), amara)] == ["Nadia Ferris"]
    assert hub.duplicates("Case", again("Nadia Ferris", w["beta"]))  # the hub's own check: no member, all of them


# ------------------------------------------------------------------------------------------------- direct messages
def test_a_message_to_one_member_about_a_record_out_of_their_reach_goes_out_neutral(hub):
    """``message.send`` to ``member:<id>``: the connector service sends the body, so a message about a record the
    member is not in the scope of is queued as the neutral notice, as a role's is for those out of reach."""
    w = _world(hub)
    amara, liam, kim = M(hub, "amara"), M(hub, "liam"), M(hub, "kim")
    run, _ = _item(hub, amara, w["b"])
    run = hub.engine.run(run["id"])
    assert _split_for_directive(hub, run, "member:liam") == [(liam, "reach")]
    assert _split_for_directive(hub, run, "member:kim") is None  # in reach: queued whole
    assert _split_for_directive(hub, run, "member:nobody-here") is None
    from nova.engine import NEUTRAL_SCOPE_BODY, act_message_send
    from nova.workflows import Step
    step = Step(id="tell", title="Tell them", kind="automation", action="message.send", params={"subject": "Paint"})
    for to, whole in (("member:liam", False), ("member:kim", True)):
        out = act_message_send(hub.engine, run, step, {"to": to, "subject": "Paint", "body": "Paint the shed, Beta"},
                               amara)
        row = hub.db.outbox.find_one({"id": out["message_id"]})
        assert row["recipient"] == to
        assert (row["body"] == "Paint the shed, Beta") == whole, to
        assert whole or (row["body"] == NEUTRAL_SCOPE_BODY and "Paint the shed" not in json.dumps(row, default=str)
                         or "Paint the shed" not in row["body"])


# ---------------------------------------------------------------------------------------------------- the calendar
SLOT = '''id = "Slot"
label = "Slot"
scheme = "workshop-service"
extends = "Booking"
[access]
scope = "team"
[booking]
marked = ["soon", "urgent"]
[[field]]
name = "team"
type = "reference"
target = ["Team"]
required = true
'''
DAY = "2030-01-07"


def test_a_calendar_block_out_of_reach_holds_the_time_and_says_nothing_more(hub, server):  # noqa: F811
    """A booking in a team the reader is not in is a Busy block of its time: it names no record (no address), carries
    no priority mark and is not listed with who it is with; a booking in their team is the full block."""
    w = _world(hub)
    _in_force(hub, SLOT)
    amara = M(hub, "amara")
    pat = _customer(hub)
    theirs = hub.create_record(amara, "Slot", {"team": {"reference": w["beta"]}, "start": f"{DAY}T09:00",
                                               "end": f"{DAY}T09:15", "with": ["kim"], "subject": {"reference": pat},
                                               "reason": "Secret reason", "priority": "urgent"})
    mine = hub.create_record(amara, "Slot", {"team": {"reference": w["alpha"]}, "start": f"{DAY}T10:00",
                                             "end": f"{DAY}T10:15", "with": ["liam"], "priority": "urgent"})
    from nova.engine import bookings
    b = {x["record"]["id"]: x for x in bookings(hub, member=M(hub, "liam"), since=DAY, until="2030-01-08")}
    assert b[theirs["id"]]["priority"] == "" and b[theirs["id"]]["subject"] is None and b[theirs["id"]]["reason"] == ""
    assert b[theirs["id"]]["withheld"] and not b[mine["id"]]["withheld"]
    from nova.web.server import App
    app = App(hub, dev=False)
    out = {x["ref"] or "-": x for x in (app._shown(M(hub, "liam"), x) for x in b.values())}
    busy = out["-"]
    assert busy["start"] and busy["end"] and not busy["sees"] and busy["kept"]
    assert busy["name"] == "Busy" and busy["ref"] == "" and busy["priority"] == "" and busy["mark"] == ""
    assert out[f"Slot/{mine['id']}"]["kept"] is False
    page = call(server, "GET", f"/schedule?date={DAY}", token(hub, "liam"))[1]
    assert theirs["id"] not in page and "Secret reason" not in page and "Paint the shed" not in page
    blocks = re.findall(r'<div class="(cal-ev[^"]*busy[^"]*)"[^>]*>(.*?)</div>', page, re.S)
    assert blocks and not [c for c, _ in blocks if "marked-" in c] and not [t for _, t in blocks if "cal-pri" in t]
    # in the list a Busy block is not listed with whom it is with; a block in reach is
    listing = page.split('class="cal-list"')[1]
    busy_li = [li for li in re.findall(r"<li>(.*?)</li>", listing, re.S) if "09:00" in li]
    assert busy_li and "who" not in busy_li[0] and "Busy" in busy_li[0]
    assert any("who" in li for li in re.findall(r"<li>(.*?)</li>", listing, re.S) if "10:00" in li)
