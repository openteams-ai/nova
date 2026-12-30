"""What the track says of a record with a limit on who sees it (#757): that something happened, when and by whom, to everybody who reads the
track, and what happened only to whoever may see the record. On its pages, one event's, a member's, and over the API; the chain of events is
checked by all of them alike. And one event by itself is for whoever reads the track, or for somebody whom something they may open shows
it. In a yard whose documents everybody reads (tests/test_limits.py): Rana and Amara are its policy owners, and Amara is kept out."""
import json
import re

import pytest

from conftest import M, run_on
from dmstree import doc, ref, release_document
from nova import acting
from nova.limits import SEE
from nova.live import live_of
from nova.visibility import Viewer
from test_limits import yard  # noqa: F401 - yard is a fixture
from test_track_subjects import _queries
from test_web import call, server, token  # noqa: F401 - server is a fixture

TITLE, READ = "Zephyr at the top", "I have read and understood this document"
SAID = {"action": Viewer.HAPPENED, "subject": "a limited record", "run_id": None, "cause": None}
WHEN_AND_WHO = ("seq", "at", "actor", "actor_kind", "hash", "prev", "mac", "signature")


def by(h, who: str, what: str, *args, **more):
    with acting.at_a_page(M(h, who)):
        return getattr(h, what)(M(h, who), *args, **more)


def limit(h, at: dict, *people: str) -> None:
    by(h, "sam", "set_limit", at["top"], SEE, people=["sam", *(people or ["rana"])], why="Zephyr is not agreed yet")


class Reader:
    """Somebody at the web server: what an address answers them."""

    def __init__(self, server, h, who: str):   # noqa: F811
        self.server, self.token = server, token(h, who)

    def page(self, path: str) -> tuple[int, str]:
        return call(self.server, "GET", path, self.token)

    def events(self, q: str = "") -> dict[int, dict]:
        code, text = self.page(f"/api/events?limit=2000{q}")
        assert code == 200, text
        return {e["seq"]: e for e in json.loads(text)["events"]}

    def chain(self, seq: int) -> list[dict]:
        return json.loads(self.page(f"/api/events/{seq}/chain")[1])["chain"]


@pytest.fixture
def worked(yard, server):  # noqa: F811
    """The yard, with a document that was worked on, commented on, signed into force and signed by a reader: ``(hub, refs, run, seqs of the
    events about it)``."""
    h, at = yard
    release_document(h, at["top"])
    live_of(h).comment(M(h, "sam"), at["top"], "Zephyr waits for @liam")
    by(h, "rana", "sign_record", at["top"], READ, "Zephyr is in order")
    run = run_on(h, at["top"], "dms-document")
    limit(h, at)
    amara = Viewer(h, M(h, "amara"))
    about = {e["seq"] for e in h.track.list(limit=2000) if amara.limited(e)}
    return h, at, run, about


def names(h, at: dict, run: dict) -> list[str]:
    return ["Zephyr at the top", "Zephyr is", at["top"].partition("/")[2], run["id"], run["item"], re.escape(h.key_of(at["top"])) + r"(?!\d)"]


def told_in(text: str, some: list[str]) -> list[str]:
    return [x for x in some if re.search(x, text)]


def test_two_policy_owners_read_as_many_events_and_only_the_one_on_the_limit_what_they_say(worked, server):  # noqa: F811
    h, at, run, about = worked
    on, off, some = Reader(server, h, "rana"), Reader(server, h, "amara"), names(h, at, run)
    whole, less = on.events(), off.events()
    assert list(whole) == list(less) and len(about) > 10
    kept = {e["seq"]: e for e in h.track.list(limit=2000)}
    assert {"record.created", "gate.decided", "record.signed", "limit.set"} <= {kept[n]["action"] for n in about}
    for n in about & less.keys():
        assert {k: less[n][k] for k in SAID} == SAID and set(less[n]["data"]) == {"hidden"}, kept[n]["action"]
        assert {k: less[n].get(k) for k in WHEN_AND_WHO} == {k: whole[n].get(k) for k in WHEN_AND_WHO}
        assert whole[n]["action"] == kept[n]["action"] and whole[n]["subject"] != "a limited record"
    assert told_in(json.dumps(list(less.values())), some) == [] and set(told_in(json.dumps(list(whole.values())), some)) == set(some)
    # and its pages: as many rows, one event and what caused it, and what each member did
    for path in ("/track", "/track?actor=sam", "/track?actor=amara", "/team/sam", *(f"/track/{n}" for n in sorted(about))):
        mine, theirs = on.page(path), off.page(path)
        assert (mine[0], theirs[0]) == (200, 200) and told_in(theirs[1], some) == [], path
        if path.startswith("/track?") or path == "/track":
            rows = lambda text: re.findall(r'<tr><td><a href="/track/(\d+)">', text)   # noqa: E731
            assert rows(mine[1]) == rows(theirs[1]) and rows(mine[1])
            assert "a limited record" in theirs[1] and "Something happened" in theirs[1] and "a limited record" not in mine[1]
            assert Viewer.LIMITED_WORDS in theirs[1] and f"&quot;{Viewer.LIMITED_WORDS}" not in theirs[1]   # (once: no details that say it again)


def test_the_chain_is_checked_by_both_with_the_same_answer(worked, server):  # noqa: F811
    h, _, _, about = worked
    on, off = Reader(server, h, "rana"), Reader(server, h, "amara")
    good = [{k: v for k, v in json.loads(r.page("/api/track/verify?full=1")[1]).items() if k != "at"} for r in (on, off)]   # (but for when it was asked)
    assert good[0] == good[1] and good[0]["ok"] and good[0]["events"] == h.db.events.count({})
    signed = next(e["seq"] for e in h.track.list(limit=2000) if e["action"] == "record.signed" and e["seq"] in about)
    mine, theirs = on.page(f"/track/{signed}")[1], off.page(f"/track/{signed}")[1]
    assert "signature valid" in mine and "signature valid" in theirs
    assert READ in mine and READ not in theirs


def test_what_happened_is_told_again_once_the_limit_is_lifted(worked, server):  # noqa: F811
    h, at, _, about = worked
    off = Reader(server, h, "amara")
    assert {off.events()[n]["subject"] for n in about} == {"a limited record"}
    by(h, "rana", "lift_limit", at["top"], SEE)
    on, now = Reader(server, h, "rana").events(), off.events()
    assert all(now[n]["action"] == on[n]["action"] and now[n]["subject"] == on[n]["subject"] and now[n]["data"] == on[n]["data"] for n in about)
    assert TITLE in off.page(f"/track/{max(about)}")[1]


def test_a_limit_above_the_record_and_a_person_s_place_on_it_count_alike(yard, server):  # noqa: F811
    h, at = yard
    off = Reader(server, h, "amara")
    made = next(e["seq"] for e in h.track.list(limit=2000) if e["action"] == "record.created" and e["subject"] == at["deep"])
    assert off.events()[made]["subject"] == at["deep"]
    by(h, "sam", "set_limit", at["level 2"], SEE, people=["sam", "rana"], why="Not agreed yet")
    assert off.events()[made]["subject"] == "a limited record"
    by(h, "rana", "set_limit", at["level 2"], SEE, people=["sam", "rana", "amara"], why="Amara too")
    assert off.events()[made]["subject"] == at["deep"]


# ------------------------------------------------------------------------------------------------ nobody finds out by asking
def test_what_is_looked_for_by_its_run_or_by_what_it_is_on_is_not_found(worked, server):  # noqa: F811
    h, at, run, about = worked
    on, off = Reader(server, h, "rana"), Reader(server, h, "amara")
    assert on.events(f"&run={run['id']}") and off.events(f"&run={run['id']}") == off.events("&run=run-none") == {}
    view = Viewer(h, M(h, "amara"))
    assert view.latest(50, subject=at["top"]) == [] != Viewer(h, M(h, "rana")).latest(50, subject=at["top"])
    assert {e["seq"] for e in h.track.list(limit=2000)} >= about   # they are there: it is by what they say that they are not found
    before = min(about) + 1
    assert list(off.events("&actor=sam")) == list(on.events("&actor=sam"))   # who did something is told, so it may be asked for
    assert re.findall(r'href="/track/(\d+)"', off.page(f"/track?before={before}")[1]) == re.findall(r'href="/track/(\d+)"', on.page(f"/track?before={before}")[1])


def test_what_caused_an_event_on_a_limited_record_is_not_said(yard):  # noqa: F811
    h, at = yard
    first = h.track.append(M(h, "sam"), "record.updated", at["deep"], data={"fields": ["title"]})
    then = h.track.append(M(h, "sam"), "record.updated", at["top"], cause=first, data={"fields": ["title"]})
    last = h.track.append(M(h, "sam"), "record.updated", at["deep"], cause=then, data={"fields": ["title"]})
    chain = lambda who, n: [e["seq"] for e in Viewer(h, M(h, who)).chain(n)]   # noqa: E731
    assert chain("amara", last) == [first, then, last]
    limit(h, at)
    assert chain("amara", then) == [then] and chain("amara", last) == [then, last] and chain("rana", last) == [first, then, last]
    assert chain("jo", then) == [] and chain("jo", last) == [last]


ON_IT = {  # an event about the document, by each way that an event says what it is about
    "subject": lambda h, at, run: (at["top"], {}),
    "an address": lambda h, at, run: (f"/records/{at['top']}/edit", {}),
    "ref": lambda h, at, run: ("module:dms", {"ref": at["top"]}),
    "a field": lambda h, at, run: ("module:dms", {"moved_to": at["top"]}),
    "its signature": lambda h, at, run: ("module:dms", {"signed": {"record": at["top"], "meaning": "reviewed"}}),
    "work": lambda h, at, run: (f"item:{run['item']}", {"status": "claimed"}),
    "a run": lambda h, at, run: (f"run:{run['id']}", {}),
    "a stuck run": lambda h, at, run: (run["id"], {}),
    "a file": lambda h, at, run: (f"file:{h.records.read(*at['top'].split('/', 1))['file']['blob']}", {"type": "Document", "size": 4}),
    "a message to it": lambda h, at, run: (f"outbox:{message(h, at['top'], None)}", {"status": "failed"}),
    "a message of its work": lambda h, at, run: (f"outbox:{message(h, 'member:liam', run['id'])}", {"status": "failed"}),
}


def message(h, to: str, run: str | None) -> int:
    n = h.db.next_seq("outbox")
    h.db.outbox.insert({"_id": n, "id": n, "at": "2026-12-08T09:00:00Z", "channel": "fax", "recipient": to, "subject": "Zephyr", "body": "Zephyr", "run_id": run,
                        "sent_by": "sam", "status": "failed", "classes": [h.message_class], "claimed_by": None, "claimed_at": None, "done_at": None, "done_by": None,
                        "note": "", "escalated": 0, "purpose": None, "address": None, "files": []})
    return n


@pytest.mark.parametrize("way", ON_IT)
def test_an_event_is_about_a_record_whichever_way_it_says_so(worked, way):
    h, at, run, _ = worked
    subject, data = ON_IT[way](h, at, run)
    ev = h.track.get(h.track.append(M(h, "sam"), "record.noted", subject, data=data))
    told = Viewer(h, M(h, "amara")).event(ev)
    assert {k: told[k] for k in SAID} == SAID and told["at"] == ev["at"] and told["actor"] == "sam"
    assert Viewer(h, M(h, "rana")).event(ev)["subject"] == subject
    assert Viewer(h, M(h, "amara")).events([ev]) == [told]   # (read ahead, as a page of them is)


def test_a_file_that_a_record_open_to_the_reader_has_too_is_told_of(worked):
    h, at, _, _ = worked
    blob = h.records.read(*at["top"].split("/", 1))["file"]["blob"]
    ev = h.track.get(h.track.append(M(h, "sam"), "file.added", f"file:{blob}", data={"type": "Document", "size": 4}))
    assert Viewer(h, M(h, "amara")).event(ev)["subject"] == "a limited record"
    h.db.db["files.files"].update_one({"_id": blob}, {"$addToSet": {"metadata.records": at["deep"]}})
    assert Viewer(h, M(h, "amara")).event(ev)["subject"] == f"file:{blob}"


@pytest.mark.parametrize("words", [lambda h, at: {"note": f"as {h.key_of(at['top'])} says"}, lambda h, at: {"note": f"as {h.key_of(at['top']).lower()} says"},
                                   lambda h, at: {"rows": [{"on": at["top"], "said": "ready"}]}, lambda h, at: {"note": f"see /records/{at['top']}"}],
                         ids=["its key", "its key in small letters", "a row", "its address"])
def test_an_event_on_something_else_that_names_a_limited_record_says_only_what_it_was_on(yard, words):  # noqa: F811
    h, at = yard
    ev = h.track.get(h.track.append(M(h, "sam"), "record.updated", at["deep"], data=words(h, at)))
    assert Viewer(h, M(h, "amara")).events([ev])[0]["data"] == words(h, at)
    limit(h, at)
    told, whole = (Viewer(h, M(h, who)).events([ev])[0] for who in ("amara", "rana"))
    assert told["subject"] == at["deep"] and told["action"] == "record.updated" and "hidden" in told["data"]
    assert told_in(json.dumps(told), [at["top"].partition("/")[2], h.key_of(at["top"]) + r"(?!\d)", "ready"]) == [] and whole["data"] == words(h, at)


def test_an_event_of_work_that_names_a_limited_record_says_nothing_of_the_work_s_own_words(yard):  # noqa: F811
    h, at = yard
    run = h.engine.runs(record=at["deep"])[0]
    h.db.runs.update({"_id": run["id"]}, {"$set": {"ctx.said": {"about": at["top"]}}})
    ev = h.track.get(h.track.append(M(h, "sam"), "record.updated", at["deep"], run_id=run["id"], data={"note": "Ready"}))
    limit(h, at)
    assert Viewer(h, M(h, "rana")).event(ev)["data"] == {"note": "Ready"}
    told = Viewer(h, M(h, "amara")).event(ev)
    assert told["subject"] == at["deep"] and "hidden" in told["data"] and "note" not in told["data"]


def test_why_work_was_stopped_is_not_said_where_a_limited_record_stopped_it(yard):  # noqa: F811
    h, at = yard
    run = h.engine.runs(record=at["deep"])[0]
    moved = h.track.append(M(h, "sam"), "record.updated", at["top"], data={"fields": ["title"]})
    ev = h.track.get(h.track.append(M(h, "sam"), "run.stopped", at["deep"], run_id=run["id"], cause=moved, data={"reason": "The pack of plans went to review"}))
    limit(h, at)
    assert Viewer(h, M(h, "rana")).event(ev)["data"] == {"reason": "The pack of plans went to review"}
    told = Viewer(h, M(h, "amara")).event(ev)
    assert (told["action"], told["subject"], told["data"]) == ("run.stopped", at["deep"], {})


def test_why_a_call_was_refused_is_kept_from_a_policy_owner_whom_a_limit_leaves_out(yard):  # noqa: F811
    h, at = yard
    ev = h.track.get(h.track.append(M(h, "sam"), "mcp.refused", "mcp:core", data={"tool": "move", "reason": "Zephyr at the top is final"}))
    assert Viewer(h, M(h, "amara")).event(ev)["data"]["reason"] == "Zephyr at the top is final"
    limit(h, at)
    assert "Zephyr" not in json.dumps(Viewer(h, M(h, "amara")).event(ev)) and Viewer(h, M(h, "sam")).event(ev)["data"]["reason"] == "Zephyr at the top is final"


def test_the_lists_beside_the_track_name_no_limited_record(yard, server):  # noqa: F811
    """Emergency access that nobody reviewed in full, in the access report, and what was approved alone, beside a policy owner's work."""
    h, at = yard
    h.track.append(M(h, "sam"), "access.unreviewed", at["top"], data={"subject": at["top"], "told": ["rana"]})
    h.track.append(M(h, "rana"), "record.moved", at["top"], data={"alone": "owner", "alone_reason": "Zephyr was needed", "version": 1}, signed={"meaning": "approved"})
    limit(h, at)
    on, off = Reader(server, h, "rana"), Reader(server, h, "amara")
    for path, heading in (("/access", "Emergency access nobody could review"), ("/", "Approved alone by the owner")):
        mine, theirs = on.page(path)[1], off.page(path)[1]
        part = lambda text: text.split(heading, 1)[1].split("</table>", 1)[0]   # noqa: E731
        assert "a limited record" in part(theirs) and "a limited record" not in part(mine), path
        assert told_in(part(theirs), ["Zephyr", "Document", h.key_of(at["top"])]) == [], path


# ------------------------------------------------------------------------------------------------ one event, by its number
def test_one_event_is_for_whoever_reads_the_track_and_for_whom_something_they_may_open_shows_it(yard, server):  # noqa: F811
    h, at = yard
    asked = h.track.append(M(h, "rana"), "module.removal_asked", "module:dms", data={"reason": "The yard closes in May"})
    added = h.track.append(M(h, "rana"), "member.added", "member:liam", data={"name": "Liam"})
    changed = h.track.append(M(h, "rana"), "organization.changed", "organization:main", cause=asked, data={"name": "The yard"})
    mine = h.track.append(M(h, "jo"), "record.viewed", at["deep"])
    edited = h.track.append(M(h, "jo"), "record.updated", at["deep"], cause=asked, data={"fields": ["title"]})
    jo, liam, rana = (Reader(server, h, who) for who in ("jo", "liam", "rana"))
    none = [jo.page(f"{path}".replace("N", "99999999")) for path in ("/track/N", "/api/events/N/chain")]
    assert [code for code, _ in none] == [404, 404]
    for seq in (asked, added, changed, mine):   # (who opened what is told to a policy owner alone)
        got = [jo.page(path.replace("N", str(seq))) for path in ("/track/N", "/api/events/N/chain")]
        # (only where the number is said back: a record's id, drawn at random, can hold the same digits)
        assert [(code, text.replace(f"no event {seq}", "no event 99999999")) for code, text in got] == none, seq
        assert rana.page(f"/track/{seq}")[0] == 200
    assert not {asked, added, changed, mine} & jo.events().keys() and {asked, added, changed, mine} <= rana.events().keys()
    assert "The yard closes" in rana.page(f"/track/{edited}")[1] and [e["seq"] for e in rana.chain(edited)] == [asked, edited]
    code, page = jo.page(f"/track/{edited}")   # what they did themselves, and nothing of what caused it
    assert code == 200 and [e["seq"] for e in jo.chain(edited)] == [edited] and f"/track/{asked}" not in page and "closes" not in page
    assert liam.page(f"/track/{added}")[0] == 200 and added in liam.events()   # it is about their own account


def test_a_member_s_page_and_the_signatures_of_a_record_link_to_events_that_open(yard, server):  # noqa: F811
    h, at = yard
    release_document(h, at["top"])
    by(h, "rana", "sign_record", at["top"], READ)
    live_of(h).comment(M(h, "jo"), at["top"], "Is this the right one?")
    own = h.track.append(M(h, "jo"), "settings.changed", "organization:main", data={"theme": "dark"})   # on nothing that a page of its own shows
    links = {}
    for who, path in (("jo", "/team/jo"), ("sam", "/team/sam"), ("jo", f"/records/{at['top']}?tab=signatures")):
        reader = Reader(server, h, who)
        code, page = reader.page(path)
        links[path] = sorted(set(re.findall(r'href="(/track/\d+)"', page)))
        assert code == 200 and links[path], path
        assert [x for x in links[path] if reader.page(x)[0] != 200] == [], path
    assert f"/track/{own}" in links["/team/jo"]
    limit(h, at)
    jo = Reader(server, h, "jo")
    assert {jo.page(x)[0] for x in links[f"/records/{at['top']}?tab=signatures"]} == {404}


def test_whoever_administers_the_members_reads_what_one_did_and_what_was_done_to_their_account(yard):  # noqa: F811
    h, at = yard
    added = h.track.get(h.track.append(M(h, "rana"), "member.added", "member:liam", data={"name": "Liam"}))
    did = h.track.get(h.track.append(M(h, "sam"), "module.removal_asked", "module:dms", data={"reason": "The yard closes in May"}))
    nova = h.track.get(h.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "module.checked", "module:dms"))
    told = lambda: [e["seq"] for e in Viewer(h, M(h, "jo")).events([added, did, nova])]   # noqa: E731
    assert told() == []
    h.authz.write([("organization:main", "member_admin", "member:jo")])
    assert told() == [added["seq"], did["seq"]]


def test_an_event_on_a_record_is_for_whom_the_record_is_open_to(yard):  # noqa: F811
    h, at = yard
    nova = {"id": "hub", "kind": "automation", "name": "Nova"}
    blob = h.add_file(M(h, "sam"), "Document", b"Zephyr", "Zephyr.txt", "text/plain")["blob"]
    made = [h.track.get(h.track.append(nova, "record.updated", at["top"])), h.track.get(h.track.append(nova, "module.noted", "module:dms", data={"ref": at["top"]}))]
    loose = h.track.get(h.track.append(nova, "file.added", f"file:{blob}", data={"type": "Document"}))
    told = lambda: [e["seq"] for e in Viewer(h, M(h, "jo")).events([*made, loose])]   # noqa: E731
    assert told() == [e["seq"] for e in made]
    h.db.db["files.files"].update_one({"_id": blob}, {"$addToSet": {"metadata.records": at["top"]}})
    assert loose["seq"] in told()
    limit(h, at)
    assert told() == []


def test_an_event_on_a_piece_of_work_is_for_whom_the_work_is_open_to(yard):  # noqa: F811
    h, at = yard
    live_of(h).comment(M(h, "sam"), at["top"], "@liam is this the right one?")
    notice = next(i["id"] for i in h.engine.inbox(M(h, "liam")) if i["kind"] == "notice" and TITLE in i["title"])
    ev = h.track.get(h.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "item.noted", f"item:{notice}"))
    assert {who for who in ("jo", "liam") if Viewer(h, M(h, who)).events([ev])} == {"liam"}


def test_a_signature_given_in_work_about_a_limited_record_is_listed_without_a_link(yard, server):  # noqa: F811
    """It is on the Signatures tab of the record that was signed, for whom that is open to; its event is of the other's work."""
    h, at = yard
    run = run_on(h, at["top"], "dms-document")
    seq = h.track.append(M(h, "rana"), "gate.decided", at["deep"], run_id=run["id"], data={"step": "decide", "outcome": "approve"},
                         signed={"record": at["deep"], "meaning": "Read and approved", "outcome": "approve", "run": run["id"], "version": 1, "record_sha256": "0" * 64})
    jo, path = Reader(server, h, "jo"), f"/records/{at['deep']}?tab=signatures"
    assert f'<a href="/track/{seq}">' in jo.page(path)[1] and jo.page(f"/track/{seq}")[0] == 200
    limit(h, at)
    page = jo.page(path)[1]
    assert "Read and approved" in page and f"#{seq}<" in page and f"/track/{seq}" not in page and jo.page(f"/track/{seq}")[0] == 404


def test_a_page_of_events_about_limited_records_asks_the_database_no_more_the_longer_it_is(yard, monkeypatch):  # noqa: F811
    h, at = yard
    some = [ref(doc(h, "sam", f"Zephyr plan {n}", at["space"])) for n in range(12)]
    seqs = [h.track.append(M(h, "sam"), "record.updated", r, data={"note": f"as {h.key_of(r)} says"}) for r in some]
    for r in some:
        by(h, "sam", "set_limit", r, SEE, people=["sam"], why="Not agreed yet")
    evs = [h.track.get(n) for n in seqs]

    def ask(some: list[dict]) -> None:
        with h.db.reads_once():
            assert {e["subject"] for e in Viewer(h, M(h, "amara")).events(some)} == {"a limited record"}
    few, many = _queries(h, monkeypatch, lambda: ask(evs[:2])), _queries(h, monkeypatch, lambda: ask(evs))
    assert many.total() <= few.total(), {k: (few[k], n) for k, n in many.items() if n > few[k]}
