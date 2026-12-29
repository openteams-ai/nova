"""Who may see a record and who may change it, on its page (#682): the quiet word at its top when something limits it, and the panel where
limits are read, set, changed and lifted. Nothing is saved that was not told first."""
import re
import urllib.parse

import pytest

from chrome_helper import chrome_tab
from conftest import M, off_the_list, tree_org
from dmstree import doc, folder, ref, space
from nova.limits import CHANGE, SEE
from nova.web.server import App
from test_portal_uploads_and_checklists import school, signed_in  # noqa: F401
from test_record_head import KEYS, UNTIL, menu, site, top, visit_run, words  # noqa: F401
from test_record_on_a_phone import FAINT, SMALL
from test_limits import may_limit

pytestmark = pytest.mark.usefixtures("at_a_page")   # who limits a record does it on a page of Nova's


@pytest.fixture()
def kept(hub):
    """Documents in a folder in a space, and Rana who may limit them: ``(the hub, the space, the folder, the document)``."""
    tree_org(hub)
    website = ref(space(hub, "Website"))
    contracts = ref(folder(hub, "rana", "Contracts", website))
    may_limit(hub, "Document", "document-controller")
    return hub, website, contracts, ref(doc(hub, "rana", "Lease", contracts))


def on(hub, at, kind=SEE):
    """Who is on the limit a record has: its people and its groups; None where it has none."""
    x = getattr(hub.limits_told(M(hub, "rana"), at), kind)
    return x and (set(x.people), set(x.groups), x.why)


def ask(hub, method, path, who="rana", form=()):
    """(status, where it sends the browser, the page), for ``who`` signed in there: a field may be there more than once."""
    head = {"cookie": f"nova_session={hub.start_session(M(hub, who))}", "sec-fetch-site": "same-origin", "content-type": "application/x-www-form-urlencoded"}
    code, got, page = App(hub, dev=False).handle(method, path, head, urllib.parse.urlencode(list(form)).encode())
    return code, got.get("Location") or got.get("X-Redirect") or "", page.decode()


def panel(hub, at, who="rana"):
    code, _, page = ask(hub, "GET", f"/records/{at}/limits", who)
    assert code == 200, page[-400:]
    return page.split("<div data-modal-body>", 1)[1].split("</main>", 1)[0]


def hidden(page) -> dict:
    return dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', page))


def part(page, name) -> str:
    return re.search(rf'data-told-part="{name}"[^>]*>(.*?)</div>', page, re.S).group(1)


def only(*who, kind=SEE, **more) -> list:
    """The form, filled in: this kind limited to ``who``, the other open to everyone."""
    other = CHANGE if kind == SEE else SEE
    return [(f"{kind}_who", "some"), *((kind, w) for w in who), (f"{other}_who", "everyone"), ("see_seen", ""), ("change_seen", ""), *more.items()]


def test_a_record_says_beside_its_title_that_something_limits_it_and_nothing_when_nothing_does(hub, kept):
    s, _, contracts, lease = kept
    assert "rec-limit" not in top(hub, lease)
    s.set_limit(M(hub, "rana"), contracts, SEE, ["rana", "sam"])
    for at in (contracts, lease):   # by its own, or by one on what it is kept in
        head = top(hub, at, who="rana")
        said = re.search(r'<a class="rec-limit" href="([^"]*)" data-modal>(.*?)</a>', head)
        assert said.group(1) == f"/records/{at}/limits" and words(said.group(2)) == "Limited to 2 people", at
        assert head.index("</h1>") < said.start() < head.index('class=actions')
    s.set_limit(M(hub, "rana"), contracts, SEE, ["rana"])
    assert "Limited to you" in top(hub, lease, who="rana")
    s.lift_limit(M(hub, "rana"), contracts, SEE)
    s.set_limit(M(hub, "rana"), lease, CHANGE, ["rana"])
    assert "Changes are limited" in words(top(hub, lease)) and "rec-limit" not in top(hub, contracts)


def test_whoever_opens_a_record_finds_who_may_see_it_in_its_menu(hub, kept):
    _, website, contracts, lease = kept
    for who in ("rana", "liam"):
        for at in (website, contracts, lease):
            assert menu(top(hub, at, who=who))["Who may see this"] == f"/records/{at}/limits", (who, at)
    assert "Who may see this" not in menu(top(hub, hub.definition_ref("type", "Document"), who="rana"))   # (Nova keeps it itself)


def test_who_may_not_change_a_limit_reads_it_and_why_they_may_not(hub, kept):
    s, website, contracts, lease = kept
    said = panel(hub, lease, "liam")
    assert "<form" not in said and "<input" not in said
    assert "Who may see it Everyone here Who may change it Everyone in the groups Document author and Document controller" in words(said)
    assert f"only the group {hub.role('document-controller')['name']} may limit controlled documents in Website" in words(said)
    visit = hub.engine.run(visit_run(hub)["id"])["record"]
    assert "Nobody may limit visits yet" in words(panel(hub, visit, "amara"))   # (no group is on that list)
    s.set_limit(M(hub, "rana"), lease, SEE, ["liam", "rana"], ["document-author"], "It is not signed yet")
    said = panel(hub, lease, "liam")
    group = hub.role("document-author")["name"]
    assert f"{group}, {M(hub, 'liam')['name']} and {M(hub, 'rana')['name']}" in words(said).replace(" ,", ",") and 'href="/records/UserGroup/document-author"' in said
    assert "It is not signed yet" in said and f"Set by {M(hub, 'rana')['name']}" in said
    code, _, _ = ask(hub, "POST", f"/records/{lease}/limits", "liam", only("member:liam"))
    assert code == 409 and on(hub, lease)[0] == {"liam", "rana"}
    code, _, _ = ask(hub, "POST", f"/records/{lease}/limits/told", "liam", only("member:liam"))
    assert code == 403


def test_the_panel_says_first_who_sees_it(hub, kept):
    """By the groups that the permission specification lets in; and once something limits that, the people by name."""
    s, _, contracts, lease = kept
    for who in ("rana", "liam"):
        said = words(panel(hub, lease, who))
        assert "it now:" not in said and said.index("Who may see it Everyone here") < said.index("Everyone in the groups Document author and Document controller")
    s.set_limit(M(hub, "rana"), contracts, SEE, ["rana", "sam"])
    for who, at in (("rana", contracts), ("rana", lease), ("sam", lease)):
        said = words(panel(hub, at, who))
        now = f"2 people see it now: {M(hub, 'rana')['name']} and {M(hub, 'sam')['name']}"
        assert now in said and said.index(now) < said.index("Who may see it"), (who, at)
    assert "Who may see it Everyone the limit above lets in" in words(panel(hub, lease))


def test_the_panel_says_what_limits_it_from_further_up_and_only_that_there_is_one_where_the_reader_may_not_open_it(hub, kept, monkeypatch):
    s, website, contracts, lease = kept
    assert "Already limited" not in panel(hub, lease)
    s.set_limit(M(hub, "rana"), contracts, SEE, ["rana", "sam"])
    said = panel(hub, lease)
    above = said.split('class="limit-above"', 1)[1].split("</section>", 1)[0]
    assert f'href="/records/{contracts}"' in above and "The document folder" in above and M(hub, "sam")["name"] in above
    assert "Already limited" not in panel(hub, contracts)   # (its own is no limit from above)
    off_the_list(hub, monkeypatch, {"DocumentFolder"}, "rana")
    above = panel(hub, lease).split('class="limit-above"', 1)[1].split("</section>", 1)[0]
    assert "Something further up that you may not open" in above and "Contracts" not in above and contracts not in above


def test_the_first_save_tells_what_it_changes_and_the_second_saves_it(hub, kept, monkeypatch):
    """Without the script. (With it the panel has told it already: the test in a browser.)"""
    s, _, contracts, lease = kept
    real = hub.newly_kept_out
    monkeypatch.setattr(hub, "newly_kept_out", lambda *a: {**real(*a), "work": ["Read the lease"]})
    form = only("member:rana", "group:document-author", why="Until it is signed")
    code, _, page = ask(hub, "POST", f"/records/{lease}/limits", form=form)
    assert code == 422 and on(hub, lease) is None and "Not saved yet" in page
    follows = words(part(page, "follows").replace("&#x27;", "'"))
    assert "No longer see it:" in follows and M(hub, "liam")["name"] in follows and M(hub, "sam")["name"] not in follows
    assert "Open work that goes back to its group: Read the lease" in follows
    assert re.search(r'name="see_who" value="some" checked', page) and re.search(r'value="group:document-author" checked', page)
    assert 'name="why" maxlength="300" value="Until it is signed"' in page
    code, to, _ = ask(hub, "POST", f"/records/{lease}/limits", form=[*form, ("told", hidden(page)["told"])])
    assert (code, to) == (303, f"/records/{lease}")
    assert on(hub, lease) == ({"rana"}, {"document-author"}, "Until it is signed") and on(hub, lease, CHANGE) is None


def test_work_that_nobody_left_could_do_is_warned_of_before_anything_else(hub, kept, monkeypatch):
    """The core finds it (``newly_kept_out``); what is seen here is that the panel says it, and first."""
    _, _, _, lease = kept
    real, told = hub.newly_kept_out, {"work": ["Read the lease"], "nobody": ["Approve the lease"], "records": ["Annex"]}
    monkeypatch.setattr(hub, "newly_kept_out", lambda *a: {**real(*a), **told})
    follows = part(ask(hub, "POST", f"/records/{lease}/limits", form=only("member:rana"))[2], "follows")
    said = [words(x) for x in re.findall(r"<li.*?</li>", follows)]
    assert said[0].startswith("Nobody left can do this work: Approve the lease") and 'class="limit-warn"' in follows.split("</li>", 1)[0]
    assert said[1].startswith("No longer see it:") and said[2] == "Open work that goes back to its group: Read the lease"
    assert said[3] == "Open records that go to whoever has what they are kept in: Annex"
    monkeypatch.setattr(hub, "newly_kept_out", real)   # and with none of it, not a word
    follows = part(ask(hub, "POST", f"/records/{lease}/limits", form=only("member:rana"))[2], "follows")
    assert "Nobody left" not in follows and "Open records" not in follows


def test_a_choice_that_was_changed_after_it_was_told_is_told_again(hub, kept):
    s, _, _, lease = kept
    _, _, page = ask(hub, "POST", f"/records/{lease}/limits", form=only("member:rana", "member:sam"))
    code, _, again = ask(hub, "POST", f"/records/{lease}/limits", form=only("member:rana", told=hidden(page)["told"]))
    assert code == 422 and on(hub, lease) is None and M(hub, "sam")["name"] in part(again, "follows")


def test_a_refusal_stands_beside_the_question_it_is_about_and_nothing_follows(hub, kept):
    s, _, _, lease = kept
    code, _, page = ask(hub, "POST", f"/records/{lease}/limits", form=only("member:sam", kind=CHANGE))
    assert code == 422 and on(hub, lease, CHANGE) is None
    assert "You are not on it yourself: you would no longer change it" in part(page, CHANGE) and part(page, SEE) == ""
    assert part(page, "follows") == "" and "told" not in hidden(page)
    _, _, page = ask(hub, "POST", f"/records/{lease}/limits", form=only())
    assert "Name at least one person or group" in part(page, SEE)


def test_lifting_a_limit_says_who_newly_sees_it(hub, kept):
    s, _, _, lease = kept
    x = s.set_limit(M(hub, "rana"), lease, SEE, ["rana"])
    form = [("see_who", "everyone"), ("see", "member:rana"), ("change_who", "everyone"), ("see_seen", x.at), ("change_seen", "")]
    code, _, page = ask(hub, "POST", f"/records/{lease}/limits", form=form)
    follows = words(part(page, "follows"))
    assert code == 422 and "Newly see it:" in follows and M(hub, "liam")["name"] in follows and "Nobody who sees it now is kept out" in follows
    code, _, _ = ask(hub, "POST", f"/records/{lease}/limits", form=[*form, ("told", hidden(page)["told"])])
    assert code == 303 and on(hub, lease) is None


def test_two_at_once_are_told_who_was_first_and_what_was_chosen_stays(hub, kept):
    s, _, _, lease = kept
    may_limit(hub, "Document", "document-author")
    s.set_limit(M(hub, "sam"), lease, SEE, ["sam", "rana"])
    code, _, page = ask(hub, "POST", f"/records/{lease}/limits", form=only("member:rana", "member:liam", why="For the lawyer"))
    assert code == 409 and on(hub, lease)[0] == {"sam", "rana"}
    assert f"{M(hub, 'sam')['name']} changed who may see it while you had this open" in page
    assert 'value="member:liam" checked' in page and 'value="member:sam" checked' not in page and 'value="For the lawyer"' in page
    now = hidden(page)
    assert now["see_seen"] == hub.limits_told(M(hub, "rana"), lease).see.at
    code, _, _ = ask(hub, "POST", f"/records/{lease}/limits", form=[*only("member:rana", "member:liam")[:-2], ("see_seen", now["see_seen"]), ("change_seen", ""), ("told", now["told"])])
    assert code == 303 and on(hub, lease)[0] == {"rana", "liam"}


def test_somebody_named_whom_being_named_does_not_let_in_is_said_to_be_kept_out_still(hub, kept):
    s, _, contracts, lease = kept
    s.set_limit(M(hub, "rana"), contracts, SEE, ["rana", "sam"])
    _, _, page = ask(hub, "POST", f"/records/{lease}/limits/told", form=only("member:rana", "member:liam"))
    assert f"Named, but still kept out: {M(hub, 'liam')['name']}." in words(part(page, "follows"))


def test_the_history_tells_who_was_on_a_limit_before_and_after_and_why(hub, kept):
    s, _, contracts, lease = kept
    rana, group = M(hub, "rana"), hub.role("document-author")["name"]
    s.set_limit(rana, lease, SEE, ["rana"], ["document-author"], "Until it is signed")
    s.set_limit(rana, lease, SEE, ["rana", "liam"])
    s.lift_limit(rana, lease, SEE)
    s.set_limit(rana, lease, CHANGE, ["rana"])
    s.set_limit(rana, contracts, SEE, ["rana"])   # (told in the folder's own)
    hub.track.append(rana, "limit.opened", lease, data={"kind": SEE, "person": "liam", "why": "Rana has left"})
    rows = [(r["change"], r["before"], r["after"], r["note"], r["version"]) for r in hub.history_rows(rana, lease) if "who may" in r["change"]]
    me, liam = rana["name"], M(hub, "liam")["name"]
    assert rows == [("Limited who may see it", "Everyone who may", f"{group} and {me}", "Until it is signed", None),
                    ("Changed who may see it", f"{group} and {me}", f"{liam} and {me}", "", None),
                    ("Lifted the limit on who may see it", f"{liam} and {me}", "Everyone who may", "", None),
                    ("Limited who may change it", "Everyone who may", me, "", None),
                    ("Put on the list of who may see it, as nobody on it could sign in", "—", liam, "Rana has left", None)]


# ---- in a browser
def press(chrome, tab, key):
    for kind in ("keyDown", "keyUp"):
        chrome.call("Input.dispatchKeyEvent", {"type": kind, **KEYS[key]}, tab)


@pytest.mark.integration   # a browser
def test_the_panel_tells_what_a_choice_changes_as_it_is_made_and_one_save_saves_it(hub, kept, site):  # noqa: F811
    s, _, _, lease = kept
    liam = M(hub, "liam")["name"]
    with chrome_tab(f"{site}/records/{lease}", cookie=("nova_as", "rana"), window=(1280, 900)) as (chrome, tab, run):
        run("document.querySelector('.rec-menu > summary').click()")
        run("document.querySelector('.rec-menu a[href$=\"/limits\"]').click()")
        assert run(UNTIL % "document.querySelector('dialog[open] form.limit-form .pick input')")
        assert run("getComputedStyle(document.querySelector('.limit-who')).display") == "none"   # (everyone: nobody to pick)
        assert run("document.activeElement.name") == "see_who"
        run("document.querySelector('dialog input[name=see_who][value=some]').click()")
        assert run("document.querySelector('.limit-who').checkVisibility()")
        assert run("document.querySelector('.limit-who .pick-chips').textContent").startswith(M(hub, "rana")["name"])   # whoever limits it is on it
        assert run(UNTIL % "document.querySelector('.limit-follows input[name=told]') && document.querySelector('.limit-follows h3')")
        assert liam in run("document.querySelector('.limit-follows').textContent")
        run("document.querySelector('.limit-who .pick input').focus()")
        chrome.call("Input.insertText", {"text": liam.split()[0]}, tab)
        assert run(UNTIL % "document.querySelector('dialog [role=option]')")
        press(chrome, tab, "Enter")
        assert run(UNTIL % f"!document.querySelector('.limit-follows').textContent.includes({liam!r})")
        run("setTimeout(() => document.querySelector('dialog button.primary').click(), 0)")
        chrome.event("Page.loadEventFired")   # one Save: the panel had told it
        assert run("document.querySelector('.rec-limit').textContent") == "Limited to 2 people"
    assert on(hub, lease)[0] == {"rana", "liam"}


@pytest.mark.integration   # a browser
def test_the_panel_fits_a_phone_and_is_read_in_the_dark(hub, kept, site):  # noqa: F811
    s, _, contracts, lease = kept
    s.set_limit(M(hub, "rana"), contracts, SEE, ["rana", "sam"])
    s.set_limit(M(hub, "rana"), lease, SEE, ["rana", "sam"], why="Until it is signed")
    for who in ("rana", "sam"):
        for at in ("", "/limits"):
            with chrome_tab(f"{site}/records/{lease}{at}", cookie=("nova_as", who), window=(390, 844)) as (_, _, run):
                assert run("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), (who, at)
                small = [s for s in run(SMALL) if s[2] != "crumbs"]   # (the path above a page is every page's)
                assert small == [], (who, at, small)
                for theme in ("light", "dark"):
                    run(f"document.documentElement.dataset.theme = '{theme}'")
                    assert run(FAINT) == {}, (who, at, theme)


def test_a_record_whose_type_has_pages_of_its_own_and_a_view_have_the_panel_and_the_question_too(hub, kept):
    """Every way there from its page is answered: the menu's two, the word beside its title, what the panel asks as a choice is made, and Save."""
    _, website, *_ = kept
    customer = hub.create_record(M(hub, "jo"), "Customer", {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1980-02-03"})
    table = {"title": "Documents", "kind": "table", "type": "Document", "columns": ["title"]}
    view = hub.create_record(M(hub, "rana"), "View", {"name": "What there is", "space": {"reference": website}, "widgets": [table]})
    for who, at in (("jo", ref(customer)), ("rana", ref(view))):
        def got(path, method="GET", form=()):
            code, to, page = ask(hub, method, path, who, form)   # noqa: B023
            assert code in (200, 303, 422), (path, code)
            return to or page
        may_limit(hub, at.split("/")[0], hub.roles_of(who)[0])
        own = f"/records/{at}"   # (a customer's file is at /customers/…, and links here)
        assert App(hub, dev=False).record_href(at).startswith("/customers/") == (who == "jo")
        ways = set(re.findall(r'href="([^"]*/(?:limits|why))"', got(own)))
        assert len(ways) == 2 and all("data-modal-body" in got(way) for way in ways), (at, ways)
        assert "data-modal-body" in got(re.search(r'<form method="get" action="([^"]*/why)"', got(f"/records/{at}/why")).group(1))
        said = panel(hub, at, who)
        asks, save = (re.search(rf' {name}="([^"]*/limits[^"]*)"', said).group(1) for name in ("data-told-by", "action"))
        assert "Who sees it, once saved" in got(asks, "POST", only(f"member:{who}")), at
        got(save, "POST", only(f"member:{who}", told=hidden(got(save, "POST", only(f"member:{who}")))["told"]))
        assert list(hub.limits_told(M(hub, who), at).see.people) == [who], at
        assert set(re.findall(r'class="rec-limit" href="([^"]*)"', got(own))) <= ways, at
        assert "rec-limit" in got(own), at


def test_a_customers_file_says_beside_their_name_that_something_limits_it(hub):
    """On the file and on a view of it, with the way to the panel; nothing where nothing does."""
    jo = M(hub, "jo")
    at = ref(hub.create_record(jo, "Customer", {"name": [{"given": ["Ada"], "family": "Lane"}], "birthDate": "1980-02-03"}))
    may_limit(hub, "Customer", hub.roles_of("jo")[0])
    own = App(hub, dev=False).record_href(at)
    view = next(v.id for v in hub.record_views(jo, "Customer"))
    banner = lambda path: ask(hub, "GET", path, "jo")[2].split('class="subject-banner"', 1)[1].split("<dl", 1)[0]   # noqa: E731
    assert own.startswith("/customers/") and "rec-limit" not in banner(own)
    hub.set_limit(jo, at, SEE, ["jo", "amara"])
    for path in (own, f"{own}?view={view}"):
        said = banner(path)
        way = re.search(r'</h1><a class="rec-limit" href="([^"]*)" data-modal>(.*?)</a>', said)
        assert way and words(way.group(2)) == "Limited to 2 people", (path, said)
        assert "data-modal-body" in ask(hub, "GET", way.group(1), "jo")[2]
    hub.lift_limit(jo, at, SEE)
    hub.set_limit(jo, at, CHANGE, ["jo"])
    assert "Changes are limited" in words(banner(own))


def test_what_a_limit_takes_from_the_portal_is_told_before_it_is_set(school, monkeypatch):  # noqa: F811
    """Whoever sees the record there, by name only to a reader who may open theirs, and that what they still send is not limited. Where it is their
    own record: that they can send nothing more, unless the portal's member is let in, and then it is kept in that record, so limited too."""
    _, who, _ = signed_in(school)
    of = ref(school.create_record(M(school, "ruth"), "Enrolment", {"sailor": who, "season": "2027", "status": "open", "still_needed": ["A waiver"]}))
    lead = school.roles_of("ruth")[0]
    for tid in ("Sailor", "Enrolment"):
        may_limit(school, tid, lead)
    told = lambda at, *more, kind=SEE: words(part(ask(school, "POST", f"/records/{at}/limits", "ruth", only("member:ruth", *more, kind=kind))[2], "follows"))   # noqa: E731
    stops, sends = "Booking and sending in the portal stops", "What they still send comes in as a record of its own, which is not limited."
    assert f"They will no longer see it in the portal: Jo Hatfield. {sends}" in told(of) and stops not in told(of)
    assert "portal" not in told(of, kind=CHANGE)
    said = told(who)
    assert "They will no longer see it in the portal: Jo Hatfield" in said and stops in said and sends not in said
    said = told(who, *(f"group:{g}" for g in school.roles_of("sail-portal")))
    assert "They will no longer see it" in said and stops not in said and sends not in said
    assert school.limits_told(M(school, "ruth"), of).see is None   # nothing is saved yet
    off_the_list(school, monkeypatch, {"Sailor"}, "ruth")
    assert f"Somebody will no longer see it in the portal. {sends}" in told(of) and "Jo Hatfield" not in told(of)
