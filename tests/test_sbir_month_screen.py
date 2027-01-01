"""The view "SBIR topics and submissions" (/views/sbir-month, modules/sbir/views/sbir-month.json): the open topics and the submissions by closing
date, for the person looking. It was the page /pages/sbir/month, which leads there. Every test says what day it is (``engine._now``): none reads a clock."""

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import re
import urllib.error
import urllib.request

import pytest

from conftest import private
from nova import views as viewmod
from nova import views_rows, views_words
from test_sbir import (WF, batches, decide, filled, firm, opened, pref, proposed, read, ref_of, released_for_the_agency,  # noqa: F401
                       reviewed, run_of, started, submission, submissions, submitted_to_the_agency, to_management, web)
from test_web import call, token

PAGE = "/views/sbir-month"


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None
UNDER_WAY, BATCHES, OPEN, AWAY, ENDED, CLOSED = ("Submissions under way", "Batches being reviewed", "Open topics", "With the agency", "Ended",
                                                 "Closed topics")


def computed(h, who="priya") -> list[dict]:
    (view,) = [v for v in h.views_for(h.member(who)) if v.id == "sbir-month"]
    return viewmod.compute(h, h.member(who), view)


def show(h, who="priya") -> dict:
    """The view as words: ``{"tables": {name: [row]}, "counts": {title: n}}``, a row's cells by their columns' labels."""
    tables, counts = {}, {}
    for w in computed(h, who):
        assert not w.get("note"), w["note"]
        if w["kind"] == "count":
            counts[w["title"]] = w["total"]
            continue
        name = next(n for n in (UNDER_WAY, BATCHES, OPEN, AWAY, ENDED, CLOSED) if w["title"].startswith(n))
        tables[name] = [{"ref": f"{r['resourceType']}/{r['id']}", "key": (r.get("meta") or {}).get("key") or "",
                         **{c["label"]: views_rows.cell(h, w, r, c) for c in w["columns"]}} for r in w["rows"]]
    return {"tables": tables, "counts": counts}


def rows(shown, title) -> list[dict]:
    return shown["tables"][title]


def row(h, title, start, who="priya") -> dict:
    (one,) = [r for r in rows(show(h, who), title) if start in (r.get("Topic") or r["Name"])]
    return one


def numbers(found) -> list[str]:
    return [r.get("Topic") or r["Name"].split()[0] for r in found]


def everything(shown) -> str:
    return repr(shown)


def store(h, ref, **data):
    """Data of a record written past the hub: what a test needs a record to hold, not how it came to."""
    h.db.records.c.update_one({"_id": ref}, {"$set": {f"data.{k}": v for k, v in data.items()}})


def at(h, *when):
    h.engine._now = datetime(*when)


# ----------------------------------------------------------------------------------------------------------- the topics
def test_with_no_batch_every_part_says_none_and_every_number_is_none(firm, web):
    shown = show(firm)
    assert set(shown["counts"].values()) == {0} and all(not found for found in shown["tables"].values()) and len(shown["tables"]) == 6
    code, page = call(web, "GET", PAGE, token(firm, "priya"))
    assert code == 200 and "None now." in page


def test_the_open_topics_are_sorted_by_closing_date_with_the_days_left_whatever_their_order_in_the_batch(firm):
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=sorted(held, key=lambda t: t["close_date"], reverse=True))
    at(firm, 2026, 12, 20, 9)
    found = rows(show(firm), OPEN)
    want = sorted(t["close_date"] for t in held)
    assert [r["Closes"] for r in found] == want and len(set(want)) > 2
    assert sorted(numbers(found)) == sorted(t["topic_number"] for t in held)
    for r in found:
        assert r["Days left"] == (date.fromisoformat(r["Closes"]) - date(2026, 12, 20)).days and r["ref"] == ref


def test_a_topic_with_no_closing_date_has_none_and_comes_last(firm):
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**held[0], "close_date": None}, *held[1:]])
    last = rows(show(firm), OPEN)[-1]
    assert last["Topic"] == held[0]["topic_number"] and last["Closes"] is None and last["Days left"] is None


def test_a_topic_collected_as_both_reads_as_both_programs_and_both_phases(firm):
    ref = opened(firm)
    topics = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**topics[0], "agency": "NSF", "program": "BOTH", "phase": "BOTH"}, *topics[1:]])
    assert row(firm, OPEN, topics[0]["topic_number"])["Agency and program"] == "NSF SBIR and STTR Phase I and II"


@pytest.mark.parametrize("days", [-2, -1, 0, 1, 2])
def test_a_topic_is_open_through_its_closing_day_and_closed_after(firm, days):
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**held[0], "close_date": (date(2026, 12, 26) + timedelta(days=days)).isoformat()}])
    at(firm, 2026, 12, 26, 9)
    shown = show(firm)
    here, there = (CLOSED, OPEN) if days < 0 else (OPEN, CLOSED)
    assert len(rows(shown, here)) == 1 and not rows(shown, there)
    if days >= 0:
        assert rows(shown, OPEN)[0]["Days left"] == days


def test_the_days_are_the_organization_s_not_the_server_s(firm):
    """10 p.m. on 25 December in Toronto is already the 26th in UTC: a topic that closes on the 25th is still open there."""
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**held[0], "close_date": "2026-12-25"}])
    firm.engine._now = datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc)
    shown = show(firm)
    assert [r["Days left"] for r in rows(shown, OPEN)] == [0] and not rows(shown, CLOSED)
    firm.engine._now = datetime(2026, 12, 26, 5, 1, tzinfo=timezone.utc)       # a minute past midnight there
    shown = show(firm)
    assert not rows(shown, OPEN) and [r["Closed"] for r in rows(shown, CLOSED)] == ["2026-12-25"]


def test_closed_topics_are_listed_with_their_batch_and_never_among_the_open_ones(firm):
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    first = min(t["close_date"] for t in held)
    gone = {t["topic_number"] for t in held if t["close_date"] == first}
    firm.engine._now = datetime.fromisoformat(first) + timedelta(days=1, hours=9)
    shown = show(firm)
    assert set(numbers(rows(shown, CLOSED))) == gone and {(r["ref"], r["Batch"], r["Closed"]) for r in rows(shown, CLOSED)} == {
        (ref, read(firm, ref)["title"], first)}
    assert set(numbers(rows(shown, OPEN))) == {t["topic_number"] for t in held} - gone


# ----------------------------------------------------------------------------------------------------------- the review
@pytest.mark.parametrize("held, said, tone", [
    ({"fit": "strong", "pursue": True}, "Strong fit, recommended", "done"), ({"fit": "possible", "pursue": True}, "Possible fit, recommended", "active"),
    ({"fit": "possible", "pursue": False}, "Possible fit, not recommended", "waiting"), ({"fit": "weak", "pursue": False}, "Weak fit, not recommended", "waiting"),
    ({"fit": "weak"}, "Weak fit", "waiting")])
def test_each_result_of_the_review_is_said_in_the_words_of_the_batch_s_table(firm, held, said, tone):
    ref = opened(firm)
    first = read(firm, ref)["topics"][0]
    store(firm, ref, topics=[{**first, **held}])
    (one,) = rows(show(firm), OPEN)
    assert one["Review"] == said and one["Review"].tone == tone


def test_a_batch_whose_topics_are_not_read_yet_says_so_and_not_that_it_has_none(firm):
    ref = started(firm)
    (batch,) = rows(show(firm), BATCHES)
    assert batch["ref"] == ref and batch["Topics"] == "Topics not read yet"


def test_a_topic_nobody_has_reviewed_says_no_review_is_kept_until_the_lead_keeps_one(firm):
    ref = reviewed(firm)                                             # the analyst's draft waits for the lead: no person has kept it
    shown = show(firm)
    found = rows(shown, OPEN)
    assert {r["Review"] for r in found} == {"No review kept"} and shown["counts"]["Open topics with no review"] == len(found)
    (batch,) = rows(shown, BATCHES)
    assert batch["ref"] == ref and batch["Stage"] == "Draft" and batch["Topics"] == f"{len(found)} topics"
    assert batch["Who has it now"] == "With Priya Singh"
    decide(firm, "priya", ref, "sbir-batch", "look", "keep")
    shown, held = show(firm), {t["topic_number"]: t for t in read(firm, ref)["topics"]}
    assert shown["counts"]["Open topics with no review"] == 0
    for r in rows(shown, OPEN):
        t = held[r["Topic"]]
        assert r["Review"] == f"{t['fit'].capitalize()} fit, {'recommended' if t['pursue'] else 'not recommended'}"
        assert r["Why"] == t["reason"] and r["Assigned to"] == "Not assigned yet"


def test_a_topic_left_out_of_a_review_is_told_apart_from_one_still_to_come(firm):
    ref = reviewed(firm)
    decide(firm, "priya", ref, "sbir-batch", "look", "drop")
    assert {r["Review"] for r in rows(show(firm), OPEN)} == {"No review kept"}
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**held[0], "fit": "strong", "pursue": True}, *held[1:]])
    assert row(firm, OPEN, held[1]["topic_number"])["Review"] == "Not in the review"


def test_a_topic_the_lead_assigned_to_nobody_says_so_once_the_batch_is_accepted(firm):
    proposed(firm)
    assert row(firm, OPEN, "DEMO-C01-02")["Assigned to"] == "Nobody was assigned"


# ------------------------------------------------------------------------------------------------------ the submissions
def test_a_submission_says_its_stage_who_has_it_and_when_it_closes_at_each_step(firm):
    proposed(firm)
    ref, closes = pref(firm, "DEMO-C01-01"), submission(firm, "DEMO-C01-01")["close_date"]
    under_way = rows(show(firm), UNDER_WAY)
    assert [r["ref"] for r in under_way] == [f"SbirPackage/{p['id']}" for p in sorted(submissions(firm), key=lambda p: p["close_date"])]
    assert not {"DEMO-C01-01", "DEMO-N02-01"} & set(numbers(rows(show(firm), OPEN)))              # each topic is there once
    filled(firm, ref)
    r = row(firm, UNDER_WAY, "DEMO-C01-01")
    assert r["key"] == submission(firm, "DEMO-C01-01")["meta"]["key"] and r["Name"].startswith("DEMO-C01-01 ")
    assert (r["Stage"], r["Closes"], r["Who has it now"], r["Late"]) == ("With the SME", closes, "With Ethan Bouchard", None)
    assert r["Days left"] == (date.fromisoformat(closes) - firm.engine._now.date()).days
    assert r["Answers for it"] == "Ethan Bouchard" and r["Review"] == f"{submission(firm, 'DEMO-C01-01')['fit'].capitalize()} fit"
    to_management(firm, "DEMO-C01-01")
    r = row(firm, UNDER_WAY, "DEMO-C01-01")
    assert (r["Stage"], r["Who has it now"]) == ("Management review", "With Daniel MacDonald")
    released_for_the_agency(firm, ref)
    r = row(firm, UNDER_WAY, "DEMO-C01-01")
    assert r["Stage"] == "Released, to submit" and r["Who has it now"].startswith("With Priya Singh")
    submitted_to_the_agency(firm, ref)
    shown = show(firm)
    (away,) = rows(shown, AWAY)
    assert away["ref"] == ref and away["Submitted"] == read(firm, ref)["submitted_on"] and away["Who has it now"] == "With Priya Singh"
    assert numbers(rows(shown, UNDER_WAY)) == ["DEMO-N02-01"] and "DEMO-C01-01" not in numbers(rows(shown, OPEN))
    decide(firm, "priya", ref, WF, "answer", "accept")
    shown = show(firm)
    (over,) = rows(shown, ENDED)
    assert over["Stage"] == "Selected for award" and not rows(shown, AWAY)


def test_work_an_agent_has_or_a_group_waits_for_or_nova_does_is_said_as_that(firm, monkeypatch):
    """The open work of a submission in each hand it can be in: by name for a person or an agent, else the group, else Nova or nobody."""
    run = {"status": "running", "steps": {}}
    has = lambda **item: views_words.Holding(firm).said(run, {"status": "open", "kind": "task", **item})       # noqa: E731
    group = firm.role("sbir-sme")["name"]
    analysts = firm.role("sbir-analyst")["name"]
    assert has(role="sbir-sme", assignee="ethan") == "With Ethan Bouchard"
    assert has(role="sbir-sme") == f"Waiting for anyone in {group}"
    assert has(role="sbir-analyst") == f"Waiting for an agent in {analysts}"
    assert has(role="sbir-analyst", assignee="sbir-analyst") == f"With the {firm.member('sbir-analyst')['name']}"
    assert has(status="waiting", role="sbir-sme", claimed_by="ethan") == "Nova is working on it"     # Ethan did the last step, and has it no more
    assert has(role=None) == "Nova is working on it"
    monkeypatch.setattr(firm, "role", lambda gid: {"name": "Estimators", "holders": [{"id": "gone", "kind": "person", "status": "left"}]})
    assert has(role="estimators") == "Waiting for Estimators, a group nobody is in"
    assert views_words.Holding(firm).said({"status": "completed", "steps": {}}, None) == "Nobody has it: no work is open on it"
    assert views_words.Holding(firm).said({"status": "running", "steps": {"fill": {"state": "failed"}}}, None).startswith("Stuck: ")


def test_a_submission_says_its_step_is_past_due_and_is_late_when_its_topic_closed_before_it_was_submitted(firm):
    proposed(firm)
    ref = pref(firm, "DEMO-C01-01")
    filled(firm, ref)
    due = datetime.fromisoformat(firm.db.items.get(run_of(firm, ref, WF)["item"])["due_at"].replace("Z", "+00:00"))
    on = due.astimezone(ZoneInfo("America/Toronto")).date()
    firm.engine._now = due - timedelta(minutes=1)
    assert row(firm, UNDER_WAY, "DEMO-C01-01")["Who has it now"] == "With Ethan Bouchard"
    firm.engine._now = due + timedelta(days=2)
    assert row(firm, UNDER_WAY, "DEMO-C01-01")["Who has it now"] == f"With Ethan Bouchard · this step was due {on}, 2 days ago"
    closes = date.fromisoformat(submission(firm, "DEMO-C01-01")["close_date"])
    firm.db.items.c.update_one({"_id": run_of(firm, ref, WF)["item"]}, {"$set": {"due_at": None}})
    firm.engine._now = datetime(closes.year, closes.month, closes.day, 23, 0)                                          # the last day is not late
    assert row(firm, UNDER_WAY, "DEMO-C01-01")["Late"] is None and show(firm)["counts"]["Late: their topic closed"] == 0
    firm.engine._now += timedelta(hours=2)
    r = row(firm, UNDER_WAY, "DEMO-C01-01")
    assert r["Late"] == "Late" and r["Days left"] == -1 and show(firm)["counts"]["Late: their topic closed"] >= 1


def test_a_withdrawn_submission_says_why_and_leaves_the_view_a_month_after_its_topic_closed(firm):
    proposed(firm)
    ref = pref(firm, "DEMO-C01-01")
    filled(firm, ref)
    decide(firm, "ethan", ref, WF, "finish", "withdraw", reason="Our partner cannot take part.")
    (over,) = rows(show(firm), ENDED)
    assert over["Stage"] == "Withdrawn" and over["Why"] == "Our partner cannot take part."
    closes = date.fromisoformat(submission(firm, "DEMO-C01-01")["close_date"])
    firm.engine._now = datetime(closes.year, closes.month, closes.day, 9) + timedelta(days=30)
    assert len(rows(show(firm), ENDED)) == 1
    firm.engine._now += timedelta(days=1)
    shown = show(firm)
    assert rows(shown, ENDED) == [] and shown["counts"][EARLIER] == 1


EARLIER = "Ended more than a month ago: see the list of submissions"


# -------------------------------------------------------------------------------------------------------- who sees what
def apart(h, *refs):
    """The records moved to another private space, which only Daniel is in."""
    home = private(h, h.create_record(h.member("priya"), "Space", {**h.space_defaults("Space"), "name": "Management only"}), ["daniel", "priya"])
    for ref in refs:
        h.place(h.member("priya"), ref, f"Space/{home['id']}", agreed=True)   # (what it asks first: tests/test_move_space.py)


def test_a_submission_a_person_may_not_see_is_not_on_their_view_nor_in_a_number(firm, web):
    proposed(firm)
    hidden = submission(firm, "DEMO-N02-01")
    apart(firm, f"SbirPackage/{hidden['id']}")
    seen, theirs = show(firm, "priya"), show(firm, "ethan")
    assert len(rows(seen, UNDER_WAY)) == 2 and seen["counts"][UNDER_WAY] == 2
    assert numbers(rows(theirs, UNDER_WAY)) == ["DEMO-C01-01"] and theirs["counts"][UNDER_WAY] == 1
    page = call(web, "GET", PAGE, token(firm, "ethan"))[1]
    for word in (hidden["id"], hidden["meta"]["key"]):
        assert word in everything(seen) and word not in everything(theirs) and word not in page
    # its topic is in the batch, which Ethan reads: it is there as the batch has it, with no word of a submission
    r = row(firm, OPEN, "DEMO-N02-01", "ethan")
    assert r["ref"].startswith("SbirBatch/") and r["Assigned to"] == "Chloe Campbell"
    assert theirs["counts"][OPEN] == len(rows(theirs, OPEN)) == len(rows(seen, OPEN)) + 1


def test_an_ended_submission_a_person_may_not_see_is_not_counted_with_the_older_ones(firm):
    proposed(firm)
    ref = pref(firm, "DEMO-C01-01")
    filled(firm, ref)
    decide(firm, "ethan", ref, WF, "finish", "withdraw", reason="Our partner cannot take part.")
    apart(firm, ref)
    at(firm, 2027, 6, 1, 9)
    assert show(firm, "daniel")["counts"][EARLIER] == 1 and show(firm, "chloe")["counts"][EARLIER] == 0


def test_a_batch_a_person_may_not_see_leaves_none_of_its_topics_or_their_number(firm, web):
    ref = proposed(firm)
    apart(firm, ref)
    title = read(firm, ref)["title"]
    theirs = show(firm, "ethan")
    page = call(web, "GET", PAGE, token(firm, "ethan"))[1]
    assert not rows(theirs, OPEN) and theirs["counts"][OPEN] == 0 and "DEMO-C01-02" not in page and title not in page
    assert "DEMO-C01-02" in everything(show(firm, "priya"))
    # the submissions they may read are there, with what the submission itself says of the review
    assert row(firm, UNDER_WAY, "DEMO-C01-01", "ethan")["Review"] == f"{submission(firm, 'DEMO-C01-01')['fit'].capitalize()} fit"


def test_a_person_in_none_of_the_sbir_groups_has_no_such_view(firm, web):
    proposed(firm)
    assert not [v for v in firm.views_for(firm.member("jacob")) if v.id == "sbir-month"]
    code, page = call(web, "GET", PAGE, token(firm, "jacob"))
    assert code != 200 and "DEMO-C01" not in page


def test_the_old_address_leads_to_the_view_which_has_no_button_and_writes_nothing(firm, web):
    proposed(firm)
    mine = token(firm, "priya")
    with pytest.raises(urllib.error.HTTPError) as moved:
        urllib.request.build_opener(Stay).open(urllib.request.Request(web + "/pages/sbir/month", headers={"Authorization": f"Bearer {mine}"}))
    assert (moved.value.code, moved.value.headers["Location"]) == (303, PAGE)
    code, page = call(web, "GET", PAGE, mine)
    assert code == 200 and "DEMO-C01-01" in page
    shown = page.split("<main", 1)[1].split("</main>", 1)[0].split("vw", 1)[1]
    assert set(re.findall(r'<form[^>]* action="([^"]*)"', shown)) <= {f"{PAGE}/copy"} and shown.count("<form") <= 1   # (copying the view to a space)
    before = firm.db.events.count({"action": {"$regex": "^(create|update|delete)"}})
    call(web, "GET", PAGE, mine)
    assert firm.db.events.count({"action": {"$regex": "^(create|update|delete)"}}) == before


def test_both_views_and_the_list_of_submissions_lead_to_it(firm, web):
    proposed(firm)
    for path in ("/views/sbir-batches", "/views/sbir-submissions", "/records/SbirPackage?as=list"):
        assert f'href="{PAGE}"' in call(web, "GET", path, token(firm, "ethan"))[1], path


# ------------------------------------------------------------------------------------------------------------ its speed
def test_thirty_more_submissions_and_sixty_more_topics_ask_the_database_nothing_more_and_no_file_is_read(firm, monkeypatch):
    ref = proposed(firm)
    asked, coll = [], type(firm.db.records)
    find, get = coll.find, coll.get
    monkeypatch.setattr(coll, "find", lambda self, *a, **k: asked.append(self.name) or find(self, *a, **k))
    monkeypatch.setattr(coll, "get", lambda self, *a, **k: asked.append(self.name) or get(self, *a, **k))
    monkeypatch.setattr(firm.db, "get_file", lambda *a, **k: pytest.fail("the view opened a file"))

    def reads():
        asked.clear()
        shown = show(firm)
        return shown, {n: asked.count(n) for n in ("runs", "items")}
    _, few = reads()
    pkg = f"SbirPackage/{submission(firm, 'DEMO-C01-01')['id']}"
    doc, run = firm.db.records.c.find_one({"_id": pkg}), firm.db.runs.c.find_one({"record": pkg, "workflow_id": WF})
    item = firm.db.items.c.find_one({"_id": run["item"]})
    for n in range(30):
        firm.db.records.c.insert_one({**doc, "_id": f"SbirPackage/more{n}", "id": f"more{n}", "key": f"SBIR-9{n:02d}", "kn": 900 + n})
        firm.db.runs.c.insert_one({**run, "_id": f"run-more{n}", "id": f"run-more{n}", "record": f"SbirPackage/more{n}", "item": f"item-more{n}"})
        firm.db.items.c.insert_one({**item, "_id": f"item-more{n}", "id": f"item-more{n}", "run_id": f"run-more{n}"})
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[*held, *({**held[-1], "topic_number": f"DEMO-X{n:02d}-01", "submission": None} for n in range(60))])
    shown, many = reads()
    assert len(rows(shown, UNDER_WAY)) == 32 and len(rows(shown, OPEN)) >= 60
    assert all("Nobody has it" not in r["Who has it now"] for r in rows(shown, UNDER_WAY)) and many == few
