"""The SBIR module on an organization that starts empty (issue #83): installing it
makes no people and no SBIR records (no space, agency, template or batch), the monthly run finds its lead from the
``sbir-lead`` group (the one person in it; the setting names one of several; with none, or several and none named, the step
stops, says so and tells the owners), and the first month makes what it needs: both SBIR spaces and a plain batch document.
The people here are invented by the tests."""

from datetime import datetime
from pathlib import Path

import pytest

from builders.sbir import ORG, sbir_code, use_standin
from conftest import notices_told, private_to, quiet, snapshot_hub
from nova import web_access
from nova.agents.runner import run_all_local
from nova.hub import Hub

NOON = datetime(2026, 12, 1, 9, 0)
INSTALLER = {"id": "test", "kind": "installer"}
LEAD_GROUPS = ["sbir-lead", "document-author", "document-controller"]


def empty_of(monkeypatch, pack=ORG):
    """The organization as a new one has it: installed, and nothing else."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    h = snapshot_hub("sbir:empty-org" if pack == ORG else f"sbir:empty-org:{Path(pack).name}", str(pack), lambda x: x.install(str(pack)))
    h.engine._now = NOON
    use_standin(h)   # the invented topics, in place of SBIR.gov
    return h


@pytest.fixture
def empty(monkeypatch):
    return empty_of(monkeypatch)


def person(h, mid, groups=LEAD_GROUPS):
    return h._create_member(INSTALLER, {"id": mid, "kind": "person", "name": mid.title(), "roles": list(groups)})


def name_the_lead(h, mid):
    h.db.set_setting("organization_local", {"sbir": {"name": "SBIR", "lead": mid}})


def batches(h):
    return h.records.search("SbirBatch", limit=None)


def stuck_notice(h, who):
    """What the owners were told of the monthly run that could not open the batch, as ``who`` of them reads it on their work."""
    assert [i for i in h.engine.inbox(h.member(who)) if "Open this month's batch failed" in i["title"]]
    (row,) = notices_told(h, {"title": {"$regex": "Open this month's batch failed"}}, who=who)
    return row


def test_installing_the_organization_makes_no_people_and_no_sbir_records(empty):
    assert empty.members() == []
    for rtype in ("Agency", "SbirBatch", "SbirPackage", "Document", "Space", "DocumentFolder"):
        assert empty.records.search(rtype, limit=None) == [], rtype
    assert "sbir-lead" in set(empty.db.roles.distinct("_id")) and "sbir-analyst" in set(empty.db.roles.distinct("_id"))
    # the agencies the work follows are the setting's, and there is no lead until a group names one
    cfg = sbir_code(empty).config.settings(empty)
    assert cfg["agencies"] == ["DOE", "NSF", "NASA"] and cfg["lead"] == ""
    assert "sbir-4-templates" not in empty.pack.upgrades   # no upgrade makes the summary template as a draft


def test_the_first_month_makes_both_spaces_and_a_plain_batch_document_for_the_one_lead(empty):
    person(empty, "lena")
    empty.engine.start(empty.member("lena"), "sbir-batch")
    (batch,) = batches(empty)
    assert batch["period"] == "2026-12" and batch["keeper"] == "lena" and batch["status"] == "draft"   # the only lead keeps it
    spaces = {s["name"]: s for s in empty.records.search("Space", limit=None)}
    assert set(spaces) == {"SBIR Documents", "SBIR Templates"} and all(private_to(empty, s) for s in spaces.values())
    assert not [d for d in empty.records.search("Document", limit=None) if d.get("template")]   # no template: none was made for it
    assert empty.records.search("Agency", limit=None) == []   # the agencies are still the setting's
    # collected from the stand-in, reviewed by the analyst agent: a plain document, because no summary template is released
    empty.make_first_owner("Olivia Owner")
    empty.db.members.set("sbir-analyst", {"profile": {"model": "standin", "max_risk": "low", "thinking": "high",
                                                      "skills": ["sbir-review", "sbir-fill"]}})
    sbir_code(empty).collect.collect(empty, NOON)
    run_all_local(empty, log=quiet)
    from nova import filetext
    batch = empty.records.read("SbirBatch", batch["id"])
    word = next(m.module for m in empty.pack.modules if m.id == "dms").lib.word_write
    words = filetext.text_of(empty.db.get_file(batch["file"]["blob"])[0], "doc.docx", word.DOCX)
    assert "Why, topic by topic" in words and "SBIR monthly summary" not in words


def test_several_leads_and_none_named_by_the_setting_stops_the_clock_s_run_and_tells_the_owners(empty):
    empty.make_first_owner("Olivia Owner")
    person(empty, "lena")
    person(empty, "mark")
    empty.engine.tick(NOON)
    assert batches(empty) == []
    notice = stuck_notice(empty, "olivia-owner")
    assert "more than one person is in the SBIR lead group" in str(notice) and "Default owner" in str(notice)
    # told to the escalation role, which the first owner holds
    assert notice["role"] == "director" and "director" in empty.member("olivia-owner")["roles"] and notice["status"] == "open"


def test_the_setting_names_the_one_of_several_leads_who_keeps_the_batch(empty):
    person(empty, "lena")
    person(empty, "mark")
    name_the_lead(empty, "mark")
    empty.engine.tick(NOON)
    (batch,) = batches(empty)
    assert batch["keeper"] == "mark"


def test_the_month_the_clock_opens_in_a_new_organization_is_its_first_owner_s(empty):
    """They are in every group from the start (#561), so the month the clock opens in a new organization is theirs."""
    empty.make_first_owner("Olivia Owner")
    empty.engine.tick(NOON)
    assert [b["keeper"] for b in batches(empty)] == ["olivia-owner"]


def test_no_one_in_the_lead_group_stops_the_run_and_a_lead_added_later_opens_the_month(empty):
    person(empty, "olivia", ["director"])   # who is told, and leads nothing
    empty.engine.tick(NOON)
    assert batches(empty) == []
    assert "nobody is in the SBIR lead group" in str(stuck_notice(empty, "olivia"))
    person(empty, "lena")
    empty.engine.start(empty.member("lena"), "sbir-batch")   # the person who mends it tries the month again
    assert [b["keeper"] for b in batches(empty)] == ["lena"]


def test_a_lead_who_starts_the_month_keeps_it_when_there_are_several_and_none_named(empty):
    person(empty, "lena")
    person(empty, "mark")
    empty.engine.start(empty.member("mark"), "sbir-batch")
    assert [b["keeper"] for b in batches(empty)] == ["mark"]


def test_a_named_lead_who_is_not_in_the_group_is_no_lead(empty):
    person(empty, "lena")
    person(empty, "ruth", ["sbir-sme"])
    name_the_lead(empty, "ruth")
    empty.engine.start(empty.member("lena"), "sbir-batch")
    assert [b["keeper"] for b in batches(empty)] == ["lena"]


def test_the_clock_opens_the_month_for_the_one_person_in_the_lead_group(empty):
    person(empty, "lena")
    person(empty, "ruth", ["sbir-sme"])
    empty.engine.tick(NOON)   # no one started it: the lead is found from the group
    (batch,) = batches(empty)
    assert batch["keeper"] == "lena"
