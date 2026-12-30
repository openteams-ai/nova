"""The Frames registry ahead of what agents are given (``nova/agent_frames.py``, ``Engine._module_ticks``): Nova looks once an hour,
tells each policy owner once, shows what changed, and gives nobody another version until it is approved."""

import re
from datetime import datetime, timedelta, timezone

from conftest import M, notices_told
from nova import frames
from test_agent_frames import AGENT, _get, _post, app, everyone, given, hub, own, registry  # noqa: F401
from test_core_is_neutral import yard  # noqa: F401

T0 = datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc)


def _page(app, mid, path) -> str:  # noqa: F811
    code, body = _get(app, mid, path)
    assert code == 200
    return body


def told(hub, mid="finn") -> list[str]:  # noqa: F811
    return [i["title"] for i in notices_told(hub, {"kind": "notice", "assignee": mid, "status": "open"}, sort="n")
            if str((i.get("output") or {}).get("waits") or "").startswith("frame:")]


def test_the_clock_looks_once_an_hour_and_a_newer_version_is_told_and_changes_nothing(hub, app, registry):  # noqa: F811
    everyone(hub, "house-words@1")
    hub.engine.tick(T0)
    assert told(hub) == [] and hub.frames_seen()["newer"] == {}
    registry.publish("house-words", "2", "## Terminology\n\n- **berth**: a numbered place at the dock\n")
    looks = registry.calls().count("list_frames")
    assert "ticks" not in hub.engine.tick(T0 + timedelta(seconds=3599)) and registry.calls().count("list_frames") == looks
    assert hub.engine.tick(T0 + timedelta(seconds=3600))["ticks"] == ["core.frames"]
    assert told(hub) == told(hub, "una") == ["The Frames registry has house-words at version 2"] and told(hub, "bo") == []
    assert given(hub) == ["house-words@1"]
    news, = hub.frames_news(hub.frames_for_all())
    assert news["version"] == "2" and "+- **berth**: a numbered place at the dock" in news["change"]["diff"]
    reads = registry.calls().count("get_frame")
    hub.engine.tick(T0 + timedelta(seconds=7200))   # the same version is told, and read, once
    assert len(told(hub)) == 1 and registry.calls().count("get_frame") == reads
    ev, = hub.track.trusted({"action": "frames.newer"})
    assert ev["actor"] == "clock" and ev["data"]["given"] == ["1"] and ev["data"]["version"] == "2"
    assert "Propose version 2</button>" in _page(app, "una", "/settings/frames")
    everyone(hub, "house-words@2")   # and the notice is answered once it is given
    assert told(hub) == told(hub, "una") == [] and hub.frames_news(hub.frames_for_all()) == []
    assert hub.verify()["ok"]


def test_an_agents_own_list_behind_the_registry_is_told_until_it_is_not(hub, registry):  # noqa: F811
    own(hub, "audience@1")
    registry.publish("audience", "2", "## Constraints\n\n- Shorter sentences.\n")
    hub.look_at_frames(M(hub, "una"))
    assert told(hub) == told(hub, "una") == ["The Frames registry has audience at version 2"]   # whoever had Nova look, too
    assert given(hub) == ["audience@1"]
    own(hub, "audience@2")
    assert told(hub) == []


def test_the_registry_away_or_a_frame_gone_from_it_is_said_and_changes_nothing(hub, registry):  # noqa: F811
    everyone(hub, "house-words@1", "audience@1")
    registry.unpublish("audience")
    hub.engine.tick(T0)
    assert [(n["name"], n.get("gone")) for n in hub.frames_news(hub.frames_for_all())] == [("audience", True)]
    registry.status = 503
    assert hub.engine.tick(T0 + timedelta(hours=1))["ticks"] == ["core.frames"]   # said, not raised: nothing else stops
    assert hub.frames_seen()["error"] and [n["name"] for n in hub.frames_news(hub.frames_for_all())] == ["audience"]
    assert given(hub) == ["house-words@1", "audience@1"] and not hub.track.trusted({"action": "tick.failed"})


def test_a_newer_version_that_is_too_long_is_said_and_tried_again(hub, app, registry):  # noqa: F811
    everyone(hub, "house-words@1")
    registry.publish("house-words", "2", "## Terminology\n\n" + "x" * frames.MAX_FRAME)
    hub.look_at_frames(M(hub, "una"))
    news, = hub.frames_news(hub.frames_for_all())
    assert "shorten it in the registry" in news["error"] and len(told(hub)) == 1
    assert "It cannot be proposed" in _page(app, "una", "/settings/frames") and "Propose version" not in _page(app, "una", "/settings/frames")
    registry.status = 503
    assert hub.look_at_frames(M(hub, "una"))["error"]   # away, what the look before it found stands
    assert "shorten it in the registry" in hub.frames_news(hub.frames_for_all())[0]["error"]
    registry.status = 0
    registry.frames[("house-words", "2")] = ("Invented.", "## Terminology\n\n- short\n", "")
    hub.look_at_frames(M(hub, "una"))
    assert "error" not in hub.frames_seen()["newer"]["house-words"] and len(told(hub)) == 1
    assert len(hub.track.trusted({"action": "frames.newer"})) == 1


def test_the_pages_show_what_changed_and_one_button_proposes_it(hub, app, registry):  # noqa: F811
    everyone(hub, "house-words@1", "audience@1")
    own(hub, "audience@1")
    registry.publish("house-words", "2", "## Terminology\n\n- **berth**: a <b>numbered</b> place\n")
    registry.publish("audience", "7", "## Constraints\n\n- Any sentences.\n")
    hub.look_at_frames(M(hub, "una"))
    mine = _page(app, "una", "/settings/frames")
    assert "The registry has house-words at version 2" in mine and "a &lt;b&gt;numbered&lt;/b&gt; place" in mine
    assert "has audience at version 7: see its page" in mine and "<b>numbered" not in mine
    assert "The registry has audience at version 7" in _page(app, "una", f"/team/{AGENT}")
    theirs = _page(app, "bo", "/settings/frames")   # who may not read a Frame sees that there is one, not its words
    assert "at version 2" in theirs and "numbered" not in theirs and "Propose these" not in theirs
    wanted = re.findall(r'name="frame" value="([^"]+)"', mine[:mine.index("Propose these versions")])
    assert wanted == ["house-words@2", "audience@7"]   # both at once: a second proposal would take the first one's place
    _post(app, "una", "/settings/frames/propose", *(("frame", w) for w in wanted))
    assert [r["version"] for r in hub.policy_waiting("frames")[0]["payload"]["frames"]] == ["2", "7"]
    assert "Propose these versions" not in _page(app, "una", "/settings/frames")   # while it waits
    assert given(hub)[0] == "house-words@1"


def test_without_a_registry_the_clock_looks_at_nothing(hub, registry, monkeypatch):  # noqa: F811
    everyone(hub, "house-words@1")
    monkeypatch.delenv(frames.URL_ENV)
    registry.log.clear()
    assert "ticks" not in hub.engine.tick(T0) and registry.log == [] and hub.frames_news(hub.frames_for_all()) == []
