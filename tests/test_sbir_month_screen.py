"""The page "SBIR topics and submissions" (/pages/sbir/month, modules/sbir/lib/month.py): the open topics and the submissions by closing date,
for the person looking. Every test says what day it is (``engine._now``): none reads a clock."""

import html
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from conftest import private
from nova.hub import Invalid
from test_sbir import (WF, batches, decide, filled, firm, opened, pref, proposed, read, ref_of, released_for_the_agency,  # noqa: F401
                       reviewed, run_of, started, submission, submissions, submitted_to_the_agency, to_management, web)
from test_web import call, token

PAGE = "/pages/sbir/month"
NOTHING = "There is nothing here yet, or nothing you may see. Topics come with each month's batch."


def show(h, who="priya"):
    return h.pack.pages["sbir.month"]["show"](h, h.member(who), {})


def rows(shown, title) -> list[dict]:
    """The rows of the section with this title (none, when the page has no such section)."""
    return next((s["rows"] for s in shown.get("sections") or [] if s["title"] == title), [])


def row(h, title, start, who="priya") -> dict:
    (one,) = [r for r in rows(show(h, who), title) if start in r["text"]]
    return one


def tags(r) -> list[str]:
    return [t["text"] for t in r.get("tags") or []]


def numbers(found) -> list[str]:
    return [re.search(r"DEMO-\w+-\d+", r["text"]).group(0) for r in found]


def everything(shown) -> str:
    """All the words of the page."""
    return repr(shown)


def store(h, ref, **data):
    """Data of a record written past the hub: what a test needs a record to hold, not how it came to."""
    h.db.records.c.update_one({"_id": ref}, {"$set": {f"data.{k}": v for k, v in data.items()}})


def at(h, *when):
    h.engine._now = datetime(*when)


def month(h):
    return h._lib.month


# ----------------------------------------------------------------------------------------------------------- the topics
def test_with_no_batch_the_page_says_there_is_nothing_yet_and_offers_no_empty_lists(firm, web):
    assert show(firm) == {"lines": [NOTHING]}
    code, page = call(web, "GET", PAGE, token(firm, "priya"))
    assert code == 200 and html.escape(NOTHING) in page


def test_the_open_topics_are_sorted_by_closing_date_with_the_days_left_whatever_their_order_in_the_batch(firm):
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=sorted(held, key=lambda t: t["close_date"], reverse=True))
    at(firm, 2026, 12, 20, 9)
    found = rows(show(firm), "Open topics")
    want = sorted((t["close_date"], t["topic_number"]) for t in held)
    assert numbers(found) == [n for _, n in want] and len({d for d, _ in want}) > 2
    for (day, _), r in zip(want, found):
        assert r["detail"].startswith(f"Closes {day}, {(date.fromisoformat(day) - date(2026, 12, 20)).days} days left · ")
        assert r["ref"] == ref


def test_a_topic_with_no_closing_date_says_so_and_comes_last(firm):
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**held[0], "close_date": None}, *held[1:]])
    last = rows(show(firm), "Open topics")[-1]
    assert numbers([last]) == [held[0]["topic_number"]] and last["detail"].startswith("No closing date given · ")


def test_a_topic_collected_as_both_reads_as_both_programs_and_both_phases(firm):
    ref = opened(firm)
    topics = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**topics[0], "agency": "NSF", "program": "BOTH", "phase": "BOTH"}, *topics[1:]])
    assert " · NSF SBIR and STTR Phase I and II · " in row(firm, "Open topics", topics[0]["topic_number"])["detail"]


@pytest.mark.parametrize("days, said", [(-2, "Closed 2026-12-24, 2 days ago"), (-1, "Closed 2026-12-25, 1 day ago"), (0, "Closes 2026-12-26, today"),
                                        (1, "Closes 2026-12-27, tomorrow"), (2, "Closes 2026-12-28, 2 days left")])
def test_when_a_topic_closes_is_said_with_the_days_left(firm, days, said):
    today = date(2026, 12, 26)
    assert month(firm).closes(today + timedelta(days=days), today) == said


def test_the_days_are_the_organization_s_not_the_server_s(firm):
    """10 p.m. on 25 December in Toronto is already the 26th in UTC: a topic that closes on the 25th is still open there."""
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**held[0], "close_date": "2026-12-25"}])
    firm.engine._now = datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc)
    shown = show(firm)
    assert shown["lines"][0].startswith("Today is 2026-12-25. ")
    assert [r["detail"].split(" · ")[0] for r in rows(shown, "Open topics")] == ["Closes 2026-12-25, today"] and not rows(shown, "Closed topics")
    firm.engine._now = datetime(2026, 12, 26, 5, 1, tzinfo=timezone.utc)       # a minute past midnight there
    shown = show(firm)
    assert not rows(shown, "Open topics") and [r["detail"] for r in rows(shown, "Closed topics")] == ["1 topic closed, the last on 2026-12-25"]


def test_closed_topics_are_one_line_for_each_batch_and_never_among_the_open_ones(firm):
    ref = opened(firm)
    held = read(firm, ref)["topics"]
    first = min(t["close_date"] for t in held)
    gone = [t for t in held if t["close_date"] == first]
    firm.engine._now = datetime.fromisoformat(first) + timedelta(days=1, hours=9)
    shown = show(firm)
    (line,) = rows(shown, "Closed topics")
    assert line["ref"] == ref and line["detail"] == f"{len(gone)} topics closed, the last on {first}"
    assert set(numbers(rows(shown, "Open topics"))) == {t["topic_number"] for t in held} - {t["topic_number"] for t in gone}


# ----------------------------------------------------------------------------------------------------------- the review
@pytest.mark.parametrize("held, said, tone", [
    ({"fit": "strong", "pursue": True}, "Strong fit, recommended", "done"), ({"fit": "possible", "pursue": True}, "Possible fit, recommended", "active"),
    ({"fit": "possible", "pursue": False}, "Possible fit, not recommended", "waiting"), ({"fit": "weak", "pursue": False}, "Weak fit, not recommended", "waiting"),
    ({"fit": "weak"}, "Weak fit", "waiting")])
def test_each_result_of_the_review_is_said_in_the_words_of_the_batch_s_table(firm, held, said, tone):
    assert month(firm).review_of(held, {"topics": [held]}, "under-review") == (said, tone)


def test_a_batch_whose_topics_are_not_read_yet_says_so_and_not_that_it_has_none(firm):
    ref = started(firm)
    (batch,) = rows(show(firm), "Batches being reviewed")
    assert batch["ref"] == ref and batch["detail"].startswith("Topics not read yet · ")


def test_a_topic_nobody_has_reviewed_says_so_until_the_lead_keeps_the_review(firm):
    ref = reviewed(firm)                                             # the analyst's draft waits for the lead: no person has kept it
    shown = show(firm)
    found = rows(shown, "Open topics")
    assert {tuple(tags(r)) for r in found} == {("Not reviewed yet",)} and f"{len(found)} not reviewed yet" in shown["lines"][0]
    (batch,) = rows(shown, "Batches being reviewed")
    assert batch["ref"] == ref and tags(batch) == ["Deciding on the draft"] and batch["detail"] == f"{len(found)} topics · With Priya Singh"
    decide(firm, "priya", ref, "sbir-batch", "look", "keep")
    shown, held = show(firm), {t["topic_number"]: t for t in read(firm, ref)["topics"]}
    assert "not reviewed yet" not in shown["lines"][0] and tags(rows(shown, "Batches being reviewed")[0]) == ["Assigning topics"]
    for r in rows(shown, "Open topics"):
        t = held[numbers([r])[0]]
        assert tags(r) == [f"{t['fit'].capitalize()} fit, {'recommended' if t['pursue'] else 'not recommended'}"]
        assert r["lines"][0].rstrip("…") in " ".join(t["reason"].split()) and " · Not assigned yet · " in r["detail"]


def test_a_dropped_review_and_a_topic_left_out_of_one_are_told_apart_from_one_still_to_come(firm):
    ref = reviewed(firm)
    decide(firm, "priya", ref, "sbir-batch", "look", "drop")
    assert {tuple(tags(r)) for r in rows(show(firm), "Open topics")} == {("No review was kept",)}
    held = read(firm, ref)["topics"]
    store(firm, ref, topics=[{**held[0], "fit": "strong", "pursue": True}, *held[1:]])
    assert tags(row(firm, "Open topics", held[1]["topic_number"])) == ["Not in the review"]


def test_a_topic_the_lead_assigned_to_nobody_says_so_once_the_batch_is_accepted(firm):
    proposed(firm)
    assert " · Nobody was assigned · " in row(firm, "Open topics", "DEMO-C01-02")["detail"]


# ------------------------------------------------------------------------------------------------------ the submissions
def test_a_submission_says_its_stage_who_has_it_and_when_it_closes_at_each_step(firm):
    proposed(firm)
    ref, closes = pref(firm, "DEMO-C01-01"), submission(firm, "DEMO-C01-01")["close_date"]
    left = f"Closes {closes}, {(date.fromisoformat(closes) - firm.engine._now.date()).days} days left · "
    shown = show(firm)
    topics = {t["topic_number"]: t for t in read(firm, ref_of("SbirBatch", batches(firm)[0]))["topics"]}
    said = f"{topics['DEMO-C01-01']['fit'].capitalize()} fit, recommended"
    under_way = rows(shown, "Submissions under way")
    assert [r["ref"] for r in under_way] == [f"SbirPackage/{p['id']}" for p in sorted(submissions(firm), key=lambda p: p["close_date"])]
    assert not {"DEMO-C01-01", "DEMO-N02-01"} & set(numbers(rows(shown, "Open topics")))              # each topic is on the page once
    filled(firm, ref)
    r = row(firm, "Submissions under way", "DEMO-C01-01")
    assert r["text"].startswith(f"{submission(firm, 'DEMO-C01-01')['meta']['key']} DEMO-C01-01 ")
    assert tags(r) == ["With the SME"] and r["detail"] == f"{left}With Ethan Bouchard · {said}" and r["lines"] == []
    to_management(firm, "DEMO-C01-01")
    r = row(firm, "Submissions under way", "DEMO-C01-01")
    assert tags(r) == ["Management review"] and r["detail"] == f"{left}With Daniel MacDonald · Ethan Bouchard answers for it · {said}"
    released_for_the_agency(firm, ref)
    r = row(firm, "Submissions under way", "DEMO-C01-01")
    assert tags(r) == ["Released, to submit"] and f"{left}With Priya Singh · " in r["detail"]
    submitted_to_the_agency(firm, ref)
    shown = show(firm)
    (away,) = rows(shown, "With the agency")
    assert away["ref"] == ref and away["detail"] == f"Submitted {read(firm, ref)['submitted_on']} · With Priya Singh, to write down the agency's answer"
    assert numbers(rows(shown, "Submissions under way")) == ["DEMO-N02-01"] and "DEMO-C01-01" not in numbers(rows(shown, "Open topics"))
    decide(firm, "priya", ref, WF, "answer", "accept")
    shown = show(firm)
    (over,) = rows(shown, "Ended")
    assert over["tags"] == [{"text": "Selected for award", "tone": "done"}] and not rows(shown, "With the agency")


def test_work_an_agent_has_or_a_group_waits_for_or_nova_does_is_said_as_that(firm, monkeypatch):
    """The open work of a submission in each hand it can be in: by name for a person or an agent, else the group, else Nova or nobody."""
    m, run = month(firm), {"status": "running", "steps": {}}
    has = lambda **item: m.Words(firm).holder(run, {"status": "open", "kind": "task", **item})       # noqa: E731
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
    assert m.Words(firm).holder({"status": "completed", "steps": {}}, None) == "Nobody has it: no work is open on it"
    assert m.Words(firm).holder({"status": "running", "steps": {"fill": {"state": "failed"}}}, None).startswith("Stuck: ")


def test_a_submission_is_late_when_its_step_is_past_due_and_when_its_topic_closed_before_it_was_submitted(firm):
    proposed(firm)
    ref = pref(firm, "DEMO-C01-01")
    filled(firm, ref)
    due = datetime.fromisoformat(firm.db.items.get(run_of(firm, ref, WF)["item"])["due_at"].replace("Z", "+00:00"))
    on = due.astimezone(ZoneInfo("America/Toronto")).date()
    firm.engine._now = due - timedelta(minutes=1)
    assert tags(row(firm, "Submissions under way", "DEMO-C01-01")) == ["With the SME"] and ", 1 late" not in show(firm)["lines"][0]
    firm.engine._now = due + timedelta(days=2)
    r = row(firm, "Submissions under way", "DEMO-C01-01")
    assert tags(r) == ["Late", "With the SME"] and r["lines"] == [f"This step was due {on}, 2 days ago."]
    closes = date.fromisoformat(submission(firm, "DEMO-C01-01")["close_date"])
    firm.db.items.c.update_one({"_id": run_of(firm, ref, WF)["item"]}, {"$set": {"due_at": None}})
    firm.engine._now = datetime(closes.year, closes.month, closes.day, 23, 0)                                          # the last day is not late
    assert tags(row(firm, "Submissions under way", "DEMO-C01-01")) == ["With the SME"]
    firm.engine._now += timedelta(hours=2)
    r = row(firm, "Submissions under way", "DEMO-C01-01")
    assert tags(r) == ["Late", "With the SME"] and r["lines"] == ["Its topic closed before it was submitted."]
    assert r["detail"].startswith(f"Closed {closes}, 1 day ago · With Ethan Bouchard")


def test_a_withdrawn_submission_says_why_in_grey_and_leaves_the_page_a_month_after_its_topic_closed(firm):
    proposed(firm)
    ref = pref(firm, "DEMO-C01-01")
    filled(firm, ref)
    decide(firm, "ethan", ref, WF, "finish", "withdraw", reason="Our partner cannot take part.")
    (over,) = rows(show(firm), "Ended")
    assert over["tags"] == [{"text": "Withdrawn", "tone": "waiting"}] and over["lines"] == ["Why: Our partner cannot take part."]
    closes = date.fromisoformat(submission(firm, "DEMO-C01-01")["close_date"])
    firm.engine._now = datetime(closes.year, closes.month, closes.day, 9) + timedelta(days=30)
    assert len(rows(show(firm), "Ended")) == 1
    firm.engine._now += timedelta(days=1)
    ended = next(s for s in show(firm)["sections"] if s["title"] == "Ended")
    assert ended["rows"] == [] and ended["lines"] == ["1 more ended earlier: see the list of submissions."]


# -------------------------------------------------------------------------------------------------------- who sees what
def apart(h, *refs):
    """The records moved to another private space, which only Daniel is in."""
    home = private(h, h.create_record(h.member("priya"), "Space", {**h.space_defaults("Space"), "name": "Management only"}), ["daniel", "priya"])
    for ref in refs:
        h.place(h.member("priya"), ref, f"Space/{home['id']}", agreed=True)   # (what it asks first: tests/test_move_space.py)


def test_a_submission_a_person_may_not_see_is_not_on_their_page_nor_in_a_count(firm, web):
    proposed(firm)
    hidden = submission(firm, "DEMO-N02-01")
    apart(firm, f"SbirPackage/{hidden['id']}")
    seen, theirs = show(firm, "priya"), show(firm, "ethan")
    assert len(rows(seen, "Submissions under way")) == 2 and "2 submissions under way" in seen["lines"][0]
    assert numbers(rows(theirs, "Submissions under way")) == ["DEMO-C01-01"] and "1 submission under way" in theirs["lines"][0]
    page = call(web, "GET", PAGE, token(firm, "ethan"))[1]
    for word in (hidden["id"], hidden["meta"]["key"]):
        assert word in everything(seen) and word not in everything(theirs) and word not in page
    # its topic is in the batch, which Ethan reads: it is there as the batch has it, with no word of a submission
    r = row(firm, "Open topics", "DEMO-N02-01", "ethan")
    assert r["ref"].startswith("SbirBatch/") and "Assigned to Chloe Campbell" in r["detail"]
    assert len(rows(theirs, "Open topics")) == len(rows(seen, "Open topics")) + 1


def test_an_ended_submission_a_person_may_not_see_is_not_counted_with_the_older_ones(firm):
    proposed(firm)
    ref = pref(firm, "DEMO-C01-01")
    filled(firm, ref)
    decide(firm, "ethan", ref, WF, "finish", "withdraw", reason="Our partner cannot take part.")
    apart(firm, ref)
    at(firm, 2027, 6, 1, 9)
    assert "1 more ended earlier" in everything(show(firm, "daniel")) and "ended earlier" not in everything(show(firm, "chloe"))


def test_a_batch_a_person_may_not_see_leaves_none_of_its_topics_or_their_number(firm, web):
    ref = proposed(firm)
    apart(firm, ref)
    title = read(firm, ref)["title"]
    theirs = show(firm, "ethan")
    page = call(web, "GET", PAGE, token(firm, "ethan"))[1]
    assert not rows(theirs, "Open topics") and "0 more open topics" in theirs["lines"][0] and "DEMO-C01-02" not in page and title not in page
    assert "DEMO-C01-02" in everything(show(firm, "priya"))
    # the submissions they may read are there, with what the submission itself says of the review
    r = row(firm, "Submissions under way", "DEMO-C01-01", "ethan")
    assert r["detail"].endswith(f"{submission(firm, 'DEMO-C01-01')['fit'].capitalize()} fit")


def test_a_person_outside_the_sbir_space_is_told_what_a_person_of_an_empty_organization_is(firm):
    proposed(firm)
    assert show(firm, "jacob") == {"lines": [NOTHING]}


def test_the_page_is_for_people_and_has_no_button_that_changes_anything(firm, web):
    proposed(firm)
    spec = firm.pack.pages["sbir.month"]
    assert spec["may"](firm, firm.member("ethan")) and not spec["may"](firm, firm.member("sbir-analyst"))
    assert call(web, "GET", PAGE, token(firm, "sbir-analyst"))[0] == 403
    with pytest.raises(Invalid):
        spec["act"](firm, firm.member("priya"), "anything", {})
    mine = token(firm, "priya")
    before = firm.db.events.count({})
    code, page = call(web, "GET", PAGE, mine)
    body = page.split('class="mp-section"', 1)[1].split("</main>", 1)[0]
    assert code == 200 and "DEMO-C01-01" in body and "<form" not in body and firm.db.events.count({}) == before


def test_both_views_and_the_list_of_submissions_lead_to_the_page(firm, web):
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
    monkeypatch.setattr(firm.db, "get_file", lambda *a, **k: pytest.fail("the page opened a file"))

    def reads():
        asked.clear()
        shown = show(firm)
        return shown, {n: asked.count(n) for n in ("runs", "items")}
    _, few = reads()
    assert few == {"runs": 4, "items": 1}   # which are finished is one more reading, and the versions their runs began on two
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
    assert len(rows(shown, "Submissions under way")) == 32 and len(rows(shown, "Open topics")) >= 60
    assert all("Nobody has it" not in r["detail"] for r in rows(shown, "Submissions under way")) and many == few
