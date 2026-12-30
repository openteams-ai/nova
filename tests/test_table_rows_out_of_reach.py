"""A table's row about a record the reader may not open (nova/visibility.py ``row_shown``): its words are about that record, so it is not
shown to them. A page and a history leave it out and the page says that there are some, not how many; a table only a workflow writes is
without it wherever the record is read. The organization is the neutral yard of ``test_package_folder``."""
import json
import re

import pytest

from conftest import M
from nova import export, history, mcp, schema, type_changes
from nova import reach as reachmod
from nova.hub import Denied, Invalid
from nova.web.server import App
from test_package_folder import BINDER, binder, leaf, ref, yard  # noqa: F401 - yard is a fixture
from test_page_of_a_record_that_holds_others import AUTO, _with, page, put_type

WORK = """[[field]]
name = "work"
label = "Work to do"
type = "table"
[[field.column]]
name = "leaf"
label = "Leaf"
type = "reference"
target = ["Leaf"]
[[field.column]]
name = "about"
label = "About"
type = "string"
[[field.column]]
name = "words"
label = "Words"
type = "text"
"""
NOTED = WORK.replace('type = "table"\n', 'type = "table"\nby = "workflow"\n', 1)   # only its workflow writes it


@pytest.fixture
def closed(monkeypatch) -> list[str]:
    """The records finn may not open: add to it."""
    hidden, real = [], reachmod.Reach.kept_by

    def kept_by(self, rec):
        named = rec if isinstance(rec, str) else f"{(rec or {}).get('resourceType')}/{(rec or {}).get('id')}"
        return "unlisted" if (self.member or {}).get("id") == "finn" and named in hidden else real(self, rec)
    monkeypatch.setattr(reachmod.Reach, "kept_by", kept_by)
    return hidden


def rows(a: dict, shut: dict) -> list[dict]:
    return [{"leaf": {"reference": ref(a)}, "words": "Mend the open one."}, {"leaf": {"reference": ref(shut)}, "words": "Mend the shut one."},
            {"about": ref(shut), "words": "Named in words."}, {"words": "Sweep the yard."}]


def says_nothing_of(shut: dict, text: str) -> bool:
    return not any(x in text for x in ("Shut leaf", "Mend the shut one", "Named in words", ref(shut)))


def test_a_row_about_a_record_the_reader_may_not_open_is_left_out_and_it_is_said_that_there_are_some(yard, closed):  # noqa: F811
    """A table people fill in. Undo: keep every row (``rows = every``)."""
    h = yard
    put_type(h, _with(BINDER, WORK), "Binder")
    first = binder(h)
    a, shut = leaf(h, first, "Open leaf"), leaf(h, first, "Shut leaf")
    b = binder(h, "Work list", work=rows(a, shut))
    closed.append(ref(shut))
    table = lambda who: re.search(r"<th[^>]*>Work to do</th>(?:</tr><tr[^>]*>)?<td[^>]*>(.*?)</td></tr>(?=<tr[^>]*><th|</table>)", page(h, b, who), re.S).group(1)   # noqa: E731
    every = table("una")
    assert "Shut leaf" in every and "Named in words." in every and "not shown" not in every
    some = table("finn")
    assert "Mend the open one." in some and "Sweep the yard." in some and says_nothing_of(shut, some)
    assert some.count("Rows about records you may not open are not shown.") == 1
    rt, rec = h.record_type("Binder"), h.records.read("Binder", b["id"])
    lines = lambda who: "\n".join(history.value_lines(h, M(h, who), rec, rt.field("work"), rt, strict=True))   # noqa: E731 - as its history says it
    assert "Named in words" in lines("una") and "Sweep the yard" in lines("finn") and says_nothing_of(shut, lines("finn"))
    # a read of it is whole: a person saves the table back, and would take out what they were not shown
    assert h.read_record(M(h, "finn"), ref(b))["work"] == h.records.read("Binder", b["id"])["work"]
    closed.append(ref(a))
    h.records.update("Binder", b["id"], {**h.records.read("Binder", b["id"]), "work": rows(a, shut)[:1]})
    assert table("finn") == '<p class="muted small">Rows about records you may not open are not shown.</p>'


@pytest.fixture
def noted(yard, closed):  # noqa: F811
    """A binder whose workflow notes work in a table, twice: the second time the shut leaf's row says something else."""
    h = yard
    put_type(h, _with(BINDER, NOTED), "Binder")
    first = binder(h)
    a, shut = leaf(h, first, "Open leaf"), leaf(h, first, "Shut leaf")
    b = binder(h, "Work list")
    h.update_record(AUTO, ref(b), {"work": [*rows(a, shut)[:1], {"about": ref(shut), "words": "Named in words before."}]})
    h.update_record(AUTO, ref(b), {"work": rows(a, shut)})
    closed.append(ref(shut))
    return h, b, a, shut


def test_every_reading_of_a_table_only_a_workflow_writes_is_without_the_row_and_says_so(noted):
    """Undo: hand the record out as it is (``redact`` without ``_open_rows``)."""
    h, b, a, shut = noted
    finn, una, rt = M(h, "finn"), M(h, "una"), h.record_type("Binder")

    def web(path, who):
        code, _, body = App(h, dev=True).handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
        assert code == 200, (path, body[:300])
        return body.decode()

    def ways(who) -> dict[str, str]:
        me = M(h, who)
        rec = h.read_record(me, ref(b))
        versions = [v["version"] for v in h.record_history(me, ref(b))]
        return {"read": json.dumps(rec), "versions": json.dumps([v["data"] for v in h.record_history(me, ref(b))], default=str),
                "history": json.dumps(h.history_rows(me, ref(b)), default=str), "api": web(f"/api/records/{ref(b)}", who), "page": page(h, b, who),
                "compare": web(f"/records/{ref(b)}/compare?a={versions[-1]}&b={versions[0]}", who),
                "tool": json.dumps(mcp.call_tool(h, "organization", me, "read_binder", {"id": b["id"]}), default=str),
                "search": json.dumps(h.search_records(me, "Binder"), default=str)}
    for way, text in ways("una").items():
        assert "Named in words" in text, way
    for way, text in ways("finn").items():
        assert "Sweep the yard" in text and says_nothing_of(shut, text), way
    rec = h.read_record(finn, ref(b))
    assert rec["meta"]["rows_left_out"] == ["work"] and "rows_left_out" not in h.read_record(una, ref(b))["meta"]
    assert "Rows about records you may not open are not shown." in page(h, b, "finn")
    said = lambda who: dict(export.record_rows(h, M(h, who), rt, h.read_record(M(h, who), ref(b))))["Work to do"]   # noqa: E731
    assert said("una") == "4 rows" and said("finn") == "2 rows; some not shown: about records you may not open"
    assert schema.holds({"meta": {"rows_left_out": ["work"]}, "work": []}, rt.field("work")) and not schema.holds({"work": []}, rt.field("work"))


def test_a_search_and_its_count_do_not_find_a_record_by_a_row_its_reader_is_not_shown(noted):
    """Undo: ``_found_by_rows_unseen`` gives nothing."""
    h, b, a, shut = noted
    other = binder(h, "Named in words on its cover")

    def found(who, text, rtype="Binder", **how):
        me = M(h, who)
        got = [r["id"] for r in h.search_records(me, rtype, text=text, **how)]
        assert rtype is None or h.count_records(me, rtype, text=text, **how) == len(got)
        return set(got)
    for how in ({}, {"as_seen": True}):
        assert found("una", "named words", **how) == {b["id"], other["id"]} and found("finn", "named words", **how) == {other["id"]}
        assert found("finn", "sweep yard", **how) == {b["id"]} == found("finn", "mend open", **how)   # what it still shows finds it
    assert b["id"] in found("una", "named words", None) and b["id"] not in found("finn", "named words", None)
    assert [r["id"] for r in h.search_records(M(h, "finn"), "Binder", text="named words", limit=1)] == [other["id"]]   # a page is full
    link = {"rel": "beside", "to": ["Binder"]}                                                                       # what a link may point at, found by a word
    choices = lambda who: {k for k, _ in App(h)._link_choices(M(h, who), h.record_type("Leaf"), ref(a), link, "named words")}   # noqa: E731
    assert choices("una") == {ref(b), ref(other)} and choices("finn") == {ref(other)}


def test_a_record_sent_back_as_it_was_read_keeps_the_rows_its_reader_was_not_shown(noted):
    """Undo: ``rows_put_back`` out of ``Hub.update_record``: the save is refused, as a change only a workflow makes."""
    h, b, a, shut = noted
    finn = M(h, "finn")
    whole = h.records.read("Binder", b["id"])["work"]
    rec = {k: v for k, v in h.read_record(finn, ref(b)).items() if k not in ("meta", "id", "resourceType")}
    assert len(rec["work"]) == 2
    h.update_record(finn, ref(b), {**rec, "title": "Work list, spring"})
    now = h.records.read("Binder", b["id"])
    assert now["title"] == "Work list, spring" and now["work"] == whole and "rows_left_out" not in now["meta"]
    with pytest.raises(Denied):   # a change of it is still only the workflow's
        h.update_record(finn, ref(b), {"work": rec["work"][:1]})


# ------------------------------------------------------------------------------------------------ a column that only links to a record
LINKED = WORK.replace('name = "leaf"\n', 'name = "leaf"\nrow_link = true\n', 1)


@pytest.fixture(params=["by its workflow", "by people"])
def linked(yard, closed, request):  # noqa: F811
    """A binder with a table of topics, each linking the leaf that came of it: finn may not open one of these leaves."""
    h, theirs = yard, request.param == "by its workflow"
    put_type(h, _with(BINDER, LINKED.replace('type = "table"\n', 'type = "table"\nby = "workflow"\n', 1) if theirs else LINKED), "Binder")
    first = binder(h)
    a, shut = leaf(h, first, "Open leaf"), leaf(h, first, "Shut leaf")
    b = binder(h, "Topics")
    before = [{"leaf": {"reference": ref(a)}, "words": "Paint the bow."}, {"words": "Rig the mast."}]
    after = [before[0], {**before[1], "leaf": {"reference": ref(shut)}}, {"about": ref(shut), "words": "Named in words."}]
    for now in (before, after[:2], after):
        h.update_record(AUTO, ref(b), {"work": now})
    closed.append(ref(shut))
    return h, b, a, shut, theirs


def test_a_row_that_only_links_to_a_record_stays_without_the_link_wherever_it_is_shown(linked):
    """Undo: the cells that ``row_shown`` takes out; then ``row_link`` in ``row_refs``, by which the row itself goes."""
    h, b, a, shut, theirs = linked
    key, rt, me = h.key_of(ref(shut)), h.record_type("Binder"), M(h, "finn")

    def web(path, who):
        code, _, body = App(h, dev=True).handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
        assert code == 200, (path, body[:300])
        return body.decode()
    last = h.record_history(M(h, "una"), ref(b))[0]["version"]

    def ways(who) -> dict[str, str]:
        who_ = M(h, who)
        got = {"history": json.dumps([(r["before"], r["after"], r.get("full_before"), r.get("full_after"), r.get("links")) for r in h.history_rows(who_, ref(b))], default=str),
               "compare": web(f"/records/{ref(b)}/compare?a={last - 3}&b={last}", who),
               "table": "\n".join(history.value_lines(h, who_, h.records.read("Binder", b["id"]), rt.field("work"), rt, strict=True)),
               "page": page(h, b, who)}
        if theirs:   # a read is without it only where nobody saves the table back
            got |= {"read": json.dumps(h.read_record(who_, ref(b))), "api": web(f"/api/records/{ref(b)}", who),
                    "versions": json.dumps([v["data"] for v in h.record_history(who_, ref(b))], default=str),
                    "tool": json.dumps(mcp.call_tool(h, "organization", who_, "read_binder", {"id": b["id"]}), default=str),
                    "search": json.dumps(h.search_records(who_, "Binder", text="mast"), default=str)}
        return got
    for way, text in ways("una").items():
        assert "Rig the mast." in text and (ref(shut) in text or "Shut leaf" in text), way
    for way, text in ways("finn").items():
        assert "Rig the mast." in text and (ref(a) in text or "Open leaf" in text), way               # its other links are there
        assert says_nothing_of(shut, text) and key not in text, way
    assert "Rows about records you may not open are not shown." in page(h, b, "finn")          # the row that names it in words, and no other
    small = web(f"/records/{ref(b)}/compare?a={last - 2}&b={last - 1}", "finn")                         # where the link alone was written, nothing changed
    assert "These two versions say the same." in small and "Work to do" not in small
    if theirs:
        rec = h.read_record(me, ref(b))
        assert rec["work"] == [{"leaf": {"reference": ref(a)}, "words": "Paint the bow."}, {"words": "Rig the mast."}]
        assert rec["meta"]["rows_left_out"] == ["work"]
        assert dict(export.record_rows(h, me, rt, rec))["Work to do"] == "2 rows; some not shown: about records you may not open"


def test_a_link_left_out_of_a_row_is_not_said_not_found_and_not_lost(yard, closed):  # noqa: F811
    """Undo: ``rows_whole`` always true in ``_found_by_rows_unseen``; then ``rows_put_back`` out of ``Hub.update_record``."""
    h = yard
    put_type(h, _with(BINDER, LINKED.replace('type = "table"\n', 'type = "table"\nby = "workflow"\n', 1)), "Binder")
    shut, b = leaf(h, binder(h), "Shut leaf"), binder(h, "Topics")
    h.update_record(AUTO, ref(b), {"work": [{"leaf": {"reference": ref(shut)}, "words": "Rig the mast."}]})
    closed.append(ref(shut))
    finn, whole = M(h, "finn"), h.records.read("Binder", b["id"])["work"]
    rec = h.read_record(finn, ref(b))
    assert rec["work"] == [{"words": "Rig the mast."}] and "rows_left_out" not in rec["meta"]
    assert "may not open" not in page(h, b, "finn")
    for who, found in (("una", [b["id"]]), ("finn", [])):
        me = M(h, who)
        assert [r["id"] for r in h.search_records(me, "Binder", text=shut["id"])] == found and h.count_records(me, "Binder", text=shut["id"]) == len(found)
        assert [r["id"] for r in h.search_records(me, "Binder", text="mast")] == [b["id"]]
    h.update_record(finn, ref(b), {k: v for k, v in rec.items() if k not in ("meta", "id", "resourceType")} | {"title": "Topics, spring"})
    now = h.records.read("Binder", b["id"])
    assert now["title"] == "Topics, spring" and now["work"] == whole


def test_only_a_column_that_refers_to_a_record_may_say_the_row_only_links_to_it(yard):  # noqa: F811
    """Undo: the check in ``schema._spec``."""
    def refused(fields: str) -> str:
        with pytest.raises(Invalid) as e:
            yard.propose("type", M(yard, "una"), _with(BINDER, fields), "files on them")
        return str(e.value.problems)
    for bad in (WORK.replace('name = "words"\n', 'name = "words"\nrow_link = true\n'), '[[field]]\nname = "one"\ntype = "reference"\ntarget = ["Leaf"]\nrow_link = true\n'):
        assert "row_link is for a column of a table that refers to a record" in refused(bad)
    assert "row_link is true or false" in refused(LINKED.replace("row_link = true", 'row_link = "yes"'))
    old, new = (yard.draft_type(_with(BINDER, x)) for x in (WORK, LINKED))
    assert "column Leaf: whether a row is about the record it refers to" in str(type_changes.compare(old, new).changed["work"])   # who approves it is told
