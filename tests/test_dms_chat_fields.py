"""A draft's file fields through a person's chat (#790): ``read_page`` what ``fields`` and ``do_it`` ``record.fill_fields``."""
import pytest

import test_doable_everyday as chat
from conftest import M, private
from nova import hooks
from test_doable import call, ok, refused
from test_dms_fill_workbook import costs, dms, file_of, lib_of  # noqa: F401 - the fixture
from test_dms_xlsx_fill import S1, cell

VALUES = {"client": "Northside Dental (invented)", "rate": "85.5"}


def fields(hub, who, ref):
    return call(hub, who, "read_page", what="fields", of=ref)


def fill(hub, who, ref, values, **more):
    return chat.do(hub, who, "record.fill_fields", ref, values=values, **more)


def shown(hub, who, ref) -> dict:
    return {r["tag"]: r for r in ok(fields(hub, who, ref))["rows"]}


def test_the_fields_are_read_and_filled_only_once_the_question_is_answered(dms):  # noqa: F811
    hub = dms
    one = costs(hub)
    got = shown(hub, "sam", one)
    assert (got["rate"]["title"], got["rate"]["kind"], got["rate"]["state"]) == ("Rate", "a number", "empty") and "hourly rate" in got["rate"]["asks"]
    assert "record.fill_fields" in chat.offered(hub, "sam", one)
    before = file_of(hub, one)
    first = ok(fill(hub, "sam", one, VALUES))
    assert first["done"] is False and "Northside Dental (invented)" in first["question"] and file_of(hub, one) == before
    assert [c["tag"] for c in first["changes"]] == ["client", "rate"] and first["changes"][0]["was"] == ""
    other = ok(fill(hub, "sam", one, {**VALUES, "rate": "90"}, confirm=first["confirm"]))   # an answer to another question is none
    assert other["done"] is False and file_of(hub, one) == before
    versions = len(hub.record_history(M(hub, "sam"), one))
    ok(fill(hub, "sam", one, VALUES, confirm=first["confirm"]))
    assert "Northside Dental (invented)" in cell(file_of(hub, one), S1, "B2")
    assert len(hub.record_history(M(hub, "sam"), one)) == versions + 1 and hub.records.read(*one.split("/", 1))["meta"]["kept"]["model"] is True
    got = shown(hub, "sam", one)
    assert got["client"]["value"].count("Northside Dental (invented)") == 1 and got["client"]["value"] != "Northside Dental (invented)"   # framed
    assert "Nothing would change" in refused(fill(hub, "sam", one, {"rate": "85.5"}), "invalid")
    assert "not fields of" in refused(fill(hub, "sam", one, {"nothing": "x"}), "invalid")
    assert "Rate takes" in refused(fill(hub, "sam", one, {"rate": "a lot"}), "invalid")


def test_what_the_page_refuses_the_chat_refuses(dms, monkeypatch):  # noqa: F811
    hub = dms
    one = costs(hub)
    with monkeypatch.context() as m:
        m.setattr(hooks, "held_open", lambda *a: True)
        assert "is open in the editor" in refused(fill(hub, "sam", one, VALUES), "invalid")
    hub.add_member(M(hub, "rana"), {"id": "ned", "name": "Ned Roy", "kind": "person", "roles": []})
    assert "record.fill_fields" not in chat.offered(hub, "ned", one)
    res = fill(hub, "ned", one, VALUES)
    assert res["isError"] and "Northside" not in res["content"][0]["text"], res
    hub.update_record(M(hub, "sam"), one, {"template": True})
    assert "is a template" in refused(fill(hub, "sam", one, VALUES), "invalid")
    hub.update_record(M(hub, "sam"), one, {"template": False})
    hub.update_record(M(hub, "sam"), one, {"status": "review"})
    assert "record.fill_fields" not in chat.offered(hub, "sam", one)
    assert "in review is not edited" in refused(fill(hub, "sam", one, VALUES), "denied")
    private(hub, one, ["sam"])
    for res in (fields(hub, "liam", one), fill(hub, "liam", one, VALUES)):
        assert res["isError"] and "Costs" not in res["content"][0]["text"], res


def test_an_answer_holds_only_for_the_fields_as_they_were_shown(dms):  # noqa: F811
    hub = dms
    one = costs(hub)
    first = ok(fill(hub, "sam", one, {"rate": "90"}))
    other = ok(fill(hub, "sam", one, {"rate": "85.5"}))
    ok(fill(hub, "sam", one, {"rate": "85.5"}, confirm=other["confirm"]))   # the field holds other words now
    again = ok(fill(hub, "sam", one, {"rate": "90"}, confirm=first["confirm"]))
    assert again["done"] is False and "85.5" in (was := again["changes"][0]["was"]) and was != "85.5" and was in again["question"] and again["confirm"] != first["confirm"]


def test_a_part_that_brings_half_of_it_is_refused_in_words():
    with pytest.raises(ValueError, match="fill"):
        hooks.read_file_fill({"dms.fill": {"fields": lambda *a: None}}, "dms", "modules/dms")
