"""What #462 asks of a record's History: a cut value ends at a whole word and opens to the whole of it as plain text, then to what
changed when there was a value before; and every row that a person's or an agent's answer set going says whose answer it was. The
cells are drawn from plain rows, the answers walked on a loan of the workshop's equipment."""

import csv
import html
import io
import json
import re
from datetime import timedelta

import pytest

from conftest import M, item_for, set_access
from nova import export
from nova.history import NONE, actor_line, cut, short_form
from nova.live import live_of
from nova.web import assets
from nova.web.history_pages import HistoryPages
from nova.web.server import App
from test_history_page import _measured, row_
from test_history_rows import ann, made, rows, yard  # noqa: F401 - yard is a fixture

STORY = "The gate sticks in the cold and the latch needs oil. " * 8
LINES = "Bring the long ladder.\n\n  Two people <hold> it:\n" + "one at each side, " * 12 + "and nobody under it."
TERMS = "Kept dry, charged every night and returned with its case, its two leads and the card that says who had it last. " * 3


class Plain(HistoryPages):
    """The table's own HTML from plain rows: no organization, no database."""

    def who(self, mid, **_):
        return mid

    def _at(self, at):
        return at

    def linked_words(self, words, links):
        return html.escape(words)


def a_row(before: str, after: str, **more) -> dict:
    """A row as ``history_rows`` gives one of a long value: the cut words and the whole ones."""
    cut_ = cut if more.get("kind") == "comment" else short_form
    shown = (cut_(before) or NONE, cut_(after) or NONE)
    return {**row_(field="log", change="Log", before=shown[0], after=shown[1], full_before=before, full_after=after, by_line=False),
            "long": shown != (before or NONE, after or NONE), **more}


def cells(row: dict) -> tuple[str, str]:
    """The Initial value and End value cells of a row."""
    said = Plain()._history_row(row, repeat=False)
    return tuple(re.search(rf'<td class="hist-{side}">(.*?)</td>', said, re.S)[1] for side in ("before", "after"))


def whole(cell_: str) -> str | None:
    """The whole value a cell opens to, as plain text; None when it opens to none."""
    got = re.search(r'<div class="diff-text hist-whole">(.*?)</div>', cell_, re.S)
    return html.unescape(got.group(1)) if got else None


def opens(cell_: str) -> list[str]:
    return re.findall(r"<summary>(.*?)</summary>", cell_)


# ----------------------------------------------------------------------------------------------- the whole value
def test_a_cut_ends_at_a_whole_word_and_one_very_long_word_is_cut_itself():
    assert short_form(STORY) == "The gate sticks in the cold and the latch needs oil. The gate sticks in the…"
    assert short_form("a" * 78 + " end of it" + " and more" * 9) == "a" * 78 + "…"   # the word that ends where the cut falls is whole
    assert short_form("z" * 200) == "z" * 79 + "…"
    assert short_form("y" * 120) == "y" * 120 and short_form("one\ntwo") == "one…"


def test_a_long_text_written_where_there_was_none_opens_to_the_whole_of_it_and_no_difference():
    before, after = cells(a_row("", LINES))
    assert after.split("<details")[0] == "Bring the long ladder.…" and opens(after) == ["Show the whole value"]
    assert whole(after) == LINES and "&lt;hold&gt;" in after          # as it was written, its lines kept, nothing read as markup
    assert "<ins>" not in after and "Taken out" not in after and before == "—"


def test_a_changed_text_opens_to_the_whole_of_it_first_then_to_what_changed():
    newer = STORY.replace("latch", "hinge")
    before, after = cells(a_row(STORY, newer))
    assert opens(after) == ["Show the whole value"] and whole(after) == newer
    assert after.index("hist-whole") < after.index("Taken out") < after.index("<del>latch</del>")
    assert opens(before) == ["Show the whole value"] and whole(before) == STORY and "<del>" not in before   # the difference is told once
    keys = re.findall(r'data-key="([^"]+)"', before + after)
    assert len(keys) == len(set(keys)) == 2   # each opens and closes on its own


def test_a_long_text_cut_down_to_a_few_words_or_taken_out_can_still_be_read():
    before, after = cells(a_row(STORY, "It opens."))
    assert whole(before) == STORY and opens(after) == ["Show the difference"] and whole(after) is None   # it is all there already
    before, after = cells(a_row(STORY, ""))
    assert whole(before) == STORY and after == "—"


def test_a_table_opens_to_its_rows_and_then_to_the_rows_that_changed():
    before, after = cells(a_row("Item Bilge · Result Dry\nItem Rudder · Result Stiff", "Item Bilge · Result Dry\nItem Rudder · Result Free",
                                by_line=True))
    assert after.startswith("Item Bilge · Result Dry…") and whole(after) == "Item Bilge · Result Dry\nItem Rudder · Result Free"
    assert "<del>Item Rudder · Result Stiff</del>" in after and "<ins>Item Rudder · Result Free</ins>" in after


def test_a_short_value_and_a_hidden_one_have_nothing_to_open():
    assert cells(a_row("Stiff", "Free")) == ("Stiff", "Free")
    hidden = {**a_row("4417 " * 60, "9902 " * 60), "hidden": True, "before": "Hidden", "after": "Hidden"}   # were a row ever to carry them
    assert not any("<details" in c or "4417" in c or "9902" in c for c in cells(hidden))


def test_a_long_comment_opens_to_the_whole_of_it_and_a_short_one_does_not(yard):  # noqa: F811
    hub = yard
    ref = made(hub)
    live_of(hub).comment(ann(hub), ref, "Yes, today.")
    live_of(hub).comment(ann(hub), ref, LINES)
    short, long = rows(hub, "ann", ref, kind="comment")
    assert cells(short) == ("—", "Yes, today.")
    after = cells(long)[1]
    assert opens(after) == ["Show the whole comment"] and whole(after) == LINES and "<ins>" not in after


# ------------------------------------------------------------------------------------------------ on a wide and a narrow screen
OPENED = """(() => {
  const cells = [...document.querySelectorAll(".history-table details.hist-diff")];
  for (const d of cells) d.open = true;
  const box = document.querySelector(".hist-after .hist-whole"), wide = document.documentElement.clientWidth;
  getSelection().selectAllChildren(box);
  return {text: String(getSelection()), high: box.getBoundingClientRect().height,
          past: cells.filter((d) => d.getBoundingClientRect().right > wide + 1 || d.querySelector(".diff-text").scrollWidth > d.clientWidth + 1).length,
          stacked: getComputedStyle(document.querySelector(".history-table tbody tr")).display === "block",
          sideways: document.documentElement.scrollWidth > wide + 1};
})()"""


@pytest.mark.integration   # a browser
@pytest.mark.parametrize("width", [1440, 390])
def test_the_whole_value_opens_in_its_place_and_is_copied_with_its_lines_on_a_wide_and_a_narrow_screen(width):
    script = assets.JS.replace("</script", "<\\/script")   # the app's own: it stacks each row on a narrow screen
    head = "".join(f"<th scope='col'>{x}</th>" for x in ("Date", "Actor", "Change", "Initial value", "End value"))
    long = LINES + "\n" + "w" * 300
    page = (f"<div class='tablewrap'><table class='history-table'><thead><tr>{head}</tr></thead>{Plain()._history_group([a_row(STORY, long)])}"
            f"</table></div><script>{script}</script>")
    got = _measured(page, OPENED, (width, 1200))
    assert got["text"].rstrip("\n") == long
    assert got["stacked"] is (width < 640) and got["high"] > 60 and got["past"] == 0 and not got["sideways"], got


# --------------------------------------------------------------------------------------------- whose answer a row follows
LOAN = {
    "id": "Loan", "label": "Loan", "plural": "Loans", "scheme": "workshop-visits", "title": "{title}",
    "field": [{"name": "title", "label": "Title", "required": True}, {"name": "terms", "label": "Terms", "type": "text"},
              {"name": "lent_on", "label": "Lent on", "type": "date"}, {"name": "note", "label": "Note"},
              {"name": "status", "label": "Status", "type": "choice", "choices": ["asked", "lent", "checked", "out", "back"]}],
    "lifecycle": {"field": "status", "initial": "asked", "abandoned": {s: s for s in ("asked", "lent", "checked", "out")}, "transition": []}}


def _set(sid: str, **values) -> dict:
    return {"id": sid, "title": f"Write {sid}", "action": "record.update", "params": {"set": values}}


LEND = {
    "id": "lend", "title": "Lend equipment", "record": "Loan", "start": {"to": "asked"},
    "state": [
        {"id": "asked", "label": "Asked", "work": [{"id": "hand", "title": "Hand it over", "kind": "task",
                                                    "fields": [{"name": "done", "type": "boolean"}]}]},
        {"id": "lent", "label": "Lent", "work": [{"id": "look", "title": "Look it over", "kind": "gate", "signer": "person",
                                                  "meaning": "I looked it over"}]},
        {"id": "checked", "label": "Checked", "work": [{"id": "sort", "title": "Sort the papers", "kind": "task", "risk": "low",
                                                        "skill": "workshop-reading-triage"}]},
        {"id": "out", "label": "Out", "work": [{"id": "wait", "title": "Wait three days", "kind": "wait", "for": "3d"}]},
        {"id": "back", "label": "Back", "tone": "done", "terminal": True}],
    "edge": [
        {"id": "handed", "from": "asked", "to": "lent", "do": [_set("terms", terms=TERMS), _set("lent-on", lent_on="{{run.today}}")]},
        {"id": "looked", "from": "lent", "to": "checked", "do": [_set("seen", note="Looked over"), _set("seen-again", note="Looked over twice")]},
        {"id": "unfit", "from": "lent", "to": "asked"},
        {"id": "sorted", "from": "checked", "to": "out", "do": [_set("one", note="Sorted"), _set("two", note="Sorted and filed")]},
        {"id": "waited", "from": "out", "to": "back", "do": [_set("late", note="Its time is up")]}]}
SWEEP = {
    "id": "lend-sweep", "title": "Mark what is back", "record": "Loan",
    "trigger": {"schedule": "daily 07:00", "for_each": "Loan", "where": "record.status == 'back' and record.note != 'Swept'"},
    "start": {"label": "It is back", "do": [{**_set("mark", note="Swept"), "params": {"ref": "{{run.record}}", "set": {"note": "Swept"}}}]}}


@pytest.fixture
def loans(hub, frozen_clock):
    rana, amara = M(hub, "rana"), M(hub, "amara")

    def kept(doc):
        hub.approve(amara, "type", "Loan", hub.propose("type", rana, json.dumps(doc), "loans")["version"])

    def runs(doc):
        hub.approve_workflow(amara, doc["id"], hub.propose_workflow(rana, json.dumps(doc), "loans")["version"])
    kept(LOAN)
    runs(LEND)
    set_access(hub, "lend", start=["workshop-technician"], exits={
        "handed": ["workshop-front-desk"], "looked": ["workshop-technician"], "unfit": ["workshop-technician"], "sorted": ["workshop-service-assistant"]})
    kept({**LOAN, "workflow": {"id": "lend", "when": "record.status != 'back'"}})
    runs(SWEEP)
    return hub


def test_every_row_an_answer_set_going_names_who_gave_it_and_what_a_wait_or_the_clock_set_going_names_no_one(loans, frozen_clock):
    hub = loans
    amara, jo, agent = M(hub, "amara"), M(hub, "jo"), M(hub, "service-admin-agent")
    ref = f"Loan/{hub.create_record(M(hub, 'liam'), 'Loan', {'title': 'Torque wrench'})['id']}"   # (whoever starts it decides nothing)
    run = hub.db.runs.find_one({"workflow_id": "lend", "record": ref})
    hub.engine.complete(jo, item_for(hub, run, "hand"), {"done": True})
    hub.engine.decide(amara, item_for(hub, run, "look"), "looked")
    hub.engine.complete(agent, item_for(hub, run, "sort"), {"category": "normal", "rationale": "All there"})
    hub.engine.tick(frozen_clock + timedelta(days=4))
    hub.engine.tick(frozen_clock + timedelta(days=5))
    got = [r for r in hub.history_rows(amara, ref) if r["actor"]["kind"] == "automation" and r["kind"] in ("move", "field")]
    said = {}
    for r in got:
        said.setdefault((r["actor"]["via"] or {}).get("id"), []).append((r["kind"], r["change"], r["after"]))
    # the task: the move, the long text and the date, as in the issue's example
    assert ("move", "Status", "Lent") in said["jo"] and {c for _, c, _ in said["jo"]} == {"Status", "Terms", "Lent on"}
    # the decision and the agent's answer: the move and both automations
    assert [x[1:] for x in said["amara"] if x[0] == "move"] == [("Status", "Checked")]
    assert {a for k, _, a in said["amara"] if k == "field"} == {"Looked over", "Looked over twice"}
    assert [x[1:] for x in said["service-admin-agent"] if x[0] == "move"] == [("Status", "Out")]
    assert {a for k, _, a in said["service-admin-agent"] if k == "field"} == {"Sorted", "Sorted and filed"}
    # three days later the wait ran out, and the next morning's sweep: nobody's
    assert {a for *_, a in said[None]} == {"Back", "Its time is up", "Swept"} and set(said) == {"jo", "amara", "service-admin-agent", None}
    moved = next(r for r in got if r["after"] == "Lent")
    assert actor_line(moved["actor"]) == "the Lend equipment workflow after Jo Tremblay’s move"
    # who wrote a version is another question, and is answered as it was: a decision wrote nothing
    by = {v["data"].get("note"): hub.writers_of(v) for v in hub.db.record_versions.find({"type": "Loan", "id": ref.split("/")[1]})}
    assert not any("amara" in w for note, w in by.items() if note in ("Looked over", "Looked over twice")), by


def test_the_page_and_the_export_name_the_same_person_on_all_three_rows(loans):
    hub = loans
    amara, jo = M(hub, "amara"), M(hub, "jo")
    ref = f"Loan/{hub.create_record(amara, 'Loan', {'title': 'Torque wrench'})['id']}"
    run = hub.db.runs.find_one({"workflow_id": "lend", "record": ref})
    hub.engine.complete(jo, item_for(hub, run, "hand"), {"done": True})
    said = list(csv.reader(io.StringIO(export.history(hub, amara, ref).body.decode("utf-8-sig"))))
    assert [r[1] for r in said if r[4] in ("Status", "Terms", "Lent on")] == ["the Lend equipment workflow after Jo Tremblay’s move"] * 3
    assert next(r for r in said if r[4] == "Terms")[6] == TERMS   # and the whole value
    page = App(hub, dev=False)._history_panel(amara, hub.record_type("Loan"), ref, {})
    assert page.count("after Jo Tremblay’s move") == 3
