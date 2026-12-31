"""The one list of what a page can change (``nova/doable.py``, #790), and the three tools that serve part of it
(``nova/mcp_do.py``). A route that changes something and is in no entry fails here: give it a tool, a way through
``do_it`` or ``remove_it``, ``later(step)``, or ``never(reason)``."""
import importlib
import inspect
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from conftest import M
from nova import acting, doable, doable_more, mcp, mcp_do, mcp_files
from nova.engine import Engine
from nova.following import Following
from nova.hub import Hub
from nova.integrations import gateway
from nova.live import Live
from nova.web.server import App
from tasks_yard import a_yard, space, status, stored, task, work

# what later steps of #790 still have to bring, by step: these may only go down
LATER = {2: 13, 3: 5, 4: 13}
NOVA = Path(doable.__file__).parent


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch, key="tasks-doable")
    home = space(hub, "Website")
    return hub, home, task(hub, home, "Paint the sign")


def changing_routes(hub, monkeypatch) -> set[str]:
    """``handler`` or ``handler:verb`` for every route of the pages that is not a GET, signed in by Nova or by a gateway."""
    out = set()
    for gated in ("", "a gateway"):
        monkeypatch.setattr(gateway, "signs_people_in", lambda: gated)
        app = App(hub, dev=True)
        for method, rx, fn, _ in [*app.routes, *app.subject_routes()]:
            if method in ("GET", "HEAD"):
                continue
            verbs = re.search(r"\(\?P<verb>([^)]*)\)", rx.pattern)
            out |= {f"{fn.__name__}:{v}" for v in verbs.group(1).split("|")} if verbs else {fn.__name__}
    return out


def test_every_route_that_changes_something_is_in_the_list_once(yard, monkeypatch):
    hub = yard[0]
    there = changing_routes(hub, monkeypatch)
    listed = Counter(r for e in doable.ENTRIES for r in e.routes)
    assert [r for r, n in listed.items() if n > 1] == []
    assert sorted(set(listed) & set(doable.NOT_LISTED)) == []
    assert sorted(there - set(listed) - set(doable.NOT_LISTED)) == [], "give each an entry in nova/doable.py"
    assert sorted((set(listed) | set(doable.NOT_LISTED)) - there) == [], "no such route any more"


def test_every_entry_names_a_tool_and_a_function_that_are_there():
    sources = "".join(p.read_text() for p in NOVA.glob("mcp*.py"))
    holders = {"engine": Engine, "live": Live, "following": Following}
    assert len({e.id for e in doable.ENTRIES}) == len(doable.ENTRIES)
    for e in doable.ENTRIES:
        if e.how[0] == "tool":
            stem, _, rest = e.how[1].partition("{")
            name = rf'"name": f"{stem}\{{' if rest else rf'"name": "{stem}"'
            assert re.search(name, sources), f"{e.id}: there is no tool {e.how[1]}"
        if ":" in e.does:
            module, _, name = e.does.partition(":")
            assert hasattr(importlib.import_module(module), name), f"{e.id}: {e.does}"
        else:
            first, _, name = e.does.rpartition(".")
            assert hasattr(holders[first] if first else Hub, name), f"{e.id}: {e.does}"
        assert bool(e.may) == bool(e.run) == (e.how[0] in ("do", "remove")), e.id
        assert e.how[0] != "never" or e.how[1] in doable.REASONS, e.id


def test_what_is_still_to_come_only_goes_down():
    got = Counter(e.how[1] for e in doable.ENTRIES if e.how[0] == "later")
    assert {step: got[step] <= most for step, most in LATER.items()} == dict.fromkeys(LATER, True), dict(got)
    assert set(got) <= set(LATER)


def test_nothing_of_the_list_asks_by_more_than_the_chat_holds():
    for module in (doable, doable_more, mcp_do, mcp_files, acting):
        assert "as_themselves" not in inspect.getsource(module)


# ------------------------------------------------------------------------------------------ the three tools
def call(hub, who, tool, **args):
    with acting.acting_for(hub, M(hub, who), "desk-model") as me:
        return mcp.call_tool(hub, "core", me, tool, args)


def ok(res) -> dict:
    assert not res["isError"], res["content"][0]["text"]
    return res["structuredContent"]


def refused(res, kind) -> str:
    assert res["isError"] and res["structuredContent"]["error"] == kind, res["structuredContent"]
    return res["content"][0]["text"]


def offered(hub, who, of=None) -> dict:
    got = ok(call(hub, who, "what_can_be_done", **({"of": of} if of else {})))
    return {x["action"]: x for x in got["actions"]}


def test_a_record_is_followed_and_put_back_as_it_was_by_plain_names(yard):
    hub, _, sign = yard
    hub.update_record(M(hub, "bo"), sign, {"title": "Paint the big sign"})
    can = offered(hub, "mel", "Paint the big sign")
    assert {"record.follow", "record.version_back", "work.cancel"} - set(can) <= {"work.cancel"}
    assert "record.unfollow" not in can and "record.restore" not in can
    assert can["record.version_back"]["needs"][0]["choices"] == {"1": "version 1"}
    ok(call(hub, "mel", "do_it", action="record.follow", of="WEB-1"))
    assert hub.following.is_following(M(hub, "mel"), sign) and "record.unfollow" in offered(hub, "mel", sign)
    ok(call(hub, "mel", "do_it", action="record.unfollow", of="WEB-1"))
    assert not hub.following.is_following(M(hub, "mel"), sign)
    ok(call(hub, "mel", "do_it", action="record.version_back", of="WEB-1", **{"with": {"version": "1"}}))
    assert stored(hub, sign)["title"] == "Paint the sign"
    assert "is required" in refused(call(hub, "mel", "do_it", action="record.version_back", of="WEB-1"), "invalid")


def test_work_is_stopped_by_remove_it_and_a_failed_step_is_tried_again(yard):
    hub, _, sign = yard
    run = work(hub, sign)["run_id"]
    who = next(m for m in ("finn", "una") if "work.cancel" in offered(hub, m, sign))
    assert offered(hub, who, sign)["work.cancel"]["tool"] == "remove_it"
    step = work(hub, sign)["step_id"]
    held = hub.engine.run(run)
    held["steps"][step] = {"state": "failed", "error": "it broke"}
    hub.engine._save(held)
    assert list(offered(hub, who, run)["work.retry"]["needs"][0]["choices"]) == [step]
    assert "work.retry" not in offered(hub, "mel", run)
    assert "policy owner" in refused(call(hub, "mel", "do_it", action="work.retry", of=run, **{"with": {"step": step, "reason": "x"}}), "denied")
    ok(call(hub, who, "do_it", action="work.retry", of=run, **{"with": {"step": step, "reason": "fixed"}}))
    assert hub.engine.run(run)["steps"][step]["state"] != "failed"
    assert stored(hub, sign)["meta"]["kept"]["outside"]
    hub.records.db.records.update({"_id": sign}, {"$unset": {"data.meta.kept": ""}})
    ok(call(hub, who, "remove_it", action="work.cancel", of=run, **{"with": {"reason": "not wanted"}}))
    assert hub.engine.run(run)["status"] == "cancelled"
    assert stored(hub, sign)["meta"]["kept"]["outside"]   # the chat's words went into the work: the record says so
    assert refused(call(hub, who, "do_it", action="work.cancel", of=run), "invalid")   # (not an action of do_it)


def test_what_somebody_may_not_open_is_not_there_for_their_chat(yard):
    hub, _, _ = yard
    shut = space(hub, "Refit", people=["mel"])
    keel = task(hub, shut, "Survey the keel", who="mel")
    run = work(hub, keel)["run_id"]
    for of in ("Survey the keel", "Nothing here"):
        assert "Survey" not in refused(call(hub, "finn", "what_can_be_done", of=of), "invalid").replace(of, "X")
    said = refused(call(hub, "finn", "remove_it", action="work.cancel", of=run, **{"with": {"reason": "x"}}), "not_found")
    assert said == mcp_do.NO_WORK and hub.engine.run(run)["status"] == "running"


def test_an_agent_is_shown_none_of_the_three(yard):
    hub = yard[0]
    agent = hub.members("agent")[0]
    names = {t["name"] for t in mcp.tools(hub, "core", agent)}
    assert not names & {"what_can_be_done", "do_it", "remove_it"}


def test_a_deleted_record_and_a_view_are_offered_as_their_pages_offer_them(yard):
    hub, home, sign = yard
    other = space(hub, "Winter storage")
    hub.engine.cancel(M(hub, "finn"), work(hub, sign)["run_id"], "not wanted")
    hub.delete_record(M(hub, "finn"), sign, "entered twice")
    assert "record.restore" not in offered(hub, "mel", sign) and "record.restore" in offered(hub, "finn", sign)
    ok(call(hub, "finn", "do_it", action="record.restore", of=sign))
    assert not hub.is_gone(stored(hub, sign))
    made = hub.save_view(M(hub, "finn"), json.dumps({"id": "open-jobs", "title": "Open jobs",
                                                     "widget": [{"kind": "list", "type": "Task", "title": "Jobs"}]}), space=home)
    assert other in offered(hub, "finn", made["ref"])["view.copy"]["needs"][0]["choices"]
    out = ok(call(hub, "finn", "do_it", action="view.copy", of=made["ref"], **{"with": {"space": other}}))
    assert out["ref"] != made["ref"] and hub.records.read(*out["ref"].split("/", 1))


def test_a_notice_is_dismissed_from_the_list_of_what_can_be_done(yard):
    hub, _, sign = yard
    nid = hub.engine._notice(hub.engine.run(work(hub, sign)["run_id"]), None, "A word for Mel", assignee="mel")
    got = offered(hub, "mel")["notice.ack"]["needs"][0]["choices"]
    assert list(got) == [nid] and "A word" not in json.dumps(got)
    assert ok(call(hub, "mel", "do_it", action="notice.ack", **{"with": {"notices": [nid, "item-none"]}}))["ticked"] == 1
    assert "notice.ack" not in offered(hub, "mel")
