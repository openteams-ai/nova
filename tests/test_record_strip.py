"""The workflow strip of a record's page (#610): the stages in a line, one sentence on what the record waits for, and at the
right, together, what this person may do now, the main one last. A next move that can't be made yet stays there, greyed, with
why; what a step asks is a press away; with nothing for this person, it says so."""
import html
import re

import pytest

from conftest import M, tree_org, visit_run
from dmstree import doc, folder, pdf, ref, space
from nova.web import assets
from nova.web.server import App
from test_main_move import BY_HAND, in_force, kite, move
from test_record_head import TOKENS, ask, menu, site, top, words  # noqa: F401 - site is a fixture

from chrome_helper import chrome_tab


# ---- in plain words, with no organization
def test_why_a_move_can_t_be_made_yet_is_one_line_and_a_long_reason_is_folded_after_its_first_sentence():
    said = App._why_not_yet
    assert said("Send it", "it has no file yet") == ("Send it: it has no file yet.", "")
    assert said("Send it", "Can't send it while it is empty.") == ("Can't send it while it is empty.", "")
    long = "it has no file yet. " + "Attach the file it is about before it is sent, or write it here. " * 4
    first, rest = said("Send it", long)
    assert first == "Send it: it has no file yet." and rest.startswith("Attach the file") and rest.endswith("here.")
    button, line = App._not_yet_html(App, 3, "Send <it>", long)
    assert 'aria-disabled="true" aria-describedby="wfs-why-3"' in button and " disabled" not in button    # the keyboard still reaches it
    assert "Send &lt;it&gt;" in button and '<p id="wfs-why-3">' in line and "<details>" in line


def test_a_wait_reads_as_a_sentence_and_says_wait_once():
    says = App._wait_says
    assert says("waiting: Wait for the parts; waiting: Wait for the form") == "Waiting for the parts; waiting for the form."
    assert says("waiting: Paint is dry") == "Waiting: Paint is dry." and says("waiting until 2026-12-14") == "Waiting until 2026-12-14."
    assert says("waiting: In force until its review", settled=True) == "In force until its review."


def test_the_grey_strip_has_no_line_round_it():
    rule = re.search(r"\.wf-strip\{([^}]*)\}", assets.CSS).group(1)
    assert "background:var(--header)" in rule and "border:" not in rule


# ---- on the page
def strip(hub, at, who="amara"):
    page = ask(hub, "GET", App(hub, dev=False).record_href(at), who=who)[2]
    return page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]


def stages(part):
    return re.findall(r'<li class="wfs-(past|now|future)".*?<span class="loz[^"]*">([^<]*)</span>', part)


def buttons(part):
    """The strip's buttons in order: (its words, whether it is filled, whether it is greyed)."""
    return [(words(x[2]).rstrip("…"), "primary" in x[1], "aria-disabled" in x[1])
            for x in re.findall(r"<(a|button) ([^>]*(?:btn|secondary|primary)[^>]*)>(.*?)</\1>", part, re.S)]


def test_work_someone_else_has_is_said_once_with_its_time_and_that_nothing_waits_for_this_reader(hub):
    part = strip(hub, hub.engine.run(visit_run(hub)["id"])["record"])
    said = words(part)
    assert re.search(r"Waiting for the Documentation assistant agent: Draft the note , due \d{4}-\d\d-\d\d \d\d:\d\d \.", said), said
    assert said.count("Draft the note") == 1 and "Due in" not in said and "Nothing is waiting for you." in said
    assert buttons(part) == [] and "wfs-acts" not in part and "badge" not in part      # not late: nothing in colour


def test_what_is_late_or_urgent_is_marked_and_the_holder_reads_that_it_is_theirs(hub):
    app, sam = App(hub, dev=False), M(hub, "sam")
    item = {"id": "i", "kind": "task", "status": "claimed", "claimed_by": "sam", "assignee": "sam", "due_at": "2020-01-02T10:00:00Z", "priority": "urgent"}
    mine, theirs = (words(app._waits_for(item, "<b>Write it</b>", True, me)) for me in (sam, M(hub, "amara")))
    assert mine.startswith("Yours: Write it , due 2020-01-02") and "Urgent" in mine and "Overdue" in mine
    assert theirs.startswith("Waiting for") and "Sam" in theirs


@pytest.fixture
def notes_doc(hub):
    tree_org(hub)
    where = ref(folder(hub, "sam", "Drafts", ref(space(hub, "Projects"))))
    return hub, where


def test_a_next_move_that_can_t_be_made_yet_is_greyed_with_why_and_is_the_main_one_once_it_can(notes_doc):
    hub, where = notes_doc
    part = strip(hub, ref(doc(hub, "sam", "Field notes", where)), "sam")
    assert buttons(part) == [("Send for review", False, True)]
    why = re.search(r'aria-describedby="(wfs-why-\d+)"', part).group(1)
    line = re.search(rf'<p id="{why}">(.*?)</p>', part).group(1)
    assert line.startswith("Send for review: it has no file yet") and "Yours: " in words(part)
    how = part.split('<details class="wfs-how">', 1)[1]                               # what the step asks: folded, not printed
    assert "How this step works" in how and "Write or revise the document" in how and "Write or revise the document" not in part.split("<details", 1)[0]
    part = strip(hub, ref(doc(hub, "sam", "Other notes", where, ("Notes.pdf", pdf("one")))), "sam")
    assert buttons(part) == [("Send for review", True, False)] and "wfs-why" not in part


def test_the_moves_are_together_with_the_main_one_last_and_what_sets_it_aside_is_no_stage_ahead(hub):
    me = in_force(hub, kite([{**t, "main": True} if t["label"] == "Fly it" else t for t in BY_HAND]))
    at = f"Kite/{hub.create_record(me, 'Kite', {'title': 'Red'})['id']}"
    hub.update_record(me, at, {"status": "built"})
    part = strip(hub, at)
    assert buttons(part) == [("Show it", False, False), ("It tore", False, False), ("Fly it", True, False)]
    assert "<button" not in part.split("</ol>", 1)[0]                                 # none is on a stage
    assert ("now", "Built") in stages(part) and "Aside" not in dict(map(reversed, stages(part)))
    assert "Put it aside" in menu(top(hub, at)) and "Put it aside" not in part


def test_a_move_by_hand_the_record_is_not_ready_for_is_greyed_only_for_who_may_make_it(hub, checks_from_before):
    moves = [move("planned", "built", "Build it", check=[{"must": "record.title != 'Red'", "message": "it has no sail yet"}]), *BY_HAND[1:]]
    me = in_force(hub, kite(moves))
    at = f"Kite/{hub.create_record(me, 'Kite', {'title': 'Red'})['id']}"
    part = strip(hub, at)
    assert buttons(part) == [("Build it", False, True)] and "Build it: it has no sail yet." in part and "Nothing is waiting" not in part
    assert hub.may_read(M(hub, "sam"), "Kite") and buttons(strip(hub, at, who="sam")) == []


@pytest.mark.integration   # a browser
def test_the_strip_reads_on_a_desktop_and_a_phone_and_keeps_to_the_tokens(notes_doc, site):  # noqa: F811
    hub, where = notes_doc
    at = ref(doc(hub, "sam", "Field notes", where))
    for wide in (1280, 390):
        with chrome_tab(f"{site}/records/{at}", cookie=("nova_as", "sam"), window=(wide, 800)) as (_, _, run):
            got = run("""(() => { const box = (s) => { const b = document.querySelector(s).getBoundingClientRect(); return [b.left, b.right, b.top, b.bottom]; };
              const b = document.querySelector('.wfs-acts button'); b.focus();
              return { where: box('.wfs-where'), acts: box('.wfs-acts'), button: box('.wfs-acts button'), on: document.activeElement === b,
                       strip: box('.wf-strip'), page: document.documentElement.scrollWidth, inner: innerWidth }; })()""")
            off = run(TOKENS)["off"]
        assert got["page"] <= got["inner"] and got["on"] and off == [], (got, off)
        if wide == 1280:
            assert got["acts"][0] >= got["where"][1] and got["acts"][1] <= got["strip"][1], got   # at the right, beside the words
        else:
            assert got["acts"][2] >= got["where"][3] and got["button"][3] - got["button"][2] >= 44, got   # under them, for a thumb
