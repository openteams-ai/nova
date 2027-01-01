"""``modules/sbir/own/load-export``: the export a person attaches, read by an action of an organization's own (#770). The module's tests of loading are run
with it in the place of ``sbir.load-export``, and what it reads of a file is held beside the module's ``lib/source.py``."""
import json

import pytest

import test_sbir
from builders.sbir_own import APPROVER, agencies_field
from conftest import M, say_access
from test_sbir import csv_export, firm, standin_solicitations, to_load, topics_csv  # noqa: F401
from test_sbir_export import website_csv
from test_sbir_setup_own import ALONE, OWN, own_action

pytestmark = pytest.mark.usefixtures("at_a_page")

THEIRS = ["test_an_export_writes_what_it_was_narrowed_by_too",
          "test_the_lead_loads_a_json_export_and_the_batch_goes_on_as_if_it_was_collected",
          "test_the_lead_loads_a_csv_export_with_a_topic_on_each_row",
          "test_an_export_is_kept_to_the_agencies_the_organization_follows",
          "test_loading_is_refused_in_words_with_no_export_or_one_that_is_not_one_or_has_nothing_new",
          "test_the_export_is_read_after_the_timeout_too_and_a_page_that_comes_in_late_writes_nothing",
          "test_a_batch_closed_without_review_holds_nothing_back_from_next_month",
          "test_thirty_long_topics_are_each_given_whole_as_an_element_of_their_own_with_no_share_of_a_cap",
          "test_a_topic_number_two_solicitations_share_is_named_with_its_solicitation_and_never_copied",
          "test_a_hostile_export_is_refused_in_words_and_never_a_server_error"]


NAMED = {"DOE": "Department of Energy", "NASA": "National Aeronautics and Space Administration", "NSF": "National Science Foundation"}


def agencies_as_records(monkeypatch):
    """The own action follows the organization's Agency records; the module's tests name the agencies in the settings, which no settings form holds."""
    real = test_sbir.settings_with

    def settings_with(h, **changes):
        real(h, **changes)
        for code in changes.get("agencies") or []:
            if not any(a.get("identifier") == code for a in h.records.search("Agency", limit=None)):
                h.create_record(M(h, "priya"), "Agency", {"name": NAMED[code], "identifier": code, "responsible": "priya"})

    monkeypatch.setattr(test_sbir, "settings_with", settings_with)


def own_in_force(h, monkeypatch):
    boss = h.member(APPROVER)
    say_access(h, "sbir", {"view": ["everyone"]}, by="priya", approver=APPROVER)   # it reads Agency records and writes the batch
    agencies_field(h, monkeypatch)
    own_action(h, "load-export")
    wf = json.loads((OWN.parent / "workflows" / "sbir-batch.json").read_text(encoding="utf-8"))
    (step,) = next(e for e in wf["edge"] if e["id"] == "loaded")["do"]
    step.pop("refuses")   # the action's definition says it may
    step.update(action="own.load-export", reads=["Agency", "SbirBatch"])
    try:
        got = h.propose_workflow(boss, json.dumps(wf))
    except Exception as exc:
        raise AssertionError(getattr(exc, "problems", exc)) from None
    h.approve_workflow(boss, "sbir-batch", got["version"], alone=ALONE)


@pytest.mark.parametrize("name", THEIRS)
def test_the_module_s_tests_of_loading_hold_for_the_own_action(firm, monkeypatch, name):  # noqa: F811
    own_in_force(firm, monkeypatch)
    agencies_as_records(monkeypatch)
    getattr(test_sbir, name)(firm, monkeypatch)


def own_code():
    """The own action's code as plain Python: it names nothing but what it imports."""
    names: dict = {}
    exec((OWN / "load-export.py").read_text(encoding="utf-8"), names)  # noqa: S102
    return names


ODD = ["", "  a \t b\r\nc\u2028d ", "x\x00y\x0bz\x1fw", "a\u00a0b\u2003c\u200bd\ufeffe\u202ef", "é — “q”", "z" * 50]


def test_what_it_cleans_and_reads_is_what_the_module_s_reading_gives(firm):  # noqa: F811
    own, cf, src = own_code(), firm._lib.config, firm._lib.source
    for text in ODD:
        assert own["plain"](text, 40) == cf.plain(text, 40), repr(text)
        assert own["block"](text, 40) == cf.block(text, 40), repr(text)
    for text, room in (("abc", 3), ("a" * 500, 100), ("a" * 50 + "\n(cut: the first 50 of 900 characters)", 60), ("abcdef", 2)):
        assert own["cut_marked"](text, room) == cf.cut_marked(text, room)
    for address in ("https://a.example/x?y=1", "http://a.example", "ftp://a.example", "https://u:p@a.example/", "https:///x", "not one",
                    "https://a.example/ b", "https://a.example/" + "x" * 500, "HTTPS://A.example/x", "", None):
        assert own["web"](address) == cf.web(address), address
    for day in ("2026-01-14", "01/14/2026", "Jan 14, 2026", "January 14, 2026", "14 Jan 2026", "2026-01-14T09:00:00Z", "soon", "", None):
        assert own["day_of"](day) == src.day_of(day), day
    cfg = {**cf.settings(firm), "keywords": ["python", "cloud"], "programs": ["SBIR"], "agencies": ["DOE", "NSF"]}
    for data in (website_csv(), topics_csv("X1", "X2"), csv_export(standin_solicitations(firm))):
        from nova import filetext
        theirs, mine = src.parse_export(data), own["parse_csv"](filetext.csv_table(data))
        assert mine == theirs
        for by_agency in (True, False):
            left, right = own["narrow"](cfg, mine, by_agency=by_agency), src.narrow(cfg, theirs, by_agency=by_agency)
            assert left == right
            assert own["rows_of"](left) == src.rows_of(right) and own["own_pages"](left) == src.own_pages(right)
        assert own["narrowed_words"]({**cfg, "agencies_skipped": ["Navy"]}) == firm._lib.collect.narrowed_words({**cfg, "agencies_skipped": ["Navy"]})


def test_the_snapshot_and_the_counts_are_the_module_s(firm, monkeypatch):  # noqa: F811
    """What the own action would write beside what the module's ``build`` gives, with a limit that cuts."""
    own, lib = own_code(), firm._lib
    ref = to_load(firm, monkeypatch, max_topics=3)
    batch = firm.records.read(*ref.split("/", 1))
    cfg = lib.config.settings(firm)
    sols = standin_solicitations(firm)
    theirs = lib.collect.build(firm, cfg, batch, lib.source.narrow(cfg, sols, by_agency=True))

    class Nova:
        class records:  # noqa: N801
            @staticmethod
            def find(kind, **_):
                return [{"ref": f"{kind}/{r['id']}", "fields": r} for r in firm.records.search(kind, limit=None)]

    mine = own["build"](Nova, ref, cfg, own["narrow"](cfg, sols, by_agency=True))
    assert mine == theirs and theirs["left_out"] == 7
