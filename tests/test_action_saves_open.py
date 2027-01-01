"""At a step of a run, what people are typing in a file is saved before an action of the organization's own is given it (#770), as a
module's action and ``dms.write-words`` do. Nowhere else: not in the request of a click, not where it is only shown or tried, and
not for a file whoever set it going may not open. The editor here is a stand-in."""
import pytest

from conftest import M, off_the_list
from nova import actions, asks, hooks, replaced
from nova import workflows as wfmod
from test_action_files import DOCX, copying, filing, held, run_it, world  # noqa: F401 - world is a fixture
from test_own_actions import approved

TYPED = b"PK\x03\x04 what was being typed"


@pytest.fixture
def editor(world, monkeypatch):  # noqa: F811
    """An editor in which liam is typing in every filing's scan: ``asked`` is the records it was told to save."""
    asked = []

    def save(hub, ref=None):
        asked.append(ref)
        hub.update_record(M(hub, "liam"), ref, {"scan": hub.add_file(M(hub, "liam"), "Filing", TYPED, "scan.docx")})
    monkeypatch.setattr(hooks, "editors", lambda pack: [("desk.files", {"save": save})])
    return asked


def as_a_job(hub, ref, **over):
    hub.jobs_async = True   # as under nova serve: the step is a job, worked with no transaction open
    run, _ = run_it(hub, ref, **over)
    hub.engine.run_jobs()
    return hub.engine.run(run["id"])["steps"]["copy"]


def asking(world, ref, who="liam", cls=asks.Asks, saves=True):  # noqa: F811
    """What an action asks, as a step's is answered, outside any transaction."""
    block = actions.OwnBlock(actions.parse(copying()), 1)
    block.follows = world.reach(None).follows(ref)
    step = wfmod.Step(id="copy", title="Copy", kind="automation", action="own.copy", reads=["Filing"])
    clock = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
    cause = world.track.append(M(world, who), "test.clicked", "")
    got = cls(world, block, step, ref, clock, cause) if cls is asks.Asks else cls(world, block, ref, M(world, who))
    if cls is asks.Asks:
        got.saves = saves
    return got


def test_a_step_saves_what_is_open_and_reads_that(world, editor):  # noqa: F811
    ref = filing(world)
    st = as_a_job(world, ref, params={"name": "signed.docx"})
    assert st["state"] == "done", st
    assert editor == [ref] and held(world, ref) == ("signed.docx", TYPED + b"!")


def test_a_step_run_in_the_request_of_a_click_saves_nothing(world, editor):  # noqa: F811
    ref = filing(world)
    _, st = run_it(world, ref, {"name": "signed.docx"})
    assert st["state"] == "done", st
    assert editor == [] and held(world, ref) == ("signed.docx", DOCX + b"!")


def test_a_file_whoever_set_it_going_may_not_open_is_not_saved(world, editor, monkeypatch):  # noqa: F811
    ref = filing(world)
    off_the_list(world, monkeypatch, "Filing", "liam")
    ask = asking(world, ref)
    try:
        assert ask("file", {"ref": ref, "field": "scan"}) is None
    except Exception as exc:  # noqa: BLE001 - refused in words, or not there: either way nothing was saved
        assert "may not" in str(exc)
    assert editor == []


def test_one_who_reads_the_record_and_not_the_file_has_nothing_saved(world, editor, monkeypatch):  # noqa: F811
    ref = filing(world)
    monkeypatch.setattr(type(world), "may_read_file", lambda *a, **k: False)
    asking(world, ref)("file", {"ref": ref, "field": "scan"})
    assert editor == []


@pytest.mark.parametrize("shown", ["a step's context", "a list", "not a step"])
def test_what_is_only_worked_out_to_be_shown_saves_nothing(world, editor, shown):  # noqa: F811
    from nova import list_actions
    ref = filing(world)
    cls = {"a step's context": asks.Shows, "a list": list_actions.Lists, "not a step": asks.Asks}[shown]
    ask = asking(world, ref, cls=cls, saves=False)
    assert ask("file", {"ref": ref, "field": "scan"})["bytes"] == DOCX
    assert editor == []


def test_a_try_saves_nothing(world, editor):  # noqa: F811
    ref = filing(world)
    owner = next(m for m in world.members("person") if world.is_policy_owner(m))
    got = replaced.try_on(world, owner, copying(), ref, {})
    assert got["output"]["said"].startswith("scan.docx"), got
    assert editor == []


def test_an_editor_that_cannot_save_leaves_the_step_the_last_saved_file(world, monkeypatch):  # noqa: F811
    def save(hub, ref=None):
        raise RuntimeError("the editor is away")
    monkeypatch.setattr(hooks, "editors", lambda pack: [("desk.files", {"save": save})])
    ref = filing(world)
    st = as_a_job(world, ref, params={"name": "signed.docx"})
    assert st["state"] == "done", st
    assert held(world, ref) == ("signed.docx", DOCX + b"!")


def test_a_file_asked_for_twice_is_saved_once_and_its_words_are_saved_first_too(world, editor):  # noqa: F811
    ref = filing(world)
    ask = asking(world, ref)
    assert ask("file", {"ref": ref, "field": "scan"})["bytes"] == TYPED and ask("file", {"ref": ref, "field": "scan"})["bytes"] == TYPED
    assert editor == [ref]
    other = filing(world)
    asking(world, other)("text", {"ref": other, "field": "scan"})
    assert editor == [ref, other]
