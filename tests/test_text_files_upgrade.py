"""A module's skill that was a JSON file and is a Markdown one from its next version on (``nova/text_files.py``, #770) is the skill it was:
an upgrade changes nothing of it, asks for nobody's approval and leaves what the organization made of it."""
import json

import pytest

from conftest import M
from nova import remarks, text_files
from test_module_kept import _overlay, _put_in, mods  # noqa: F401 - a fixture
from test_screens_shipped import hub, ship  # noqa: F401 - a fixture

READ = {"remark": "Why it is so.", "id": "loans-read", "title": "Read a loan", "instructions": "# How\n\nRead it.\n",   # (it ended with an empty line)
        "output": [{"name": "summary", "type": "text", "required": True}]}


def comes(mods, version, skill, suffix):  # noqa: F811
    d = ship(mods, version) / "skills"
    d.mkdir()
    (d / f"loans-read{suffix}").write_text(text_files.write(skill) if suffix == ".md" else remarks.dumps(skill))


@pytest.fixture
def lending(hub, mods):  # noqa: F811
    comes(mods, "2", READ, ".json")
    _put_in(hub, "loans")
    return hub


def ours(hub, **changed):  # noqa: F811
    v = hub.propose("skill", M(hub, "kai"), json.dumps({**READ, **changed}))["version"]
    hub.approve(M(hub, "lee"), "skill", "loans-read", v)
    return v


def rows(hub):  # noqa: F811
    return [(r["version"], r["status"]) for r in hub.db.skill_versions.find({"skill_id": "loans-read"}, sort="version")]


def said(plan) -> list[str]:
    return [k for k, v in plan.items() if isinstance(v, list) and "skill loans-read" in v]


@pytest.mark.parametrize("skill", [READ, {**READ, "instructions": "Read it."}], ids=["with an empty line at its end", "without"])
def test_a_skill_that_is_markdown_from_a_version_on_has_not_changed(hub, mods, skill):  # noqa: F811
    comes(mods, "2", skill, ".json")
    _put_in(hub, "loans")
    told = hub.skill("loans-read").instructions
    comes(mods, "3", skill, ".md")
    assert said(hub.module_plan("loans")) == ["same"]
    out = _put_in(hub, "loans")
    assert out["changed"] == out["proposed"] == out["remarked"] == [] and rows(hub) == [(1, "active")]
    assert hub.skill("loans-read").instructions == told and not hub.waiting_approvals(M(hub, "lee"))
    comes(mods, "4", {**skill, "instructions": "Read it twice."}, ".md")
    assert _put_in(hub, "loans")["changed"] == ["skill loans-read"] and hub.skill("loans-read").instructions == "Read it twice."


def test_a_skill_the_organization_changed_stays_theirs_and_nobody_is_asked_again(lending, mods):  # noqa: F811
    v = ours(lending, instructions="Read it aloud.")
    comes(mods, "3", READ, ".md")
    assert said(lending.module_plan("loans")) == ["same"]
    assert _put_in(lending, "loans")["proposed"] == [] and lending._active_row("skill", "loans-read")["version"] == v
    assert not lending.waiting_approvals(M(lending, "lee")) and lending.skill("loans-read").instructions == "Read it aloud."
    comes(mods, "4", {**READ, "instructions": "Read it twice."}, ".md")   # the module changes it: theirs stays, and they compare
    assert [p["id"] for p in _put_in(lending, "loans")["proposed"]] == ["loans-read"] and lending.skill("loans-read").instructions == "Read it aloud."


def test_a_text_that_waits_to_be_compared_is_not_proposed_a_second_time(lending, mods):  # noqa: F811
    ours(lending, instructions="Read it aloud.")
    comes(mods, "3", {**READ, "title": "Read one"}, ".json")
    [asked] = _put_in(lending, "loans")["proposed"]
    comes(mods, "4", {**READ, "title": "Read one"}, ".md")
    assert said(lending.module_plan("loans")) == ["pending"] and _put_in(lending, "loans")["proposed"] == []
    assert [v for v, status in rows(lending) if status == "proposed"] == [asked["version"]]


def test_a_skill_two_people_retired_stays_retired(lending, mods):  # noqa: F811
    lending.retire(M(lending, "lee"), "skill", "loans-read", "not used here")
    lending.approve_retirement(M(lending, "kai"), "skill", "loans-read")
    comes(mods, "3", READ, ".md")
    assert said(lending.module_plan("loans")) == ["stays_retired"] and _put_in(lending, "loans")["proposed"] == []


def test_an_overlay_s_own_skill_in_its_place_is_told_of_no_newer_version(lending, mods, tmp_path):  # noqa: F811
    d = _overlay(tmp_path)
    (d / "skills").mkdir(exist_ok=True)
    (d / "skills" / "loans-read.md").write_text(text_files.write({**READ, "instructions": "Read it as we do."}))
    p = d / "pack.json"
    doc = json.loads(p.read_text())
    doc["organization"].update(version="2", requires=["kit", "loans"])
    p.write_text(remarks.dumps(doc))
    lending.review_pack(M(lending, "lee"), str(d))
    assert lending.upgrade_pack(M(lending, "kai"))["changed"] == ["skill loans-read"]
    comes(mods, "3", READ, ".md")
    _put_in(lending, "loans")
    assert [o["newer"] for o in lending.overlay_overrides()] == [False] and lending.skill("loans-read").instructions == "Read it as we do."
    comes(mods, "4", {**READ, "title": "Read one"}, ".md")
    _put_in(lending, "loans")
    assert [o["newer"] for o in lending.overlay_overrides()] == [True]
