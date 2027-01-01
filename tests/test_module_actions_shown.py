"""The actions that are Python in a package, to be read under Actions (#769): each listed once with the steps that use it, a page each with
its code, and only for whoever may read the organization's action definitions. The organization is ``tree_org``'s (the modules it runs),
with rana, a policy owner."""
import html
import re

import pytest

from conftest import M, tree_org
from nova import overlay_scripts
from nova import pack as packmod
from nova.web.server import App


@pytest.fixture
def hub(hub):
    tree_org(hub)
    return hub


def get(hub, who: str, path: str) -> tuple[int, str]:
    code, head, body = App(hub, dev=True).handle("GET", path, {"cookie": f"nova_as={who}"}, b"")
    if code in (301, 302, 303):
        return get(hub, who, dict(head)["Location"])
    return code, body.decode()


def shipped(hub) -> dict:
    return {key: m for m in (*hub.pack.modules, *hub.pack.connectors) for key in m.actions}


def rows(page: str) -> dict[str, str]:
    """The lines of the table "From modules", by the action each is of."""
    section = re.search(r'<section class="section" id="from-modules".*?</section>', page, re.S)
    found = re.findall(r'<tr><td><a href="/actions/([^"]+)">.*?</tr>', section[0], re.S) if section else []
    lines = re.findall(r'<tr><td><a href="/actions/.*?</tr>', section[0], re.S) if section else []
    assert len(found) == len(set(found))
    return dict(zip(found, lines, strict=True))


def uses(hub, key: str) -> list[tuple[str, str]]:
    return [(w["workflow"].id, s.title or s.id) for w in hub.workflows()
            for s in (*w["workflow"].steps, *w["workflow"].on_cancel) if s.action == key]


def found(hub, who: str, words: str) -> list[str]:
    return [f.href for f in App(hub).settings_search(M(hub, who), words)]


def test_each_action_of_each_module_is_listed_once_with_how_many_steps_use_it(hub):
    want = shipped(hub)
    assert len({m.id for m in want.values()}) >= 1 and want
    for path in ("/actions", "/records/ActionDefinition"):
        code, page = get(hub, "rana", path)
        assert code == 200 and set(rows(page)) == set(hub.pack.actions) >= set(want), path
    listed = rows(page)
    for key, m in want.items():
        n = len(uses(hub, key))
        assert ("No step" if not n else "1 step" if n == 1 else f"{n} steps") in listed[key], key
        assert html.escape(m.organization["name"]) in listed[key], key


def test_the_page_of_one_names_every_step_that_uses_it_and_shows_its_own_code_and_no_form_that_changes_it(hub):
    some = 0
    for key in shipped(hub):
        code, page = get(hub, "rana", f"/actions/{key}")
        assert code == 200, key
        said = re.findall(r'<li><a href="/workflows/([^"]+)">(.*?)</a>', page)
        titles = {w["workflow"].id: w["workflow"].title for w in hub.workflows()}
        assert sorted((w, html.unescape(t)) for w, t in said) == sorted((w, f"{titles[w]}: {s}") for w, s in uses(hub, key)), key
        shown = html.unescape(re.search(r'<pre class="code">(.*?)</pre>', page, re.S)[1])
        source = (packmod.code_of(hub.pack.actions[key]) or "").rstrip()
        assert shown == source and re.match(r"(@.*\n)*def \w+\(", source), key
        assert page.count(f'href="/actions/{key}/edit"') == page.count("Make your own version") and f'action="/actions/{key}' not in page
        some += len(said)
    assert some


def test_the_page_of_its_module_links_each_and_the_search_finds_it(hub):
    for m in hub.pack.modules:
        if not m.actions:
            continue
        code, page = get(hub, "rana", f"/records/{hub.module_ref(m.id)}")
        assert code == 200
        for key in m.actions:
            assert page.count(f'<a href="/actions/{key}">') == 1, key
    key = min(shipped(hub))
    assert f"/actions/{key}" in found(hub, "rana", key)


def test_who_reads_no_records_of_the_actions_is_shown_none_of_it(hub):
    agent = next(m["id"] for m in hub.members("agent"))
    key = min(shipped(hub))
    assert not App(hub).may_read_actions(M(hub, agent))
    code, page = get(hub, agent, "/actions")
    assert code == 200 and "from-modules" not in page and key not in page
    code, page = get(hub, agent, f"/actions/{key}")
    assert code == 404 and "<pre" not in page
    assert f"/actions/{key}" not in found(hub, agent, key)
    mid = shipped(hub)[key].id
    for path in (f"/records/{hub.module_ref(mid)}", f"/modules/{mid}"):
        assert f"/actions/{key}" not in get(hub, agent, path)[1], path


def test_a_workflow_the_reader_may_not_open_is_neither_named_nor_counted(hub, monkeypatch):
    key, used = next((k, u) for k in sorted(shipped(hub)) if (u := uses(hub, k)))
    shut = {w for w, _ in used}
    real = App._shut_definition
    monkeypatch.setattr(App, "_shut_definition", lambda self, me, kind, did: (kind, did in shut) == ("workflow", True) or real(self, me, kind, did))
    page = get(hub, "rana", f"/actions/{key}")[1]
    titles = {w["workflow"].id: w["workflow"].title for w in hub.workflows()}
    for wid in shut:
        assert f"/workflows/{wid}" not in page and html.escape(titles[wid]) not in page
    assert "Some you may not open." in page and "No step uses it" not in page
    line = rows(get(hub, "rana", "/actions")[1])[key]
    assert "Some you may not open" in line and not re.search(r"\d+ steps?", line)


@pytest.mark.parametrize("path", ["/actions/nothing.here", "/actions/message.send", "/actions/..", "/actions/pack.py",
                                  "/actions/..%2F..%2Fpack.py", "/actions/dms.fill-document/edit"])
def test_what_is_no_installed_packages_action_is_not_found(hub, path):
    assert get(hub, "rana", path)[0] == 404


def test_the_code_and_the_words_in_it_are_escaped(hub):
    ns = overlay_scripts.run(".", "pine", {"scripts/a.py": b'def act(*_):\n    """Says <script>alert(1)</script>."""\n'
                                                          b'    return "</pre><script>alert(2)</script>"\n'})
    hub.pack.actions["pine.act"] = ns.a.act
    for path in ("/actions/pine.act", "/actions"):
        page = get(hub, "rana", path)[1]
        assert "<script>alert" not in page and "&lt;script&gt;alert(1)" in page, path
    assert "&lt;/pre&gt;&lt;script&gt;alert(2)" in get(hub, "rana", "/actions/pine.act")[1]


def test_the_code_is_that_of_the_bytes_that_were_run_read_through_a_wrapper():
    ns = overlay_scripts.run("/nowhere", "pine", {"scripts/a.py": b"import functools\n\n\ndef inner(x):\n    return x\n\n\n"
                                                                 b"def outer(fn):\n    def run(*a):\n        return fn(*a)\n"
                                                                 b"    return functools.wraps(fn)(run)\n\n\nact = outer(inner)\n"})
    assert packmod.code_of(ns.a.act) == "def inner(x):\n    return x\n"
    assert packmod.code_of(len) is None
