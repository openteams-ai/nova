"""What a record's page and its forms say of the values a type's fields hold, on made-up types (a ticket, a vendor)
in the workshop organization: a record kept as text, text of several lines, a field left empty on purpose, what a new
form starts with, a file that is no document, the signatures tab, the pickers of people, and why a move is refused."""

import html
import re
from datetime import timedelta

import pytest

from conftest import M, item_for, set_access
from nova.hub import Invalid
from nova.web.server import App
from test_office import _page
from test_rules import VENDOR, VENDOR_FLOW, VENDOR_STARTED, _job, _jobs, _type, set_lists
from test_web import call, server, token  # noqa: F401 - server is a fixture

TICKET = '''id = "Ticket"
key = "TKT"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "level"
label = "Level"
type = "choice"
choices = ["low", "high"]
empty = "As its queue sets"
[[field]]
name = "posted_by"
label = "Posted by"
type = "text"
[[field]]
name = "notes"
label = "Notes"
type = "text"
[[field]]
name = "due"
label = "Due"
type = "date"
default = "today"
[[field]]
name = "seen_at"
label = "Seen at"
type = "datetime"
default = "today"
[[field]]
name = "urgent"
label = "Urgent"
type = "boolean"
default = true
[[field]]
name = "scan"
label = "Scan"
type = "attachment"
[[field]]
name = "owner"
label = "Owner"
type = "member"
[[field]]
name = "helper"
label = "Helper"
type = "member"
agents = true
roles = ["workshop-technician", "workshop-documentation-assistant"]
[[field]]
name = "watchers"
label = "Watchers"
type = "member"
list = true
'''


def _tickets(hub):
    _type(hub, TICKET, "Ticket")


def _customer(hub):
    pat = next(iter(hub.records.search("Customer", limit=None)))
    return f"Customer/{pat['id']}", hub.labelled(pat, short=True)


def _options(page: str, name: str) -> list[str]:
    """The values a select offers (its empty "Choose..." left out)."""
    select = page.split(f'<select name="{name}"', 1)[1].split("</select>", 1)[0]
    return [v for v in re.findall(r'<option value="([^"]*)"', select) if v]


# ------------------------------------------------------------------------------------------------ values in words
def test_a_record_a_text_field_holds_is_linked_by_its_words_and_text_of_several_lines_keeps_its_paragraphs(hub, server):
    """A workflow may write the address of the record that posted this one into a text field: the page names it by its
    key and title and links it, never ``Type/id``. A text of more than one line reads as paragraphs (a blank line ends
    one) with its single line breaks kept, in the page's own type and never a box of code."""
    _tickets(hub)
    amara = M(hub, "amara")
    cust, words = _customer(hub)
    made = hub.create_record(amara, "Ticket", {"title": "Chase the part", "posted_by": cust,
                                               "notes": "Rang them.\nNo answer.\n\n\nTry again <Monday>."})
    code, page = call(server, "GET", f"/records/Ticket/{made['id']}", token(hub, "amara"))
    assert code == 200
    row = page.split("<th>Posted by</th>", 1)[1].split("</tr>", 1)[0]
    assert f'<a href="/customers/{cust.split("/")[1]}">{html.escape(words)}</a>' in row or \
        f'">{html.escape(words)}</a>' in row
    assert cust not in re.sub(r"<[^>]+>", "", row)  # the address is the link's, not what is read
    notes = page.split("<th>Notes</th>", 1)[1].split("</tr>", 1)[0]
    assert ('<div class="paras"><p>Rang them.<br>No answer.</p><p>Try again &lt;Monday&gt;.</p></div>' in notes
            and "<pre" not in notes)


def test_a_choice_left_empty_on_purpose_says_what_that_means_on_its_form_and_its_page(hub, server):
    """A field's ``empty`` is what leaving it empty means: the empty card of an optional choice reads so on the form
    (not "None"), and the record's page says it in the field's row, muted."""
    _tickets(hub)
    form = call(server, "GET", "/records/Ticket/new", token(hub, "amara"))[1]
    level = form.split("<legend>Level</legend>", 1)[1].split("</fieldset>", 1)[0]
    assert "<span>As its queue sets</span>" in level and "<span>None</span>" not in level
    made = hub.create_record(M(hub, "amara"), "Ticket", {"title": "Tidy the bench"})
    page = call(server, "GET", f"/records/Ticket/{made['id']}", token(hub, "amara"))[1]
    assert "<tr><th>Level</th><td class='muted'>As its queue sets</td></tr>" in page
    hub.update_record(M(hub, "amara"), f"Ticket/{made['id']}", {"level": "high"})
    page = call(server, "GET", f"/records/Ticket/{made['id']}", token(hub, "amara"))[1]
    assert "As its queue sets" not in page.split("<th>Level</th>", 1)[1].split("</tr>", 1)[0]


def test_a_new_form_starts_with_what_its_fields_say_and_a_form_shown_again_keeps_what_was_typed(hub, server):
    """``default = "today"`` starts a date at the organization's today and a date and time at its now, a yes or no
    starts at its own default; a form shown again after a refusal keeps what was typed, empty included."""
    _tickets(hub)
    today = hub.engine.now().date().isoformat()
    form = call(server, "GET", "/records/Ticket/new", token(hub, "amara"))[1]
    assert re.search(rf'<input type="date" name="due"[^>]*value="{today}"', form), form[form.find('name="due"') - 80:][:300]
    assert re.search(rf'<input type="datetime-local" name="seen_at"[^>]*value="{today}T\d\d:\d\d"', form)
    assert re.search(r'<select name="urgent"[^>]*><option value="">Not set</option><option value="true" selected>Yes',
                     form)
    # refused (no title): what was typed stays, the cleared date stays cleared
    code, again = call(server, "POST", "/records/Ticket", token(hub, "amara"),
                       form={"title": "", "due": "", "notes": "Kept words"})
    assert code == 422 and "Kept words" in again
    assert not re.search(r'<input type="date" name="due"[^>]*value="\d{4}', again)


def test_a_file_that_is_no_document_is_a_box_with_its_name_and_a_download(hub):
    """A PDF is framed, an image shown, an office file viewed with Collabora; any other file is a box with its name,
    its size and a link to download it, saying nothing of a live view."""
    _tickets(hub)
    amara = M(hub, "amara")
    att = hub.add_file(amara, "Ticket", b"PK-not-really-a-zip" * 100, "parts.zip", "application/zip")
    made = hub.create_record(amara, "Ticket", {"title": "Packed parts", "scan": att})
    page = _page(App(hub, dev=True), f"/records/Ticket/{made['id']}", "amara")[2].decode()
    box = page.split('<figure class="rec-file rec-file-box">', 1)[1].split("</figure>", 1)[0]
    assert "<b>parts.zip</b>" in box and " KB" in box and "<iframe" not in box and "Collabora" not in box
    assert f'<a href="/records/Ticket/{made["id"]}/files/{att["blob"]}" download>Download</a>' in box


# ------------------------------------------------------------------------------------------------ signatures
def test_a_kind_of_record_with_no_set_signatures_is_signed_with_a_meaning_of_ones_own(hub, server):
    """A type that names no ``[[signature]]`` lets a person sign it with a meaning they write; the tab says so, and
    keeps what was typed."""
    _tickets(hub)
    made = hub.create_record(M(hub, "amara"), "Ticket", {"title": "Sign me"})
    page = call(server, "GET", f"/records/Ticket/{made['id']}?tab=signatures", token(hub, "amara"))[1]
    assert "No one has signed this record yet." in page
    assert "This type of record has no set signatures." in page
    assert '<label>What your signature means *<input name="meaning" required value=""></label>' in page
    # as an agent reads it: only people sign
    agent = call(server, "GET", f"/records/Ticket/{made['id']}?tab=signatures", token(hub, "scribe-agent"))[1]
    assert "Only people sign records." in agent and "This type of record has no set signatures." not in agent


def test_a_record_with_open_work_warns_that_a_signature_does_not_complete_it(hub, server):
    """A review, decision or approval is made in its work, not by signing the record: the tab says so, naming the
    open work as a link, for a type that signs."""
    _jobs(hub)
    ref, run = _job(hub)
    page = call(server, "GET", f"/records/{ref}?tab=signatures", token(hub, "amara"))[1]
    warn = page.split('<div class="flash warning">', 1)[1].split("</div>", 1)[0]
    assert "There is open work on this record." in warn and "not by signing here" in warn
    title = hub.run_title(M(hub, "amara"), hub.engine.run(run["id"]))
    assert f">{html.escape(title)}</a>" in warn
    # a record with no open work says nothing of it
    hub.engine.cancel(M(hub, "amara"), run["id"], "not needed")
    page = call(server, "GET", f"/records/{ref}?tab=signatures", token(hub, "amara"))[1]
    assert "There is open work on this record." not in page


# ------------------------------------------------------------------------------------------------ pickers
def test_a_member_picker_offers_people_and_a_field_that_allows_agents_offers_them_too(hub, server):
    """A member field offers the active people; ``agents = true`` adds the active agents, and ``roles`` limits both
    to those who hold one of them; a list of members is one choice each, offering the same."""
    _tickets(hub)
    people = {m["id"] for m in hub.members("person") if m["status"] == "active"}
    agents = {m["id"] for m in hub.members("agent") if m["status"] == "active"}
    page = call(server, "GET", "/records/Ticket/new", token(hub, "amara"))[1]
    owners = _options(page, "owner")
    assert set(owners) == people and not set(owners) & agents
    helpers = set(_options(page, "helper"))
    held = {m["id"] for r in ("workshop-technician", "workshop-documentation-assistant") for m in hub.active_holders(r)}
    assert helpers == held and "amara" in helpers and "scribe-agent" in helpers and "jo" not in helpers
    watchers = set(re.findall(r'name="watchers" value="([^"]+)"', page)) or set(_options(page, "watchers"))
    assert watchers == people
    # a member who is not active is not offered
    hub.db.members.update({"_id": "liam"}, {"$set": {"status": "inactive"}})
    page = call(server, "GET", "/records/Ticket/new", token(hub, "amara"))[1]
    assert "liam" not in _options(page, "owner") and "liam" not in _options(page, "helper")


TEAM = '''id = "Team"
scheme = "workshop-service"
title = "{name}"
[members]
field = "people"
restricted = "private"
[[field]]
name = "name"
required = true
[[field]]
name = "people"
label = "People"
type = "member"
list = true
[[field]]
name = "private"
type = "boolean"
'''
CHORE = '''id = "Chore"
key = "CHR"
scheme = "workshop-service"
title = "{title}"
[access]
scope = "team"
[[field]]
name = "title"
required = true
[[field]]
name = "team"
label = "Team"
type = "reference"
target = "Team"
required = true
[[field]]
name = "raised_by"
label = "Raised by"
type = "member"
default = "me"
[[field]]
name = "doer"
label = "Done by"
type = "member"
'''


def test_a_field_that_stamps_who_raised_a_record_offers_who_reaches_its_team_and_a_doer_only_its_members(hub, server):
    """Under a team that lists its people, a member field that does the work (``doer``) names only the team; one that
    stamps who raised the record (``default = "me"``) is not given work, so it offers whoever reaches the team, though
    they are not listed in it."""
    _type(hub, TEAM, "Team")
    _type(hub, CHORE, "Chore")
    amara = M(hub, "amara")
    team = hub.create_record(amara, "Team", {"name": "Gamma", "private": False, "people": ["amara", "liam"]})
    ref = f"Team/{team['id']}"
    page = call(server, "GET", f"/records/Chore/new?team={ref}", token(hub, "amara"))[1]
    assert set(_options(page, "doer")) == {"amara", "liam"}
    raised = set(_options(page, "raised_by"))
    assert {"amara", "liam", "rana", "noor", "jo"} <= raised  # an open team: whoever reaches it, listed or not
    # the same field, on a team kept to its people: only those who reach it
    hub.update_record(amara, ref, {"private": True})
    page = call(server, "GET", f"/records/Chore/new?team={ref}", token(hub, "amara"))[1]
    assert set(_options(page, "doer")) == {"amara", "liam"}
    assert set(_options(page, "raised_by")) == {m["id"] for m in hub.members("person")
                                                if m["status"] == "active" and not hub.reach(m).keeps_from(ref)}
    assert "jo" not in _options(page, "raised_by")


# ------------------------------------------------------------------------------------------------ refused moves
def _vendor(hub):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    _type(hub, VENDOR.format(top=""), "Vendor")
    hub.approve_workflow(amara, "vendor-flow", hub.propose_workflow(
        rana, VENDOR_FLOW.format(head=VENDOR_STARTED), "vendors")["version"])
    set_lists(hub, "vendor-flow", work={"proposed": "workshop-technician"})   # who takes the work the move sets going
    _type(hub, VENDOR.format(top='workflow = { id = "vendor-flow", when = "record.status in [\'proposed\']" }'), "Vendor")
    return f"Vendor/{hub.create_record(amara, 'Vendor', {'title': 'Harbour Surgical'})['id']}"


def test_a_move_the_member_may_not_make_opens_a_page_that_says_why_and_a_refused_post_says_each_reason(hub, server):
    """A move a member may not make has no form: its dialog reads "Can't approve <the record>", the reason said once
    with a capital and a full stop, where the record is, and a Back link. The same page after a refused post names
    what the hub said first, then the reason."""
    _jobs(hub, walked=False)
    amara = M(hub, "amara")
    ref = f"Job/{hub.create_record(amara, 'Job', {'title': 'Fix the autoclave'})['id']}"
    hub.update_record(amara, ref, {"status": "doing"})
    hub.update_record(amara, ref, {"status": "done", "outcome": "Fixed"})
    liam = token(hub, "liam")
    code, page = call(server, "GET", f"/records/{ref}/move?to=approved&_back=/records/{ref}", liam)
    assert code == 200
    assert "<h1>Can&#x27;t approve Job</h1>" in page
    alert = html.unescape(page.split('role="alert">', 1)[1].split("</div>", 1)[0])
    assert alert == "<p>Signing 'Approved' needs the Workshop director group.</p>"
    assert 'Job is done.' in page
    assert f'<a class="btn secondary" href="/records/{ref}" data-modal-close>Back</a>' in page
    assert "<form" not in page.split("data-modal-body", 1)[1]  # no form to fill in
    # the same page after a post: the hub's reason is the page's, said once
    code, page = call(server, "POST", f"/records/{ref}/move", liam, form={"to": "approved", "_screen": "1"})
    assert code == 403 and page.count("needs the Workshop director group") == 1
    # after a post refused for another reason first (the record moved on while it was read), what the hub said leads
    # and the reason the move is closed follows it, in its own box
    app = App(hub, dev=False)
    req = {"me": M(hub, "liam"), "query": {}, "path": f"/records/{ref}/move"}
    rt, rec = hub.record_type("Job"), hub.records.read(*ref.split("/"))
    said = app._move_page(req, rt, rec, "approved", problem=Invalid("it was changed by someone else"))
    said = said[2].decode() if isinstance(said, tuple) else said
    alerts = [html.unescape(x) for x in re.findall(r'<div class="flash error" role="alert">(.*?)</div>', said)]
    assert alerts == ["<p>It was changed by someone else</p>",
                      "<p>Signing 'Approved' needs the Workshop director group.</p>"]
    # a move to where it does not go says so, in words
    code, page = call(server, "GET", f"/records/{ref}/move?to=open", token(hub, "amara"))
    assert code == 422 and "does not move to open from done" in html.unescape(page)


AUDIT = '''id = "Audit"
scheme = "workshop-visits"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "findings"
type = "number"
min = 0
[[field]]
name = "actions"
type = "number"
min = 0
[[field]]
name = "started_on"
type = "date"
[[field]]
name = "status"
type = "choice"
choices = ["planned", "in-progress"]
[lifecycle]
terminal = ["in-progress"]
field = "status"
initial = "planned"
[[lifecycle.transition]]
from = ["planned"]
to = "in-progress"
label = "Start the audit"
asks = ["findings", "actions", "started_on"]
today = ["started_on"]
'''


def test_a_refused_move_says_each_of_its_reasons_not_only_that_the_record_has_problems(hub, server):
    """A move whose fields break more than one rule is refused with each reason in a list under the first line, and
    the record stays where it was."""
    _type(hub, AUDIT, "Audit")
    amara = M(hub, "amara")
    ref = f"Audit/{hub.create_record(amara, 'Audit', {'title': 'Autumn'})['id']}"
    code, page = call(server, "POST", f"/records/{ref}/move", token(hub, "amara"),
                      form={"to": "in-progress", "findings": "-2", "actions": "-5", "_screen": "1"})
    alert = html.unescape(page.split('role="alert"', 1)[1].split("</div>", 1)[0])
    assert code == 422 and '<ul class="problems">' in alert
    items = re.findall(r"<li>(.*?)</li>", alert)
    assert len(items) == 2 and any("findings" in i.lower() for i in items) and any("actions" in i.lower() for i in items)
    assert hub.records.read(*ref.split("/"))["status"] == "planned"


def test_a_move_that_starts_a_date_at_today_offers_today_until_the_record_holds_one(hub, server):
    """A date a move asks for and says ``today`` for starts at the organization's today on the screen while the record
    holds none; where the record has one already it is shown, the mover may change either."""
    _type(hub, AUDIT, "Audit")
    amara = M(hub, "amara")
    today = hub.engine.now().date().isoformat()
    fresh = f"Audit/{hub.create_record(amara, 'Audit', {'title': 'Autumn'})['id']}"
    dated = f"Audit/{hub.create_record(amara, 'Audit', {'title': 'Winter', 'started_on': '2026-01-05'})['id']}"
    screen = call(server, "GET", f"/records/{fresh}/move?to=in-progress", token(hub, "amara"))[1]
    assert re.search(rf'<input type="date" name="started_on"[^>]*value="{today}"', screen)
    screen = call(server, "GET", f"/records/{dated}/move?to=in-progress", token(hub, "amara"))[1]
    assert re.search(r'<input type="date" name="started_on"[^>]*value="2026-01-05"', screen)


def test_the_screen_of_a_move_offers_the_work_it_sets_going_only_to_whom_it_would_let_take_it(hub, server):
    """Each piece of people's work a move sets going is given to one person chosen on the move's screen: the picker
    offers only those the work's ``not_by`` would let take it and says, under it, who is kept off and why; choosing
    one of them anyway is refused in words and the record stays where it was."""
    ref = _vendor(hub)
    rec = hub.records.read(*ref.split("/"))
    assert rec["status"] == "draft"
    screen = html.unescape(call(server, "GET", f"/records/{ref}/move?to=proposed", token(hub, "amara"))[1])
    (name,) = re.findall(r'<select name="(assign:[^"]+)"', screen)
    assert _options(screen, name) == ["liam"]
    assert "Not Amara Okafor: whoever wrote or changed this record does not also approve it." in screen
    code, page = call(server, "POST", f"/records/{ref}/move", token(hub, "amara"),
                      form={"to": "proposed", "_screen": "1", name: "amara"})
    assert code == 422 and "may not go to Amara Okafor" in html.unescape(page)
    assert hub.records.read(*ref.split("/"))["status"] == "draft"
    code, _ = call(server, "POST", f"/records/{ref}/move", token(hub, "amara"),
                   form={"to": "proposed", "_screen": "1", name: "liam"})
    assert code == 303 and hub.records.read(*ref.split("/"))["status"] == "proposed"


def test_an_answer_refused_on_the_record_s_page_says_why_at_the_work_and_keeps_what_was_typed(hub, server):
    """Work done from the record's own page and refused comes back to that page, with the words of the refusal above
    the step's form and everything typed still in it; the step is still open."""
    from conftest import item_for
    from test_journey import _pat
    run = hub.engine.start(M(hub, "jo"), "workshop-appointment-request", record=_pat(hub),
                           inputs={"reason": "my knee hurts when I run", "kind": "new-concern"})
    ref = hub.engine.run(run["id"])["record"]
    iid = item_for(hub, run, "triage")
    back = f"/records/{ref}#work"
    code, page = call(server, "POST", f"/items/{iid}/complete", token(hub, "noor"),
                      form={"outcome": "nothing-of-the-kind", "note": "Kept words", "_back": back})
    assert code == 422
    work = page.split('id="work"', 1)[1]
    assert "That did not go through: " in html.unescape(work)
    assert "Nothing was saved. What you typed is kept below." in work
    assert hub.engine.item(iid)["status"] in ("open", "claimed")


BIN = '''id = "Bin"
key = "BIN"
scheme = "workshop-service"
title = "{title}"
[[field]]
name = "title"
required = true
[[field]]
name = "specs"
label = "Specifications"
type = "list"
[[field]]
name = "spec"
path = "specs.*"
label = "Specification"
type = "reference"
target = ["*"]
rel = "specified-by"
[[field]]
name = "signer"
label = "Signed off by"
type = "reference"
target = ["Practitioner"]
[[field]]
name = "customer"
label = "Kept for"
type = "reference"
target = ["Customer"]
[[field]]
name = "sealed"
label = "Sealed"
type = "boolean"
[[field]]
name = "checks"
label = "Checks"
type = "table"
[[field.column]]
name = "item"
label = "Item"
required = true
row_key = true
[[field.column]]
name = "result"
label = "Result"
type = "choice"
choices = ["pass", "fail"]
labels = { fail = "Failed" }
[[field.column]]
name = "by"
label = "Checked by"
type = "member"
[[field]]
name = "status"
type = "choice"
choices = ["open", "closed"]
[lifecycle]
field = "status"
initial = "open"
[[lifecycle.transition]]
from = ["open"]
to = "closed"
label = "Close it"
asks = ["checks"]
[[lifecycle.transition]]
from = ["closed"]
to = "open"
label = "Reopen it"
'''


def _bin(hub, **data):
    _type(hub, BIN, "Bin")
    return f"Bin/{hub.create_record(M(hub, 'amara'), 'Bin', {'title': 'Spares', **data})['id']}"


def test_a_reference_to_any_record_is_typed_as_its_address_and_what_is_not_one_is_refused(hub, server):
    """A reference field that may name any record cannot list them all: its form gives a box for addresses
    (``Type/id``), several separated by commas, and saves each as the link it is; a typed word that is no address is
    refused in words, and the form is shown again as addresses."""
    ref = _bin(hub)
    cust, _ = _customer(hub)
    form = call(server, "GET", "/records/Bin/new", token(hub, "amara"))[1]
    assert re.search(r'<input name="specs"[^>]*placeholder="Type/id"', form) and '<select name="specs"' not in form
    assert "Its address, Type/id, as its page&#x27;s address ends: several, separated by commas." in form
    two = f"{cust}, {ref}"
    code, _ = call(server, "POST", f"/records/{ref}/edit", token(hub, "amara"), form={"title": "Spares", "specs": two})
    assert code == 303
    from nova import schema
    assert [schema.ref_of(x) for x in hub.records.read(*ref.split("/"))["specs"]] == [cust, ref]
    assert {x["to_ref"] for x in hub.db.links.find({"from_ref": ref, "rel": "specified-by"})} == {cust, ref}
    page = call(server, "GET", f"/records/{ref}?edit=1", token(hub, "amara"))[1]
    assert re.search(rf'<input name="specs"[^>]*value="{re.escape(cust)}, {re.escape(ref)}"', page)  # shown as addresses
    for typed in ("SPEC-101", "Nothing/abc"):
        code, page = call(server, "POST", f"/records/{ref}/edit", token(hub, "amara"), form={"title": "Spares", "specs": typed})
        assert code == 422 and "is not a record&#x27;s address" in page, typed


def test_a_reference_a_list_does_not_offer_is_still_shown_so_saving_never_drops_it(hub, server, monkeypatch):
    """What a reference points at now is always one of its options, though the list is cut short (a long list is only
    its first records) or the person it names is not active any more: it is named, by words, as the picker names the
    rest."""
    from nova.web import records_pages
    monkeypatch.setattr(records_pages, "PICK", 1)
    last = sorted(hub.records.search("Customer", limit=None), key=lambda r: r["id"])[-1]
    cust = f"Customer/{last['id']}"
    ref = _bin(hub, customer={"reference": cust}, signer={"reference": "Practitioner/liam"})
    hub.db.members.update({"_id": "liam"}, {"$set": {"status": "inactive"}})
    page = call(server, "GET", f"/records/{ref}?edit=1", token(hub, "amara"))[1]
    typed = re.search(r'<input name="customer"[^>]*value="([^"]*)"', page).group(1)  # too many to list: a name is typed
    assert html.unescape(typed) == f"{hub.labelled(last)} · {last['id']}"  # past the list: still there, in the others' words
    signer = {v: html.unescape(lbl) for v, lbl in re.findall(
        r'<option value="([^"]*)"[^>]*>([^<]*)</option>', page.split('<select name="signer"', 1)[1].split("</select>", 1)[0])}
    assert signer["Practitioner/liam"] == hub.member("liam")["name"] and "Practitioner/amara" in signer  # kept, by name


def test_a_yes_or_no_a_form_sends_is_saved_as_yes_or_no_and_a_table_of_choices_and_people_is_a_grid_of_pickers(hub, server):
    ref = _bin(hub, checks=[{"item": "Lid", "result": "fail", "by": "liam"}])
    form = call(server, "GET", f"/records/{ref}?edit=1", token(hub, "amara"))[1]
    grid = form.split('data-grid="checks"', 1)[1].split("</fieldset>", 1)[0]
    result = grid.split('<select name="checks.0.result"', 1)[1].split("</select>", 1)[0]
    assert '<option value="fail" selected>Failed</option>' in result and '<option value="pass">Pass</option>' in result
    by = grid.split('<select name="checks.0.by"', 1)[1].split("</select>", 1)[0]
    assert re.search(r'<option value="liam" selected[^>]*>Liam Fraser</option>', by) and re.search(r'<option value="amara"[^>]*>Amara Okafor</option>', by)
    assert 'aria-label="Result, row 1"' in grid and '<select name="checks.1.result"' in grid  # the new row
    cust, _ = _customer(hub)
    code, _ = call(server, "POST", f"/records/{ref}/edit", token(hub, "amara"), form=[
        ("title", "Spares"), ("sealed", "false"), ("sealed", "true"), ("checks", "rows"), ("checks.0.item", "Lid"),
        ("checks.0.result", "pass"), ("checks.0.by", "amara"), ("checks.1.item", "Seal"), ("checks.1.result", "fail"),
        ("checks.1.by", "")])
    assert code == 303
    rec = hub.records.read(*ref.split("/"))
    assert rec["sealed"] is True
    assert rec["checks"] == [{"item": "Lid", "result": "pass", "by": "amara"}, {"item": "Seal", "result": "fail"}]
    code, _ = call(server, "POST", f"/records/{ref}/edit", token(hub, "amara"), form=[
        ("title", "Spares"), ("sealed", "false"), ("checks", "rows"), ("checks.0.item", "Lid"), ("checks.0.result", "pass")])
    assert code == 303 and hub.records.read(*ref.split("/"))["sealed"] is False


def test_the_modules_page_says_what_each_one_waits_for_and_who_installs_it(hub, server, monkeypatch, tmp_path):
    """A module no one has installed: a member who is not a policy owner is told a policy owner installs it; to a
    policy owner it says what it builds on that is not there yet (not installed, or installed and not running)."""
    import json
    import shutil

    from nova import pack as packmod
    modules = tmp_path / "modules"
    shutil.copytree(packmod.MODULES_DIR, modules)
    (modules / "shelves").mkdir()
    (modules / "shelves" / "module.json").write_text(json.dumps({"module": {
        "requires_core": "1.0", "id": "shelves", "name": "Shelves", "version": "1", "summary": "Shelves of stock.",
        "requires": ["dms"]}}))
    monkeypatch.setattr(packmod, "MODULES_DIR", modules)
    row = lambda page: re.search(r"<tr><td>(?:<b>|<a [^>]*>)Shelves</.*?</tr>", page, re.S).group(0)  # noqa: E731
    page = call(server, "GET", "/records/NovaModule", token(hub, "liam"))[1]
    assert "A policy owner installs it" in row(page) and "install dms first" not in row(page)
    page = call(server, "GET", "/records/NovaModule", token(hub, "rana"))[1]
    assert "install dms first" in row(page) and "A policy owner installs it" not in row(page)
    # the one it builds on is installed but its code is not running
    real = hub.module_status
    monkeypatch.setattr(hub, "installed_modules", lambda: ["dms"])
    monkeypatch.setattr(hub, "module_status", lambda mid, sync=True: (
        {"state": "not_running", "installed": True, "running": False, "why": "its code changed", "next": "review it"}
        if mid == "dms" else real(mid, sync=sync)))
    page = call(server, "GET", "/records/NovaModule", token(hub, "rana"))[1]
    assert "dms is installed but not running" in row(page) and "install dms first" not in row(page)
    assert "installed, not running" in page and "its code changed: review it." in html.unescape(page)


def test_a_move_that_asks_for_a_table_opens_a_wide_dialog_and_one_that_asks_none_keeps_the_narrow_one(hub, server):
    """A table field's grid asks the dialog it opens in for room (``data-wide``), so a move whose screen holds one is not
    squeezed into the form's width; a move that asks no table keeps the narrow dialog. The page's script makes the
    dialog wide when its body asks, and the stylesheet gives it the room, a choice or a date as wide as its words."""
    from nova.web import assets
    ref = _bin(hub)
    amara = token(hub, "amara")
    screen = call(server, "GET", f"/records/{ref}/move?to=closed", amara)[1]
    grids = re.findall(r'<fieldset class="grid[^>]*>', screen)
    assert len(grids) == 1 and " data-wide" in grids[0], grids
    hub.move_record(M(hub, "amara"), ref, "closed", {"checks": [{"item": "Lid"}]})
    screen = call(server, "GET", f"/records/{ref}/move?to=open", amara)[1]
    assert "data-wide" not in screen and "<fieldset" not in screen
    assert 'dlg.classList.toggle("wide", !!body.querySelector("[data-wide]"))' in assets.JS
    assert "dialog.form-modal.wide{width:min(1120px," in assets.CSS
    assert "fieldset.grid td:has(>select,>input[type=date],>input[type=datetime-local]){width:1px}" in assets.CSS


REQ = '''id = "Req"
scheme = "workshop-visits"
title = "{title}"
workflow = { id = "req-flow", when = "record.status == 'review'" }
[[field]]
name = "title"
required = true
[[field]]
name = "status"
type = "choice"
choices = ["draft", "review", "approved", "rejected"]
[lifecycle]
field = "status"
initial = "draft"
abandoned = { review = "draft" }
[[lifecycle.transition]]
from = ["draft"]
to = "review"
label = "Send for review"
[[lifecycle.transition]]
from = ["review"]
to = "approved"
label = "Approve"
by = "workflow"
[[lifecycle.transition]]
from = ["review"]
to = "rejected"
label = "Reject"
by = "workflow"
'''
REQ_FLOW = '''id = "req-flow"
title = "Decide a request"
record = "Req"
[start]
to = "review"
[[state]]
id = "review"
[[state.work]]
id = "decide"
title = "Decide the request"
kind = "gate"
meaning = "I decide this request"
[[edge]]
id = "approve"
label = "Approve"
from = "review"
to = "approved"
[[edge]]
id = "approve-noted"
label = "Approve with a note"
from = "review"
to = "approved"
[[edge]]
id = "reject"
label = "Reject"
from = "review"
to = "rejected"
[[state]]
id = "approved"
terminal = true
[[state]]
id = "rejected"
terminal = true
'''


def test_a_record_page_says_each_place_its_workflow_moves_it_once_though_two_ways_lead_there(hub, server, monkeypatch):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    _type(hub, REQ.replace('workflow = { id = "req-flow", when = "record.status == \'review\'" }\n', ""), "Req")
    hub.approve_workflow(amara, "req-flow", hub.propose_workflow(rana, REQ_FLOW, "reqs")["version"])
    set_access(hub, "req-flow", start=["workshop-technician"],
               exits={e: ["workshop-technician"] for e in ("approve", "approve-noted", "reject")})
    _type(hub, REQ[:REQ.index('[[lifecycle.transition]]\nfrom = ["review"]')], "Req")  # the workflow makes the way out
    ref = f"Req/{hub.create_record(amara, 'Req', {'title': 'A new lathe'})['id']}"
    hub.move_record(amara, ref, "review")
    page = html.unescape(call(server, "GET", f"/records/{ref}", token(hub, "amara"))[1])
    strip = page.split('class="wf-strip"', 1)[1].split("</section>", 1)[0]
    stages = strip.split('<ol class="wfs">', 1)[1].split("</ol>", 1)[0]  # the strip's stages: where it came from, is and can go next
    approved = [x for x in stages.split("<li ") if ">Approved</span>" in x]
    assert strip.count(">Approved</span>") == 1 and len(approved) == 1  # one place, though two edges lead there
    # both ways there are offered, and the way to the other place, each once: together, at the strip's right
    ways = lambda text, o: len(re.findall(rf"/decide\?outcome={o}(?![-\w])", text))  # an outcome's button, not a longer name
    assert strip.count(">Rejected</span>") == 1 and stages.index(">Approved<") < stages.index(">Rejected<")
    for text in (strip, strip.split('class="wfs-acts"', 1)[1]):
        assert ways(text, "approve") == 1 and ways(text, "approve-noted") == 1 and ways(text, "reject") == 1
    assert "<h2>Decide</h2>" not in page
    # one who may not read all the workflow reads is told of a way off the main course only where a move of their own leads there
    strip_for = lambda who: call(server, "GET", f"/records/{ref}", token(hub, who))[1].split('class="wf-strip"', 1)[1].split("</section>", 1)[0]  # noqa: E731
    assert ">Rejected</span>" in strip_for("rana") and "/decide?outcome=" not in strip_for("rana")
    monkeypatch.setattr("nova.web.record_work.Viewer.full", lambda self, wf: False)
    assert ">Rejected</span>" not in strip_for("rana") and ">Approved</span>" in strip_for("rana")
    assert ">Rejected</span>" in strip_for("amara")


def test_who_viewed_a_record_says_how_in_words_never_an_id(hub, server):
    """A policy owner reads who opened a record and how: in a piece of work (by its title and a link where they may
    open it: ``tests/test_track_subjects.py``), from a record by its title, never the item's, run's or record's id."""
    _jobs(hub)
    ref, run = _job(hub)
    iid, title = item_for(hub, run, "work"), "Fit the new hinge"
    hub.db.items.set(iid, {"title": title})
    other = _customer(hub)[0]
    hub.note_view(M(hub, "liam"), ref, how=f"work item {iid}")
    hub.note_view(M(hub, "noor"), ref, how=f"linked to {other}")
    page = call(server, "GET", f"/records/{ref}?tab=history", token(hub, "rana"))[1]
    viewed = page.split("<h3>Who viewed it</h3>", 1)[1].split("</table>", 1)[0]
    name = hub.workflow(run["workflow_id"], run["version"])[0].title
    assert f"<td>In the work “{name}”, which you may not open</td>" in viewed   # hers to audit, not to open: what kind of work it was
    assert title not in viewed and iid not in viewed and run["id"] not in viewed
    assert "Linked from <a href=" in viewed and f"linked to {other}" not in viewed
    assert "work item item-" not in viewed
