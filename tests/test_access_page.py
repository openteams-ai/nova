"""The read-only access page, /settings/access: what each person and each group may do (each record type's five actions, each
workflow's start and exits, the organization's powers), read from the lists (nova/web/access_pages.py,
nova/access_edit.py). ``/access`` is another page (who looked at a file) and is not changed. The boatyard is the organization
(una and finn own policy; bo and mel do not; yard-agent is an agent)."""

import re

from conftest import kept_by_schemes, M
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)

FORM = {"content-type": "application/x-www-form-urlencoded"}


def _as(mid):
    return {"cookie": f"nova_as={mid}", "sec-fetch-site": "same-origin", **FORM}


def _get(hub, mid, path):
    from nova.web.server import App
    return App(hub, dev=True).handle("GET", path, _as(mid), b"")


def _cells(page: bytes, label: str) -> list[str]:
    """The cells of the table row whose first cell is ``label`` (its link text), as text: the first is the label."""
    import html
    for tr in re.findall(r"<tr>.*?</tr>", page.decode(), re.S):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)]
        first = html.unescape(re.sub(r"<div.*", "", re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", tr, re.S)[0], flags=re.S))
        if re.sub(r"<[^>]+>", "", first).strip() == label:
            return [label, *cells[1:]]
    raise AssertionError(f"no row for {label}")


ACTIONS = ("view", "create", "edit", "delete", "move")


def test_the_page_is_linked_from_settings_and_is_read_by_owners_and_member_admins_only(yard):  # noqa: F811
    hub, _ = yard
    code, _, landing = _get(hub, "una", "/settings")
    assert b'href="/settings/access"' in landing and b"Who may do what" in landing and b'href="/access"' in landing
    assert _get(hub, "una", "/settings/access")[0] == 200
    code, _, page = _get(hub, "mel", "/settings/access")
    assert code == 403 and b"read by the policy owners" in page
    assert _get(hub, "una", "/access")[0] == 200       # the privacy report of who looked at a file is as it was


def test_by_person_lists_everyone_and_what_one_person_may_do_is_what_the_checker_says(yard):  # noqa: F811
    hub, _ = yard
    code, _, index = _get(hub, "una", "/settings/access")
    assert code == 200 and b"By person" in index and b"By group" in index
    for who in ("bo", "mel", "una", "yard-agent", "dock-portal"):
        assert f'href="/settings/access?by=person&amp;id={who}"'.encode() in index
    for mid in ("mel", "bo", "yard-agent", "una"):
        code, _, page = _get(hub, "una", f"/settings/access?by=person&id={mid}")
        assert code == 200
        for t, label in (("Job", "Yard job"), ("Holder", "Berth holder"), ("Vessel", "Vessel")):
            want = ["Yes" if hub.allowed(M(hub, mid), a, ("type", t)) else "—" for a in ACTIONS] + ["—"]   # (nobody is on a Limit list here)
            assert _cells(page, label)[1:] == want, (mid, t)
        for power in ("policy_owner", "member_admin", "break_glass"):
            label = {"policy_owner": "Policy owner", "member_admin": "Member admin", "break_glass": "Break glass"}[power]
            assert _cells(page, label)[1] == ("Yes" if hub.allowed(M(hub, mid), power, ("org",)) else "—")
    assert _cells(_get(hub, "una", "/settings/access?by=person&id=una")[2], "Policy owner")[1] == "Yes"
    assert _cells(_get(hub, "una", "/settings/access?by=person&id=mel")[2], "Policy owner")[1] == "—"


def test_a_workflows_row_says_whether_they_start_it_and_which_exits_they_take(yard):  # noqa: F811
    hub, _ = yard
    _, _, page = _get(hub, "una", "/settings/access?by=person&id=mel")
    text = page.decode()
    wf = text[text.index("<h2>Workflows</h2>"):]
    line = re.sub(r"<[^>]+>", "|", re.search(r"<tr><th scope=\"row\"><a href=\"/workflows/yard-job/access\">.*?</tr>", wf, re.S).group(0))
    assert "Yes" in line and "Go ahead" in line and "Drop the job" in line     # the dock office agrees the estimate
    assert "Estimated" not in line and "Finished" not in line
    _, _, bo = _get(hub, "una", "/settings/access?by=person&id=bo")
    bo_wf = bo.decode()[bo.decode().index("<h2>Workflows</h2>"):]
    assert "Finished" in bo_wf and not hub.allowed(M(hub, "bo"), "start", ("workflow", "yard-job"))


def test_by_group_reads_the_lists_and_names_who_is_in_the_group(yard):  # noqa: F811
    hub, _ = yard
    code, _, index = _get(hub, "una", "/settings/access?by=group")
    assert code == 200 and b'href="/settings/access?by=group&amp;id=shipwright"' in index and b"Everyone" in index
    code, _, page = _get(hub, "una", "/settings/access?by=group&id=shipwright")
    assert code == 200 and b"Shipwright" in page and b"Bo Zwicker" in page and b'href="/records/UserGroup/shipwright"' in page
    assert _cells(page, "Yard job")[1:] == ["Yes"] * 5 + ["—"]
    assert _cells(page, "Berth holder")[1:] == ["Yes", "—", "—", "—", "—", "—"]       # the shipwrights only read berth holders
    assert _cells(page, "Policy owner")[1] == "—"
    lead = _get(hub, "una", "/settings/access?by=group&id=yard-lead")[2]
    assert _cells(lead, "Policy owner")[1] == "Yes" and _cells(lead, "Member admin")[1] == "Yes"
    assert _get(hub, "una", "/settings/access?by=group&id=nobody-here")[0] == 404
    assert _get(hub, "una", "/settings/access?by=person&id=nobody-here")[0] == 404


def test_the_page_follows_a_change_to_the_lists_and_names_everyone_where_the_lists_do(yard, monkeypatch):  # noqa: F811
    kept_by_schemes(yard[0], monkeypatch)
    hub, _ = yard
    una, finn = M(hub, "una"), M(hub, "finn")
    row = hub.propose_access(una, ("scheme", "berths"), {"view": ["everyone"], "delete": ["yard-lead"]})
    hub.approve_policy(finn, "access", "scheme:berths", row["version"])
    assert [m["kind"] for m in hub.group_members("online-desk")] == ["service"]
    online = _get(hub, "una", "/settings/access?by=group&id=online-desk")[2]
    assert _cells(online, "Berth holder")[1:] == ["—"] * 6                           # Everyone is every person, never an agent
    shipwright = _get(hub, "una", "/settings/access?by=group&id=shipwright")[2]
    assert _cells(shipwright, "Berth holder")[1:] == ["Yes", "—", "—", "—", "—", "—"]    # view, through Everyone only
    lead = _get(hub, "una", "/settings/access?by=group&id=yard-lead")[2]
    assert _cells(lead, "Berth holder")[4] == "Yes"
    for mid in ("mel", "bo"):                                                       # the page agrees with the checker
        p = _get(hub, "una", f"/settings/access?by=person&id={mid}")[2]
        assert _cells(p, "Berth holder")[1:] == ["Yes" if hub.allowed(M(hub, mid), a, ("type", "Holder")) else "—"
                                                   for a in ACTIONS] + ["—"]
        assert _cells(p, "Berth holder")[4] == "—"


def test_the_pages_read_in_a_narrow_window(yard):  # noqa: F811
    hub, _ = yard
    for path in ("/settings/access", "/settings/access?by=person&id=bo", "/settings/access?by=group&id=yard-lead",
                 "/define/types/Job/access", "/workflows/yard-job/access", "/records/UserGroup/yard-lead"):
        _, _, page = _get(hub, "una", path)
        text = page.decode()
        assert 'name="viewport"' in text and "width=device-width" in text
        assert text.count("<table") == text.count('<div class="tablewrap"><table') or path.startswith("/records/")
