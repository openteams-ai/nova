"""A notice, a list of work, a list of runs and a view over work are written for whoever reads them, as they read them (``nova/notices.py``,
``Engine.item_told``): a step is named to whoever may see it, a record to whoever may open it, by the name it has then. On a visit's work whose
weighing reads the service records: the technicians (amara, liam) read those; the front desk (jo) and the manager (rana) do not."""
import functools
import json
import re

import pytest

from conftest import M, notices_told, off_the_list
from nova import mcp, notices
from nova import views as viewmod
from nova.notices import RECORD, UNREAD
from nova.visibility import HIDDEN_STEP
from nova.web.server import App
from test_limits import groups
from test_wait_told import TITLE, answer, stopped, text  # noqa: F401 - stopped is a fixture
from test_web import token
from test_work_of_a_kind_not_read import lists, package_work  # noqa: F401 - package_work is a fixture

WHY = "the scale is out"
DESK, TECHNICIAN = "workshop-front-desk", "workshop-technician"
CHECK = "Check it"


def tell(hub, run, says, who="jo", step=None, **more) -> str:
    """A notice of the run to ``who``."""
    at = next((s for s in hub.workflow_of(run)[0].steps if s.id == step), None)
    return hub.engine._notice(run, at, says, assignee=who, **more)


def reads(hub, who, notice) -> dict:
    """The notice as ``who`` reads it."""
    return hub.engine.item_told(M(hub, who), hub.engine.item(notice))


def swap(hub) -> None:
    """Jo reads the service records from now on, and liam doesn't."""
    groups(hub, "jo", *hub.member("jo")["roles"], TECHNICIAN)
    groups(hub, "liam", DESK)


# ------------------------------------------------------------------------------------------------ what names a step
STEPS = {
    "a step": (lambda: [notices.step("weigh"), " waits"], f"{TITLE} waits", "A step you may not see waits"),
    "a part of a step": (lambda: ["Done: ", notices.step("weigh", "Weigh it: the red crate")], "Done: Weigh it: the red crate", f"Done: {HIDDEN_STEP}"),
    "several steps": (lambda: [notices.steps(["look", "weigh", "check"])], f"Look; {TITLE}; {CHECK}", f"Look; {HIDDEN_STEP}"),
    "words about a step": (lambda: notices.when(f"it failed: {WHY}", "it failed", step="weigh"), f"it failed: {WHY}", "it failed"),
    "work at a step": (lambda: ["Yours: ", *notices.work({"step_id": "weigh", "step_title": TITLE})], f"Yours: {TITLE}", f"Yours: {HIDDEN_STEP}"),
}


@pytest.mark.parametrize("kind", STEPS)
def test_a_step_is_named_to_who_may_see_it_as_they_read_it(stopped, kind):  # noqa: F811
    hub, run = stopped
    says, whole, less = STEPS[kind]
    told = tell(hub, run, says(), said={"summary": says()})
    assert hub.db.items.get(told)["title"] == UNREAD      # what is kept is no sentence
    words = lambda who: [(row["title"], row["output"]["summary"]) for row in [reads(hub, who, told)]]  # noqa: E731
    assert words("liam") == [(whole, whole)] and words("jo") == words("rana") == [(less, less)]
    assert hub.engine.item_told(None, hub.engine.item(told))["title"] == whole   # Nova itself
    swap(hub)
    assert words("jo") == [(whole, whole)] and words("liam") == [(less, less)]


# ------------------------------------------------------------------------------------------------ what names a record
def about(hub, p) -> dict:
    """What a notice may say of the record ``p``: ``{kind: (pieces, the words of who may open it, of anybody else)}``."""
    k = hub.key_of(p)
    return {"its key": ([notices.key(p), " was moved"], f"{k} was moved", "A record you may not open was moved"),
            "its title": (["Look at ", notices.named(p)], "Look at Quarry purchase", f"Look at {RECORD}"),
            "words about it": (notices.when("It costs 4", "It changed", opens=[p]), "It costs 4", "It changed"),
            "several": ([notices.records([p], [" (yours)"])], f"{k} (yours)", "1 that you cannot open")}


@pytest.mark.parametrize("kind", ("its key", "its title", "words about it", "several"))
def test_a_record_is_named_to_who_may_open_it_as_they_read_it(package_work, monkeypatch, kind):  # noqa: F811
    hub, p, item = package_work
    says, whole, less = about(hub, p)[kind]
    told = tell(hub, hub.engine.run(hub.engine.item(item)["run_id"]), says, "noor", about=p)
    hub.db.items.set(told, {"given": p})                  # as one that says a record was given to them has it
    assert (reads(hub, "noor", told)["title"], reads(hub, "noor", told)["output"]) == (whole, {"about": p})
    with monkeypatch.context() as m:
        off_the_list(hub, m, ("DocumentPackage",), "noor")
        assert (reads(hub, "noor", told)["title"], reads(hub, "noor", told)["output"]) == (less, None)   # nor by its address
        assert "given" not in reads(hub, "noor", told) and reads(hub, "sam", told)["title"] == whole
    assert reads(hub, "noor", told)["title"] == whole     # and again once they may


def test_a_record_and_a_person_have_the_name_they_have_now(package_work):  # noqa: F811
    hub, p, item = package_work
    told = tell(hub, hub.engine.run(hub.engine.item(item)["run_id"]), [notices.who(M(hub, "sam")), " gave you ", notices.named(p)], "noor")
    was = hub.member("sam")["name"]
    assert reads(hub, "noor", told)["title"] == f"{was} gave you Quarry purchase"
    hub.update_record(M(hub, "rana"), p, {"title": "Quarry sale"})
    hub.db.members.set("sam", {"name": "Sam Martin"})
    assert reads(hub, "noor", told)["title"] == "Sam Martin gave you Quarry sale"


# ------------------------------------------------------------------------------------------------ the notices Nova makes
def overdue(hub, run) -> None:
    hub.db.items.set(run["item"], {"due_at": "2026-01-01T00:00:00+00:00", "status": "open", "step_id": "check", "step_title": CHECK, "waiting": None})
    hub.engine.tick()


def handed(hub, run) -> None:
    step = next(s for s in hub.workflow_of(run)[0].steps if s.id == "check")
    hub.engine.told_of_work(run, step, "jo", ["\u201c", notices.step("check"), "\u201d is yours to do."])


MADE = {"a step failed": (lambda hub, run: None, TITLE), "work is late": (overdue, CHECK), "work is given": (handed, CHECK)}


@pytest.mark.parametrize("kind", MADE)
def test_what_nova_says_of_work_names_its_step_to_who_may_see_it(stopped, kind):  # noqa: F811
    hub, run = stopped
    make, named = MADE[kind]
    make(hub, run)
    all_ = [n for n in notices_told(hub, {"run_id": run["id"]}) if named in n["title"]]
    assert all_
    for n in all_:
        said = {who: json.dumps([reads(hub, who, n["id"])[k] for k in ("title", "output", "step_title")]) for who in ("amara", "liam", "jo", "rana")}
        assert named in said["liam"] and named in said["amara"], said
        assert not [who for who in ("jo", "rana") if named in said[who] or WHY in said[who] or TITLE in said[who]], said
    swap(hub)
    for n in all_:
        assert named in reads(hub, "jo", n["id"])["title"] and named not in reads(hub, "liam", n["id"])["title"]


def test_every_place_that_lists_a_notice_words_it_for_its_reader(stopped):  # noqa: F811
    hub, run = stopped
    says = [notices.step("weigh"), " waits for you"]
    told = {who: tell(hub, run, says, who) for who in ("jo", "liam")}
    for who, words in (("liam", TITLE), ("jo", "A step you may not see")):
        said = {path: text(answer(hub, who, "GET", path)[1]) for path in ("/", "/api/inbox", f"/items/{told[who]}")}
        said["mcp"] = json.dumps(mcp.call_tool(hub, "core", M(hub, who), "list_inbox", {})["structuredContent"])
        one, wrong = viewmod.widget({"kind": "table", "source": "items", "where": "row.kind == 'notice'", "columns": [{"path": "row.work"}]}, 0)
        assert not wrong, wrong
        said["a view"] = json.dumps(viewmod.compute(hub, M(hub, who), viewmod.View(id="t", title="T", widgets=[one]))[0], default=str)
        assert not [k for k, v in said.items() if f"{words} waits for you" not in v], (who, said)
        assert who == "liam" or not [k for k, v in said.items() if TITLE in v and k != "a view"], said


# ------------------------------------------------------------------------------------------------ the lists of work and of runs
def test_a_list_of_work_or_of_runs_names_the_kind_of_a_record_only_to_who_may_open_it(package_work, monkeypatch):  # noqa: F811
    """Rana has the work of a package. From when she may not open packages, her lists have it by the name of its workflow."""
    hub, p, item = package_work
    app, head = App(hub, dev=False), {"authorization": f"Bearer {token(hub, 'rana')}"}
    runs, wrong = viewmod.widget({"kind": "table", "source": "runs", "columns": [{"path": "row.title"}]}, 0)
    assert not wrong, wrong
    work, wrong = viewmod.widget({"kind": "table", "source": "items", "type": "DocumentPackage", "columns": [{"path": "row.work"}]}, 0)
    assert not wrong, wrong
    names = ("Document package", "Package Quarry", "DocumentPackage", "Quarry purchase", hub.key_of(p))

    def said() -> dict[str, str]:
        out = {k: v or "" for k, v in lists(hub, "rana", item).items()}
        for path in ("/api/runs", "/runs", "/board", "/"):
            page = app.handle("GET", path, head, b"")[2].decode()
            out[path] = page[max(page.find(f'id="{at}"') for at in ("runs", "board", "your-work")):]   # (beside it, the left panel says what may be made)
        out["a view of runs"], out["a view of the work of a type"] = (json.dumps(viewmod.rows_for(hub, M(hub, "rana"), w)[0], default=str) for w in (runs, work))
        return out
    before = said()
    assert "Quarry purchase" in before["/api/inbox"] and "Quarry purchase" in before["/runs"] and "Quarry purchase" in before["a view of runs"]
    assert "Quarry purchase" in before["a view of the work of a type"]
    off_the_list(hub, monkeypatch, ("DocumentPackage",), "rana")
    after = said()
    assert after["a view of the work of a type"] == "[]" and item in after["a view"]   # which would say what kind it is
    assert not {k: [n for n in names if n in v] for k, v in after.items() if any(n in v for n in names)}
    assert hub.run_title(M(hub, "rana"), hub.engine.run(hub.engine.item(item)["run_id"])) == hub.workflow("dms-package")[0].title


# ------------------------------------------------------------------------------------------------ the notices from before
def test_a_sentence_kept_from_before_is_told_to_who_may_open_and_see_all_of_it(stopped, monkeypatch):  # noqa: F811
    hub, run = stopped
    old = tell(hub, run, f"{TITLE} failed: {WHY}", step="weigh", priority="urgent")
    assert reads(hub, "liam", old)["title"] == f"{TITLE} failed: {WHY}"
    assert reads(hub, "jo", old)["title"] == f"Something about {HIDDEN_STEP}."
    whole = tell(hub, run, f"{TITLE} is late")   # at no step: the words name it
    assert reads(hub, "liam", whole)["title"] == f"{TITLE} is late" and reads(hub, "jo", whole)["title"] == f"Something about {HIDDEN_STEP}."
    swap(hub)
    assert reads(hub, "jo", old)["title"] == f"{TITLE} failed: {WHY}" and reads(hub, "liam", old)["title"] == f"Something about {HIDDEN_STEP}."
    off_the_list(hub, monkeypatch, ("Visit",), "jo")
    plain = tell(hub, run, "The visit is over", about=run["record"])
    assert reads(hub, "jo", plain)["title"] == f"Something about {RECORD}." and not reads(hub, "jo", plain)["output"]
    assert reads(hub, "amara", plain)["title"] == "The visit is over"


def test_a_sentence_that_names_nothing_kept_from_its_reader_is_as_it_was(stopped):  # noqa: F811
    hub, run = stopped
    old = hub.engine.item(tell(hub, run, "The visit is over"))
    assert reads(hub, "jo", old["id"]) == old


# ------------------------------------------------------------------------------------------------ how much is asked
def more(hub, run, who: str, new: range) -> None:
    """More work like that of ``run``, each about a visit of its own and with a notice to ``who`` that names it, put in as they are kept."""
    visit, sid = run["record"], run["record"].split("/")[1]
    note = tell(hub, run, [notices.step("weigh"), " waits on ", notices.key(visit), " of ", notices.named(visit), ", says ", notices.who(M(hub, "rana"))], who, about=visit)
    kept = [("records", visit), ("runs", run["id"]), ("items", run["item"]), ("items", note)]
    key = hub.key_of(visit)
    for i in new:
        swaps = [(sid, f"visit-{i}"), (run["id"], f"run-{i}"), (run["item"], f"item-{i}"), (note, f"note-{i}"), *([(f'"{key}"', f'"X-{i}"')] if key else [])]
        for name, at in kept:
            row = json.dumps(getattr(hub.db, name).get(at))
            for a, b in swaps:
                row = row.replace(a, b)
            getattr(hub.db, name).insert(json.loads(row))
    hub.db.items.delete({"_id": note})


@pytest.mark.parametrize("who", ["liam", "jo"])
def test_a_long_list_asks_the_database_no_more_often_than_a_short_one(stopped, monkeypatch, who):  # noqa: F811
    from nova import restrictions
    hub, run = stopped
    monkeypatch.setattr(restrictions, "_TTL", float("inf"))   # (read again every couple of seconds of real time: not between two counts)
    app, head, kind = App(hub, dev=False), {"authorization": f"Bearer {token(hub, who)}"}, type(hub.db.items.c)

    def page(path):
        code, _, body = app.handle("GET", path, head, b"")
        assert code == 200
        return body.decode()

    def view(source, where=None):
        one, wrong = viewmod.widget({"kind": "table", "source": source, "columns": [{"path": "row.title"}], **({"where": where} if where else {})}, 0)
        assert not wrong, wrong
        with hub.definitions_read_once(), hub.db.reads_once():
            return json.dumps(viewmod.compute(hub, M(hub, who), viewmod.View(id="t", title="T", widgets=[one]))[0], default=str)

    def asked(what) -> int:
        what()
        n = []
        with monkeypatch.context() as m:
            for name in ("find", "aggregate", "count_documents"):
                real = getattr(kind, name)
                m.setattr(kind, name, lambda self, *a, _real=real, **k: (n.append(1), _real(self, *a, **k))[1])
            said = what()
        assert len(set(re.findall(r"(?:visit|item|note|run)-(\d+)\b", said))) >= 20
        return len(n)
    asks = {p: functools.partial(page, p) for p in ("/api/inbox?all=1", "/api/queue", "/api/runs", "/runs", "/board", "/")}
    asks |= {"mcp": lambda: json.dumps(mcp.call_tool(hub, "core", M(hub, who), "list_inbox", {})["structuredContent"]),
             "a view of work": lambda: view("items", "row.kind != 'x'"), "a view of runs": lambda: view("runs")}
    more(hub, run, who, range(20))
    few = {k: asked(what) for k, what in asks.items()}
    more(hub, run, who, range(20, 200))
    many = {k: asked(what) for k, what in asks.items()}
    assert not {k: (few[k], n) for k, n in many.items() if n > few[k]}
