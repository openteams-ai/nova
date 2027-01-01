"""The page of several definitions proposed as one change (``/define/together/<id>``, issue #448): what each changes, worked out
as if all of them were in force, one Approve and one Decline for the whole, and a link to it from each one's own page and from
the list of what waits. Walked on the equipment loan of tests/test_check_together.py."""
import copy
import re

import pytest

from conftest import M
from nova.web.server import App
from test_check_together import FLOW, LOAN, in_force, kept, loans, pair, with_field
from test_flow_view_in_browser import SCRIPT, served
from test_owner_alone_pages import has_button, sign_in
from test_propose_together import KEYS, nothing_in_force, proposed, statuses
from test_web import call, server, token  # noqa: F401 - server is a fixture

OWN = {"type": "/define/types/EquipmentLoan", "workflow": "/workflows/equipment-loan", "screen": "/define/screens/loan-short"}


def page(hub, server, tid, who="amara"):  # noqa: F811
    code, html = call(server, "GET", f"/define/together/{tid}", token(hub, who))
    assert code == 200, html
    return html[html.index("<main"):]


def actions(html):
    """Where the page's forms go, but a preview's, which go nowhere."""
    return [x for x in re.findall(r'<form method="post" action="([^"]+)"', html) if not x.startswith("/learn/")]   # "Not now" beside "Learn this"


def section(html, kind, did):
    """One definition of the change, as the page shows it."""
    return html[html.index(f'id="{kind}-{did}"'):].split("</section><section class=\"section\"")[0].split('id="decide"')[0]


def test_the_page_shows_each_definition_and_one_decision_for_all_of_them(hub, server):  # noqa: F811
    tid = proposed(hub)
    html = page(hub, server, tid)
    assert ("A change to the Equipment loan record type, the Short form screen and the Lend equipment workflow</h1>") in html
    assert "Note: to lend tools" in html and "from-chat" not in html
    places = [html.index(f'<section class="section" id="{k}-{d}">') for k, d in KEYS] + [html.index('id="decide"')]
    assert places == sorted(places)
    loan, short, flow = (section(html, k, d) for k, d in KEYS)
    assert "Preview: create an equipment loan" in loan and "<details><summary>Changes to the text</summary>" in loan
    assert "No version is in force: everything in this one is new." in flow
    assert 'data-wf-view="set-equipment-loan-boot"' in flow and "<details><summary>The text, line by line</summary>" in flow
    assert "Short form" in short and '<pre class="diff">' in short
    assert actions(html) == [f"/define/together/{tid}/approve", f"/define/together/{tid}/withdraw"]
    assert html.count("Approve and sign") == html.count(">Decline</button>") == 1


def test_nothing_is_warned_of_that_the_others_of_the_change_answer(hub, server):  # noqa: F811
    tid = proposed(hub)
    before = kept(hub)
    assert any("Nobody may take" in n for n in hub.agent_impact("equipment-loan", 1))   # checked on its own, it is
    html = page(hub, server, tid)
    for false in ("Nobody may take", "nobody may move", "is not a record type", "names no workflow", "is not in force",
                  "Nobody takes"):
        assert false not in html, false
    loan = section(html, "type", "EquipmentLoan")   # its states are those of the workflow proposed with it
    assert 'The states of its workflow, <a href="/workflows/equipment-loan">Lend equipment</a>.' in loan
    assert [s in loan for s in ("Asked for", "Lent", "Back")] == [True] * 3
    after = kept(hub)
    assert (after[0], after[2], after[3]) == (before[0], before[2], before[3]) and nothing_in_force(hub)


def test_what_changes_is_told_from_what_is_in_force_and_not_from_the_change_itself(hub, server):  # noqa: F811
    loans(hub)
    loan = with_field(LOAN, "item", "thing")
    loan["field"][1]["required"] = True
    flow = with_field(FLOW, "item", "thing")
    flow["state"][1]["label"] = "Out on loan"
    html = page(hub, server, proposed(hub, pair(loan, flow)))
    said = section(html, "type", "EquipmentLoan")
    assert "Compared with v1, the version in force" in said and "Changed: now required" in said
    assert "<h4>Removed fields</h4><ul><li>Item " in said
    assert "Stage Lent is now called Out on loan." in section(html, "workflow", "equipment-loan")
    assert "Out on loan" in said[said.index('<ol class="wfs'):said.index("</ol>")]


@pytest.mark.parametrize("kind", ["type", "screen", "workflow"])
def test_the_own_page_of_each_links_to_the_whole_and_decides_nothing(hub, server, kind):  # noqa: F811
    tid = proposed(hub)
    _, html = call(server, "GET", OWN[kind], token(hub, "amara"))
    assert f'href="/define/together/{tid}">See the whole change</a>' in html
    assert "Approve and sign" not in html and not [a for a in actions(html) if a.endswith(("/approve", "/withdraw"))]
    assert "Nobody may take" not in html and "is not a record type" not in html


def test_the_waiting_list_has_one_entry_for_the_change(hub, server):  # noqa: F811
    tid = proposed(hub)
    assert [(w["what"], w["by"], w["href"]) for w in hub.waiting_approvals(M(hub, "amara"))] == [
        ("A change to the Equipment loan record type, the Short form screen and the Lend equipment workflow", "jo",
         f"/define/together/{tid}")]
    _, home = call(server, "GET", "/", token(hub, "amara"))
    assert "Waiting for a second policy owner (1)" in home and home.count(f"/define/together/{tid}") == 1
    mine = proposed(hub, pair({**LOAN, "summary": "What is lent"}), by="rana")
    assert [w["href"] for w in hub.waiting_approvals(M(hub, "rana"))] == [f"/define/together/{tid}"]
    assert [w["href"] for w in hub.waiting_approvals(M(hub, "rana"), alone=True)] == [f"/define/together/{mine}"]


def test_approving_on_the_page_puts_all_of_it_in_force(hub, server):  # noqa: F811
    tid = proposed(hub)
    code, _ = call(server, "POST", f"/define/together/{tid}/approve", token(hub, "amara"), form={})
    assert code == 303 and statuses(hub, tid) == ["active"] * 3
    html = page(hub, server, tid)
    assert "Approved by" in html and "approved alone" not in html and not actions(html)
    assert [f'href="{OWN[k]}#v1"' in html for k, _ in KEYS] == [True] * 3


@pytest.mark.parametrize("who, word", [("amara", "Declined"), ("jo", "Withdrawn")])
def test_declining_on_the_page_closes_all_of_it(hub, server, who, word):  # noqa: F811
    tid = proposed(hub)
    code, _ = call(server, "POST", f"/define/together/{tid}/withdraw", token(hub, who), form={"reason": "not this year"})
    assert code == 303 and statuses(hub, tid) == ["withdrawn"] * 3 and nothing_in_force(hub)
    html = page(hub, server, tid)
    assert f"<p>{word} by" in html and "not this year" in html and not actions(html)


def test_whoever_may_not_approve_it_is_told_why_and_shown_no_approve(hub, server):  # noqa: F811
    mine = proposed(hub, by="amara")
    html = page(hub, server, mine)
    assert actions(html) == [f"/define/together/{mine}/withdraw"] and ">Withdraw</button>" in html
    assert "You may not approve this: whoever proposed a change does not approve it." in html
    agents = proposed(hub, by="scribe-agent")
    assert "the sponsor of whoever proposed a change does not approve it" in page(hub, server, agents)
    html = page(hub, server, agents, "liam")   # no policy owner, and not theirs
    assert "It waits for a policy owner" in html and not actions(html)
    html = page(hub, server, proposed(hub), "jo")   # no policy owner, and theirs
    assert "Approve and sign" not in html and ">Withdraw</button>" in html


def test_the_owner_approves_alone_what_they_proposed_with_one_reason(hub, server):  # noqa: F811
    tid = proposed(hub, by="rana")
    owner, words = sign_in(hub, server, "rana")
    html = owner("GET", f"/define/together/{tid}")[1]
    assert has_button(html) and "Approve and sign" not in html
    where = f"/define/together/{tid}/approve"
    assert owner("POST", where, {"alone": "", "passphrase": words})[0] == 403 and nothing_in_force(hub)
    assert owner("POST", where, {"alone": "nobody else is in", "passphrase": words})[0] == 303
    assert statuses(hub, tid) == ["active"] * 3
    assert "approved alone by the owner" in owner("GET", f"/define/together/{tid}")[1]   # and its page says how


def test_a_stale_change_names_what_changed_since_and_offers_no_approve(hub, server):  # noqa: F811
    loans(hub)
    tid = proposed(hub, pair({**LOAN, "summary": "What is lent"}, {**FLOW, "summary": "Lend it"}))
    in_force(hub, ("workflow", {**FLOW, "summary": "Lend it, and get it back"}))
    html = page(hub, server, tid)
    assert "The Lend equipment workflow has changed since: version 3 was approved after this was proposed." in html
    assert "record type has changed since" not in html
    assert actions(html) == [f"/define/together/{tid}/withdraw"]


def test_a_change_that_no_longer_fits_says_so_and_offers_no_approve(hub, server):  # noqa: F811
    loans(hub)
    tid = proposed(hub, pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing")))
    in_force(hub, ("workflow", {**copy.deepcopy(FLOW), "id": "loan-reminder", "title": "Remind of a loan"}))
    html = page(hub, server, tid)
    assert "None of it can be approved: it does not fit what is in force now" in html
    assert "<li>Remind of a loan: " in section(html, "type", "EquipmentLoan")
    assert actions(html) == [f"/define/together/{tid}/withdraw"]


def test_one_line_says_a_model_wrote_it_from_the_chat(hub, server):  # noqa: F811
    tid = hub.propose_together(M(hub, "jo"), [{**x, "extra": {"via": "model"}} for x in pair()])["together"]
    html = page(hub, server, tid)
    assert html.count("Proposed from the Tapas chat: a model wrote this for") == 1
    assert html.index("from-chat") < html.index('id="type-EquipmentLoan"')


@pytest.fixture
def trials(hub, monkeypatch):
    """One entry for each time texts were put in force to be tried."""
    seen, real = [], hub._as_if_in_force
    monkeypatch.setattr(hub, "_as_if_in_force", lambda texts: seen.append(1) or real(texts))
    return seen


def drawn(html):
    """What the page shows of the definitions, the same for every reader."""
    return html[html.index('<nav aria-label="On this page">'):html.index('<section class="card" id="decide"')].partition('<div class="reach">')[0]   # (what it reaches is each reader's own)


def test_an_unchanged_change_is_worked_out_once_for_every_reader(hub, server, trials):  # noqa: F811
    tid = proposed(hub)
    trials.clear()
    first, again, theirs = (page(hub, server, tid, who) for who in ("amara", "amara", "jo"))
    assert len(trials) == 1
    assert drawn(first) == drawn(again) == drawn(theirs) and "Preview: create an equipment loan" in drawn(first)
    assert "Approve and sign" in again and "Approve and sign" not in theirs   # who may decide is never kept


def test_two_changes_that_wait_are_each_shown_as_their_own(hub, server):  # noqa: F811
    tids = [proposed(hub, pair({**LOAN, "label": label})) for label in ("Tool loan", "Book loan")]
    for tid, label in zip(tids, ("tool", "book"), strict=True):
        assert f"Preview: create a {label} loan" in page(hub, server, tid)


def test_what_is_in_force_changing_between_two_views_works_it_out_again(hub, server, trials):  # noqa: F811
    loans(hub)
    tid = proposed(hub, pair(with_field(LOAN, "item", "thing"), with_field(FLOW, "item", "thing")))
    assert "None of it can be approved" not in page(hub, server, tid)
    in_force(hub, ("workflow", {**copy.deepcopy(FLOW), "id": "loan-reminder", "title": "Remind of a loan"}))
    trials.clear()
    assert "None of it can be approved" in page(hub, server, tid) and len(trials) == 1


def test_a_record_made_between_two_views_is_counted(hub, server):  # noqa: F811
    loans(hub)
    tid = proposed(hub, pair({**LOAN, "summary": "What is lent"}, {**FLOW, "summary": "Lend it"}))
    assert "1 equipment loans exist" not in page(hub, server, tid)
    hub.create_record(M(hub, "amara"), "EquipmentLoan", {"item": "ladder"})
    assert "1 equipment loans exist" in page(hub, server, tid)


def test_an_agent_switched_off_between_two_views_is_no_longer_marked(hub, server, trials):  # noqa: F811
    tid = proposed(hub)
    page(hub, server, tid)
    trials.clear()
    hub.db.members.update({"_id": "scribe-agent"}, {"$set": {"status": "inactive"}})
    page(hub, server, tid)
    assert len(trials) == 1


def test_only_the_last_few_are_kept(hub):
    app = App(hub, dev=True)
    for n in range(app.SETS_KEPT + 1):
        tid = proposed(hub, pair({**LOAN, "summary": f"What is lent, {n}"}))
        assert app.handle("GET", f"/define/together/{tid}", {"cookie": "nova_as=amara"}, b"")[0] == 200
    assert len(app._sets) == app.SETS_KEPT


def test_there_is_no_page_for_a_change_nobody_proposed(hub, server):  # noqa: F811
    for method, path in (("GET", ""), ("POST", "/approve"), ("POST", "/withdraw")):
        assert call(server, method, f"/define/together/set-none{path}", token(hub, "amara"), form=None if method == "GET" else {}
                    )[0] == 404


READ = SCRIPT + """
(async () => {
  try {
    await until(() => document.querySelector("[data-wf-view] .wf-canvas .ng-node"), "the graph");
    out.sideways = sideways();
    out.width = document.documentElement.clientWidth;
    out.wide = [...document.querySelectorAll("main h1, main h2, main p, main button, main input, main fieldset, main nav a")]
      .filter((n) => !n.closest(".wf-canvas") && n.getBoundingClientRect().right > out.width + 1).map((n) => n.outerHTML.slice(0, 90));
    out.approve = [...document.querySelectorAll("button")].filter((n) => n.textContent === "Approve and sign").length;
    out.anchors = [...document.querySelectorAll('main nav[aria-label="On this page"] a')]
      .map((a) => !!document.querySelector(a.getAttribute("href")));
  } catch (e) { out.error = String(e); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""


@pytest.mark.integration   # a browser
def test_the_page_fits_a_phone(hub):
    got = served(hub, f"/define/together/{proposed(hub)}", READ, 390, 844, who="amara")
    assert got.get("error") is None, got.get("error")
    assert got["sideways"] <= 0 and got["wide"] == [] and got["approve"] == 1
    assert got["anchors"] == [True] * 4   # each definition, then the decision
