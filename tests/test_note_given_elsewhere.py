"""A Note is read by whoever may open what it was given on, and by whoever has the work it was given with, when that is about the same
record. A package returned with one sets the work on its documents going again, and that work carries it (``Engine.hand_note``), as
does the notice of whoever it is given to: told to a reader who may open the package, and to another only that the work is theirs
(``Engine.item_told``), wherever an item is read and whenever it was stored."""
import json
from collections import Counter

import pytest

from conftest import M, item_for, off_the_list, tree_org
from dmstree import decide, doc, folder, open_run, package, pdf, ref, space, take_off_gate
from nova import mcp, views
from nova import views as viewmod
from nova.engine import Engine
from nova.hub import MoveAsks
from nova.web.server import App
from test_by_space import all_of, specification
from test_by_space import space as space_by
from test_web import token

WHY = "The price of the quarry is too high"
STEP = "\u201cWrite the revision and send it for review\u201d"
WHOLE = f"Amara Okafor gave you {STEP}. Note from Amara Okafor: {WHY}"
PLAIN = f"{STEP} is yours to do."
GIVEN = (WHY, "Amara Okafor gave", "from Amara Okafor")                        # the Note, and who gave it, in any of the words for it
PACKAGES = ("DocumentPackage", "Template")


@pytest.fixture
def dms(hub):
    """Noor and Sam write documents; Rana and Amara control them, and are the two who read packages where only they may."""
    tree_org(hub)
    hub.set_roles(M(hub, "rana"), "noor", [*M(hub, "noor")["roles"], "document-author"])
    if hub.role_request("noor"):
        hub.approve_roles(M(hub, "amara"), "noor")
    take_off_gate(hub, "dms-package")
    return hub


def returned(h, where, keeper: str = "noor") -> tuple[str, str]:
    """A package of Rana's in ``where`` with a document of ``keeper``'s, sent for review and returned by Amara with a Note."""
    p = package(h, "Quarry purchase", where, "rana")
    d = ref(doc(h, "rana", "Site plan", ref(folder(h, "rana", "Drawings", p)), ("Site plan.pdf", pdf("plan")), keeper=keeper))
    h.update_record(M(h, "rana"), ref(p), {"status": "review"})
    decide(h, ref(p), "return", note=WHY, workflow="dms-package")
    return ref(p), d


def shut_by_specification(h) -> str:
    """A space whose permission specification lets the controllers alone read a package, and everybody a document."""
    return space_by(h, "Field office", specification(h, "Packages kept close", **dict.fromkeys(PACKAGES, all_of(["document-controller"]))))


def work_on(h, d: str) -> dict:
    return h.engine.item(item_for(h, open_run(h, "dms-document", d), "revise"))


def notice_of(h, d: str, who: str) -> dict:
    row, = h.db.items.find({"kind": "notice", "assignee": who, "run_id": open_run(h, "dms-document", d)["id"]})
    return h.engine.item(row["_id"])


def in_a_view(h, me: dict) -> list[dict]:
    return views.rows_for(h, me, viewmod.widget({"kind": "table", "source": "items", "where": "row.kind != 'hold'"}, 0)[0])[0]


def everywhere(h, who: str, d: str, *items: str) -> dict[str, str]:
    """All that ``who`` is given of their work and of the document ``d``: on the pages, by the API and over MCP."""
    app, me, head = App(h, dev=False), M(h, who), {"authorization": f"Bearer {token(h, who)}"}
    paths = ["/", "/board", "/api/inbox", "/api/inbox?all=1", "/api/queue", f"/records/{d}", f"/records/{d}?tab=work", f"/records/{d}?tab=history",
             *(f"/items/{i}" for i in items)]
    got = {}
    for path in paths:
        st, _, body = app.handle("GET", path, head, b"")
        assert st == 200 or st in (303, 404) and path.startswith("/items/"), (path, st)   # (a step's page is its record's, and not everyone's)
        got[path] = body.decode()
    got["list_inbox"] = json.dumps(mcp.call_tool(h, "core", me, "list_inbox", {}), default=str, ensure_ascii=False)
    for i in items:                                                            # (refused to whoever may not do the step)
        got[f"read_item {i}"] = json.dumps(mcp.call_tool(h, "core", me, "read_item", {"item": i}), default=str, ensure_ascii=False)
        got[f"/api/items/{i}/context"] = app.handle("GET", f"/api/items/{i}/context", head, b"")[2].decode()
    got["a view"] = json.dumps(in_a_view(h, me), default=str, ensure_ascii=False)
    got["how"] = "".join(app._how(f"work item {i}", me) for i in items)
    return got


def found(said: dict[str, str], *words: str) -> dict[str, list[str]]:
    return {way: some for way, x in said.items() if (some := [w for w in words if w in x])}


def test_who_may_open_the_package_is_told_its_note_with_the_work_and_in_the_notice(dms):
    h = dms
    _, d = returned(h, space(h, "Plain"))
    work, told = work_on(h, d), notice_of(h, d, "noor")
    assert (work["assignee"], work["note"], told["title"]) == ("noor", f"Note from Amara Okafor: {WHY}", WHOLE)
    said = everywhere(h, "noor", d, work["id"], told["id"])
    ways = set(found(said, WHY))
    assert {"/", "/board", "/api/inbox", "/api/queue", "list_inbox", "a view", "how", f"/records/{d}", f"/items/{told['id']}",
            f"read_item {work['id']}", f"read_item {told['id']}"} <= ways, ways


def test_where_a_specification_keeps_packages_to_some_the_others_are_told_only_that_the_work_is_theirs(dms):
    h = dms
    p, d = returned(h, shut_by_specification(h))
    assert h.may_know_of(M(h, "noor"), d) and not h.may_know_of(M(h, "noor"), p)
    work, told = work_on(h, d), notice_of(h, d, "noor")
    assert told["title"] == PLAIN                                              # so nobody wrote it down for them either
    for who, theirs in (("noor", (work["id"], told["id"])), ("sam", (work["id"],))):   # whose work it is, and one who may only see it
        said = everywhere(h, who, d, *theirs)
        assert found(said, WHY, "Amara", h.key_of(p), "Quarry purchase") == {}, who
    assert h.engine.item_given(M(h, "rana"), work)["note"].endswith(WHY)       # it is stored, and told to who may open the package
    follows = h.db.events.find_one({"action": {"$regex": "follow"}, "subject": d, "actor": "amara"})
    assert follows is None                                                     # nor is she said to have made them follow it


def test_a_document_taken_out_of_a_private_space_leaves_the_note_of_its_package_there(dms):
    h = dms
    board = h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": "Board papers", "private": True, "people": ["rana", "amara"]})
    p, d = returned(h, board, "rana")
    with pytest.raises(MoveAsks) as asks:
        h.place(M(h, "rana"), d, ref(space(h, "Open plans")))
    h.place(M(h, "rana"), d, asks.value.ask["to"], agreed=asks.value.ask["mark"])
    work = work_on(h, d)
    assert h.may_know_of(M(h, "noor"), d) and h.kept_from(M(h, "noor"), p) and work["note"]
    assert found(everywhere(h, "noor", d, work["id"]), WHY, "Amara", h.key_of(p), "Board papers") == {}
    assert WHY in everywhere(h, "rana", d, work["id"])["/api/queue"]


def test_a_notice_kept_from_before_is_told_as_the_reader_may_know_now(dms, monkeypatch):
    """It said the Note while they might read the package: no more once they may not, and again when they may."""
    h = dms
    p, d = returned(h, space(h, "Plain"))
    work, told = work_on(h, d), notice_of(h, d, "noor")
    mine = f"/items/{told['id']}"
    assert WHOLE in everywhere(h, "noor", d, told["id"])[mine]
    with monkeypatch.context() as now:
        off_the_list(h, now, PACKAGES, "noor")
        assert found(everywhere(h, "noor", d, work["id"], told["id"]), *GIVEN) == {}
        assert h.engine.item_given(M(h, "noor"), told)["title"] == PLAIN
    assert WHOLE in everywhere(h, "noor", d, told["id"])[mine] and h.db.items.get(told["id"])["title"] == WHOLE


@pytest.mark.parametrize("stored, says", [
    ({"title": WHOLE}, PLAIN),
    ({"title": WHOLE, "hands": None}, PLAIN),                                  # as notices were kept before they said they hand work on
    ({"title": f"{STEP} came back to you from Amara Okafor. Note from Amara Okafor: {WHY}"}, f"{STEP} came back to you.")])
def test_a_notice_kept_with_the_note_in_its_words_says_it_to_no_one_who_may_not_open_the_package(dms, stored, says):
    h = dms
    _, d = returned(h, shut_by_specification(h))
    told = notice_of(h, d, "noor")["id"]
    h.db.items.set(told, stored)
    said = everywhere(h, "noor", d, told)
    assert found(said, WHY, "Amara") == {}
    assert h.engine.item_given(M(h, "noor"), h.engine.item(told))["title"] == says
    assert h.engine.item_given(M(h, "amara"), h.engine.item(told))["title"] == stored["title"]


def test_what_was_said_on_the_document_itself_goes_with_its_work_as_ever(dms, monkeypatch):
    """Its own return, and the words of whoever passed the work on: neither was said on the package."""
    h = dms
    _, d = returned(h, space(h, "Plain"))
    off_the_list(h, monkeypatch, PACKAGES, "noor", "sam")
    first = work_on(h, d)
    h.engine.take_over(M(h, "rana"), first["id"], "Noor is away", to="sam")
    passed = notice_of(h, d, "sam")
    assert h.engine.item_given(M(h, "sam"), passed)["title"] == f"{M(h, 'rana')['name']} gave you {STEP}: Noor is away"
    assert h.engine.item_given(M(h, "sam"), work_on(h, d))["note"] == "Noor is away"
    h.update_record(M(h, "sam"), d, {"status": "review", "change_summary": "Drawn again"})
    decide(h, d, "return", note="The scale is missing", workflow="dms-document")
    assert h.engine.item_given(M(h, "sam"), work_on(h, d))["note"] == "Note from Amara Okafor: The scale is missing"


# ------------------------------------------------------------------ on the work's own record
def own_work(h, p: str) -> dict:
    return h.engine.item(open_run(h, "dms-package", p)["item"])


def passed_to(h, p: str, who: str | None) -> dict:
    """The package's own work as it came back with its Note, with ``who`` (None: with nobody, for the group to take)."""
    h.db.items.set(own_work(h, p)["id"], {"assignee": who, "claimed_by": None, "status": "open"})
    return own_work(h, p)


def test_who_is_off_the_list_of_a_type_does_not_read_the_note_on_its_work_unless_they_have_it(dms, monkeypatch):
    """Sam is in the group that may take it, which is not enough; given it, or having taken it, he reads what came with it."""
    h = dms
    p, d = returned(h, space(h, "Plain"), "rana")
    note = f"Note from Amara Okafor: {WHY}"
    work = passed_to(h, p, None)
    off_the_list(h, monkeypatch, PACKAGES, "sam", "noor")
    told, = h.db.items.find({"kind": "notice", "assignee": "rana", "run_id": work["run_id"], "hands": True})
    given = lambda who, item: h.engine.item_given(M(h, who), item)  # noqa: E731
    assert work["note"] == note and "document-author" in M(h, "sam")["roles"]
    for who in ("sam", "noor"):
        assert found(everywhere(h, who, d), *GIVEN) == {} and given(who, work)["note"] == ""
        assert given(who, h.engine.item(told["_id"]))["title"] == "\u201cPrepare the documents and send them for review\u201d is yours to do."
    assert WHY in everywhere(h, "rana", d)["/api/queue"]
    theirs = passed_to(h, p, "sam")
    assert given("sam", theirs)["note"] == note and WHY in everywhere(h, "sam", d)["/api/queue"]
    assert given("noor", theirs)["note"] == "" and found(everywhere(h, "noor", d), *GIVEN) == {}
    passed_to(h, p, None)
    h.db.items.set(work["id"], {"status": "claimed", "claimed_by": "sam"})
    assert given("sam", own_work(h, p))["note"] == note and given("noor", own_work(h, p))["note"] == ""


def test_once_given_back_the_work_and_its_notice_say_no_more_what_came_with_it(dms, monkeypatch):
    h = dms
    p, _ = returned(h, space(h, "Plain"), "rana")
    off_the_list(h, monkeypatch, PACKAGES, "sam")
    work = passed_to(h, p, "sam")
    row, = h.db.items.find({"kind": "notice", "assignee": "rana", "run_id": work["run_id"], "hands": True})
    h.db.items.set(row["_id"], {"assignee": "sam"})
    told = lambda: h.engine.item_given(M(h, "sam"), h.engine.item(row["_id"]))["title"]  # noqa: E731
    assert WHY in told() and "Amara Okafor gave you" in told()
    h.engine.take_over(M(h, "rana"), work["id"], "Rana does it", to="queue")
    assert told() == "\u201cPrepare the documents and send them for review\u201d is yours to do."
    h.db.items.set(work["id"], {"note": work["note"]})                         # were the Note still on it
    assert h.engine.item_given(M(h, "sam"), own_work(h, p))["note"] == ""


# ------------------------------------------------------------------ what a list of them costs
def queries(h, monkeypatch, who: str, way: str) -> Counter:
    """What one list asks of the database, by collection and kind of question."""
    from nova import restrictions
    monkeypatch.setattr(restrictions, "_TTL", float("inf"))   # (read again every couple of seconds of real time: not between two counts)
    app, me, head = App(h, dev=False), M(h, who), {"authorization": f"Bearer {token(h, who)}"}

    def ask():
        if way != "a view":
            assert app.handle("GET", way, head, b"")[0] == 200
            return
        with h.db.reads_once():                                                # as a page of it is made
            in_a_view(h, me)
    ask()
    asked, kind = Counter(), type(h.db.items.c)
    with monkeypatch.context() as m:
        for name in ("find", "aggregate", "count_documents"):
            m.setattr(kind, name, lambda self, *a, _real=getattr(kind, name), _name=name, **k: (asked.update([(self.name, _name)]), _real(self, *a, **k))[1])
        ask()
    return asked


@pytest.mark.parametrize("place, done", [(lambda h: space(h, "Plain"), False), (shut_by_specification, False), (lambda h: space(h, "Plain"), True)],
                         ids=["who may open the packages", "who may not", "work that is done"])
def test_a_list_asks_the_database_no_more_for_each_note(dms, monkeypatch, place, done):
    """Six more items, each with the Note of an answer of its own, on a package of its own, and its notice: what each list asks more often for
    them is what it asks for the same six with nothing asked of what they came with."""
    h, where, grown = dms, place(dms), []
    ways = ("/board",) if done else ("/", "/board", "/api/inbox?all=1", "/api/queue", "a view")
    for n in (2, 6):
        for _ in range(n):
            returned(h, where)
        for r in h.db.items.find({"status": {"$in": ["open", "claimed"]}}) if done else ():   # (their notices too: a list of what is open reads nothing)
            h.db.items.set(r["_id"], {"status": "done"})
        noted = {way: queries(h, monkeypatch, "noor", way) for way in ways}
        with monkeypatch.context() as m:
            m.setattr(Engine, "_came_with", staticmethod(lambda item: (False, False)))
            grown.append((noted, {way: queries(h, monkeypatch, "noor", way) for way in ways}))
    (few, few_bare), (many, many_bare) = grown
    more = {(way, *k): n for way in ways for k in many[way] if (n := many[way][k] - few[way][k] - (many_bare[way][k] - few_bare[way][k])) > 1}
    assert more == {}
