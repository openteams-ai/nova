"""Say "group", not "role": the words people read, and the few places the walk of the access pages found that said
something false or nothing at all (the transition dialog, the Team page's reasons, the CLI, a refusal, an approval's
confirmation, the settings' sidebar). The boatyard (una and finn own policy; bo and mel do not) is the organization, and
the test-only field station (tests/packs/station) for the pages of document control its walk visited."""

import html
import re
import urllib.parse
from types import SimpleNamespace

import pytest

from conftest import kept_by_schemes, M
from nova import cli
from nova.hub import Denied
from nova.web.server import App
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_groups_access import _at_the_gate, a_yard, new_keys, rewrite
from station import firm  # noqa: F401  (the field station, on document control)

FORM = {"content-type": "application/x-www-form-urlencoded"}


def _as(mid):
    return {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", **FORM}


def _get(hub, mid, path):
    return App(hub, dev=True).handle("GET", path, _as(mid), b"")


def _post(hub, mid, path, pairs):
    return App(hub, dev=True).handle("POST", path, _as(mid), urllib.parse.urlencode(pairs).encode())


def _text(page: bytes) -> str:
    """What a person reads: no scripts, styles or tags, and no attribute (an ARIA role is not a word on the screen), and no raw data."""
    page = re.sub(r"<(script|style|pre)\b.*?</\1>", " ", page.decode(), flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


# ---------------------------------------------------------------------------------------------- the transition dialog
def test_the_dialog_names_every_group_the_work_may_go_to_and_says_group(tmp_path, monkeypatch):
    """After the exit lists changed, the help under "who does it" named one group, with "role". It names them all."""
    hub, path = a_yard(tmp_path, monkeypatch, new_keys)
    item, step = _at_the_gate(hub)
    rewrite(path, lambda d: d["access"]["workflows"]["yard-job"]["exits"].update(drop=["yard-lead", "can-all"]))
    hub.review_pack(M(hub, "finn"))
    hub.upgrade_pack(M(hub, "una"))
    need = hub.engine.assignable("yard-job", "Yard job", step)
    assert need["groups"] == hub.work_takers(step) and len(need["groups"]) == 3
    words = hub.group_words(need["groups"])
    assert words == "Dock office, Yard lead or Can all"          # as the organization wrote them, in its order
    dialog = App(hub, dev=True)._assign_selects([need], {}, uid="t")
    assert f"It goes to this person, not to everyone in {words}." in dialog
    assert not re.search(r"\brole\b", _text(dialog.encode()), re.I)
    assert hub.group_words(["yard-lead"]) == "Yard lead" and hub.group_words([]) == "no group"


def test_a_sentence_names_a_group_as_a_group(yard):  # noqa: F811
    hub, _ = yard
    assert hub.role_name("yard-lead").endswith(" group") and not hub.role_name("yard-lead").endswith(" role")
    assert hub.role_name(["yard-lead", "dock-office"]).endswith(" groups")
    assert not re.search(r"\brole\b", hub.role_name(M(hub, "mel")["roles"]))


# ---------------------------------------------------------------------------------------------- the track
def test_the_track_says_groups_changed_and_names_the_groups(yard):  # noqa: F811
    """The event keeps its stored name (history is not rewritten); the track says "groups", with the groups' names."""
    hub, _ = yard
    hub.set_roles(M(hub, "una"), "bo", ["shipwright", "dock-office"])
    code, _, page = _get(hub, "una", "/track")
    shown = re.sub(r"<details>.*?</details>", " ", page.decode(), flags=re.S)   # (the raw data under Details keeps the ids)
    text = _text(shown.encode())
    assert code == 200 and "Member groups changed" in text and "Member roles" not in text
    line = text[text.index("Member groups changed"):][:300]
    assert "Dock office" in line and "dock-office" not in line and not re.search(r"\broles?\b", line, re.I)
    assert hub.track.list(limit=5)[0]["action"] == "member.roles_changed" or any(
        e["action"] == "member.roles_changed" for e in hub.track.list(limit=20))


# ---------------------------------------------------------------------------------------------- no page says role
PAGES = ["/", "/settings", "/settings/organization", "/settings/access", "/settings/access?by=person&id=chloe",
         "/settings/access?by=person&id=scout", "/settings/access?by=group", "/settings/access?by=group&id=director",
         "/settings/access?by=group&id=scout", "/settings/data-location", "/settings/connections",
         "/settings/analytics", "/team", "/team/new", "/team/chloe", "/team/scout", "/records/NovaModule", "/modules/dms",
         "/records/WorkflowDefinition", "/workflows/dms-document", "/workflows/dms-document/access", "/records/TypeDefinition",
         "/define/types/Document", "/define/types/Document/access", "/records/View", "/records/SkillDefinition", "/records",
         "/records/UserGroup", "/track", "/access", "/outbox", "/me/settings", "/search?q=group", "/settings/nothing"]


def test_no_page_the_access_walk_visited_says_role(firm):  # noqa: F811
    """The pages the walk of the access work visited, as the managing director sees them: no word "role" outside a job
    title (a member's own title is written by the organization, so it is taken out first)."""
    titles = [m["title"] for m in firm.members() if m.get("title")]
    app, bad = App(firm, dev=True), {}
    for path in PAGES:
        code, _, page = app.handle("GET", path, _as("sophie"), b"")
        text = _text(page)
        for t in titles:
            text = text.replace(t, " ")
        found = [text[max(0, m.start() - 50):m.end() + 40].replace("\n", " ") for m in re.finditer(r"\broles?\b", text, re.I)]
        if found:
            bad[path] = found[:3]
    assert not bad, bad


# ---------------------------------------------------------------------------------------------- the reasons, in one place
def test_the_cli_gives_the_reason_the_team_page_gives(yard, monkeypatch, capsys):  # noqa: F811
    """A group that approves changes waits for a second policy owner; the command line names the group and why, as the Team page."""
    hub, _ = yard
    monkeypatch.setattr(cli, "build_hub", lambda args: hub)
    una = M(hub, "una")
    reasons = hub.role_wait_reasons(una)
    cli.cmd_member(SimpleNamespace(sub="groups", as_member="una", id="mel", group=["dock-office", "yard-lead"]))
    out = capsys.readouterr().out
    if hub.role_request("mel"):
        assert "Yard lead waits for a second policy owner: it approves changes or manages members" in out
        assert "nova member approve-groups mel --as <another policy owner>" in out
        assert reasons["yard-lead"].endswith("it approves changes or manages members")
    else:   # a policy owner who also manages members gives it at once: nothing waits, nothing is said of it
        assert "waits" not in out


def test_the_team_page_gives_the_same_reasons_as_the_hub(yard):  # noqa: F811
    hub, _ = yard
    una = M(hub, "una")
    page = App(hub, dev=True)._role_reasons(una)
    assert page == hub.role_wait_reasons(una)


# ---------------------------------------------------------------------------------------------- a refusal names the change
def test_a_refused_approval_of_an_access_change_names_that_change(yard, monkeypatch):  # noqa: F811
    kept_by_schemes(yard[0], monkeypatch)
    hub, _ = yard
    row = hub.propose_access(M(hub, "una"), ("scheme", "yardwork"), {"delete": ["yard-lead"]})
    with pytest.raises(Denied) as e:
        hub.approve_policy(M(hub, "bo"), "access", "scheme:yardwork", row["version"])
    assert "may not approve a change to who may do what with Yard jobs records" in str(e.value)
    assert "the organization's settings" not in str(e.value)
    wf = hub.propose_access(M(hub, "una"), ("workflow", "yard-job"), {"start": ["yard-lead"]})
    with pytest.raises(Denied) as e:
        hub.approve_policy(M(hub, "bo"), "access", "workflow:yard-job", wf["version"])
    assert "may not approve a change to who may start and move " in str(e.value)


# ---------------------------------------------------------------------------------------------- approving says so
def test_approving_a_change_to_who_may_do_what_says_it_is_in_force(yard, monkeypatch):  # noqa: F811
    kept_by_schemes(yard[0], monkeypatch)
    hub, _ = yard
    row = hub.propose_access(M(hub, "una"), ("scheme", "yardwork"), {"delete": ["yard-lead"]})
    code, headers, _ = _post(hub, "finn", "/settings/policy/approve",
                             [("kind", "access"), ("key", "scheme:yardwork"), ("version", str(row["version"]))])
    assert code in (302, 303) and "done=approved" in headers["Location"]
    code, _, page = _get(hub, "finn", headers["Location"])
    assert code == 200 and "Approved and signed. It is in force now." in _text(page)
    assert "Approved and signed" not in _text(_get(hub, "finn", headers["Location"].split("?")[0])[2])   # said once


def test_declining_and_withdrawing_say_so_too(yard, monkeypatch):  # noqa: F811
    kept_by_schemes(yard[0], monkeypatch)
    hub, _ = yard
    row = hub.propose_access(M(hub, "una"), ("scheme", "yardwork"), {"delete": ["yard-lead"]})
    pairs = [("kind", "access"), ("key", "scheme:yardwork"), ("version", str(row["version"]))]
    code, headers, _ = _post(hub, "finn", "/settings/policy/withdraw", pairs)
    assert "done=declined" in headers["Location"] and "Declined." in _text(_get(hub, "finn", headers["Location"])[2])
    row = hub.propose_access(M(hub, "una"), ("scheme", "yardwork"), {"delete": ["yard-lead"]})
    code, headers, _ = _post(hub, "una", "/settings/policy/withdraw",
                             [("kind", "access"), ("key", "scheme:yardwork"), ("version", str(row["version"]))])
    assert "done=withdrawn" in headers["Location"] and "Withdrawn." in _text(_get(hub, "una", headers["Location"])[2])


def test_approving_a_group_change_on_the_team_page_says_so(yard):  # noqa: F811
    hub, _ = yard
    if not hub.can(M(hub, "una"), "member_admin", "organization:main"):
        pytest.skip("the boatyard's policy owner asks, and the other approves, in every case")
    hub.set_roles(M(hub, "una"), "mel", ["dock-office", "yard-lead"])
    if not hub.role_request("mel"):
        pytest.skip("this organization gives the group at once")
    code, headers, _ = _post(hub, "finn", "/team/mel/approve-roles", [])
    assert "done=approve-roles" in headers["Location"]
    assert "Approved. The change to their groups is in force." in _text(_get(hub, "finn", headers["Location"])[2])


# ---------------------------------------------------------------------------------------------- the settings' sidebar, the report
def _lit(page: bytes) -> list[str]:
    """The left panel's line that is lit as the current page."""
    return re.findall(r'<a class="ot-name ot-line" href="([^"]+)"[^>]* aria-current=page', page.decode())


def test_a_page_of_the_audit_is_lit_in_setup_for_whoever_may_read_it_and_the_settings_are_in_no_space(yard):  # noqa: F811
    hub, _ = yard
    assert _lit(_get(hub, "una", "/settings")[2]) == _lit(_get(hub, "una", "/settings/organization")[2]) == []
    assert _lit(_get(hub, "una", "/settings/access")[2]) == ["/settings/access"]
    code, _, page = _get(hub, "mel", "/settings/access")          # not hers to read: a clean refusal that lights nothing
    assert code == 403 and _lit(page) == []
    code, _, page = _get(hub, "una", "/settings/nothing")
    assert code == 404 and _lit(page) == []


def test_the_access_report_is_described_as_the_report_of_who_looked_at_a_file(yard):  # noqa: F811
    hub, _ = yard
    page = _get(hub, "una", "/records/Setup/setup")[2].decode()
    said = dict(re.findall(r'<li><a href="([^"]+)">[^<]+</a>: ([^<]+)\.</li>', page.partition('id="audit"')[2]))   # each says what it holds
    assert said["/access"] == "who opened, changed or exported a file, and when" and "who may read and write what" not in page
    assert "Who may do what" in _text(page.encode()) and "" not in said.values()


# ---------------------------------------------------------------------------------------------- refusals name groups
def test_the_workflows_list_names_the_groups_that_start_each_workflow(yard):  # noqa: F811
    hub, _ = yard
    code, _, page = _get(hub, "una", "/records/WorkflowDefinition")
    row = re.search(r"<tr><td><a href=\"/records/WorkflowDefinition/yard-job\">.*?</tr>", page.decode(), re.S).group(0)
    text = _text(row.encode())
    assert code == 200 and "Dock office, Online desk, Yard lead" in text and "dock-office" not in text


def test_a_refused_move_names_the_groups_that_may_move_it_not_the_scheme(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, new_keys)
    hub.authz.write([("group:can-all", "member", "member:ann")])
    rec = hub.create_record(M(hub, "ann"), "Logbook", {"note": "Old tides", "state": "open"})
    ref, rt = f"Logbook/{rec['id']}", hub.record_type("Logbook")
    raw = hub.records.read("Logbook", rec["id"])
    close = next(t for t in rt.lifecycle["transition"] if t["to"] == "closed")
    why = hub.move_refusal(M(hub, "vic"), rt, ref, raw, close)     # vic may only view logbooks
    assert why == "moving a logbook entry is for the Can all or Can move groups"
    assert "needs writing" not in why and "logbooks" not in why


def test_a_refused_start_and_a_refused_create_name_who_may(tmp_path, monkeypatch):
    hub, _ = a_yard(tmp_path, monkeypatch, new_keys)
    bo = M(hub, "bo")                                                  # a shipwright: not on the Start list
    title = hub.workflow("yard-job")[0].title
    with pytest.raises(Denied) as e:
        hub.engine.start(bo, "yard-job")
    assert str(e.value) == f"Bo Zwicker may not start {title}: only Dock office, Online desk or Yard lead may"
    with pytest.raises(Denied) as e:                                   # vic only views logbooks
        hub.create_record(M(hub, "vic"), "Logbook", {"note": "x", "state": "open"})
    assert str(e.value) == "Vic Hart may not make logbook entries: only Can all or Can create may"   # the Create list's groups, and no other's
