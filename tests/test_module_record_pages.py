"""The page of a module's record (nova/web/installed_pages.py, #755): what a policy owner does there, and what everybody else is told. The organization
is tests/test_module_records.py's."""
import html
import re

from conftest import M
from nova.module_records import MODULE_TYPE
from nova.setup_space import SETUP_REF
from nova.web.server import App
from test_module_added import _add, keys, made, trust  # noqa: F401 - fixtures too
from test_module_added_pages import _at, _fields, _get, _post
from test_module_kept import _organization, _pump, _put_in, mods  # noqa: F401 - mods is a fixture
from test_module_records import PUMP, rec, refused, says


def _main(page: str) -> str:
    return re.sub(r"<(script|style|svg)\b.*?</\1>", "", page.partition("<main")[2], flags=re.S)


def test_a_policy_owner_does_on_the_records_page_what_the_modules_own_page_had(tmp_path, mods, made):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    for path in ("/modules/pump", f"/records/{PUMP}"):   # one page, at both addresses
        page = _main(_get(hub, "lee", path))
        assert "Upgrade from version 1 to version 2" in page and 'action="/modules/pump/remove"' in page and "Waiting for approval" in page, path
        assert "Version 2 waits for a policy owner to review it." in page and 'href="/records/TypeDefinition/Pump"' in page, path
        fields = _fields(page, "/modules/pump/review-code")
    assert _post(hub, "lee", "/modules/pump/review-code", **fields)[0] == 303
    page = _get(hub, "kai", f"/records/{PUMP}")
    assert "waits for a policy owner who did not review it to put it in force." in page
    assert _post(hub, "kai", "/modules/pump/upgrade", **_fields(page, "/modules/pump/upgrade"))[0] == 303 and says(hub) == ("installed", "2", None)
    assert "Version 2 is running" in _get(hub, "lee", f"/records/{PUMP}")


def test_the_page_of_a_module_that_is_gone_says_so_and_one_never_installed_has_its_own(tmp_path, mods, made):  # noqa: F811
    import shutil
    _, hub = _organization(tmp_path, mods)
    _pump(mods, "1", "valve", label="Valve")
    assert hub.module_ref("valve") is None and "Install version 1" in _get(hub, "lee", "/modules/valve")
    _add(hub, made("3", "horn"))
    hub.drop_module_package(M(hub, "lee"), "horn")
    assert "There is nothing of it here to install" in _get(hub, "lee", "/modules/horn")
    shutil.rmtree(mods / "valve")
    code, _, _ = App(hub, dev=False).handle("GET", "/modules/valve", _at(hub, "lee"), b"")
    assert code == 404


def test_only_policy_owners_are_told_that_somebody_asked_to_remove_a_module_and_why(tmp_path, mods):
    _, hub = _organization(tmp_path, mods)
    page, tabs = f"/records/{PUMP}", (f"/records/{PUMP}", f"/records/{PUMP}?tab=history", f"/records/{MODULE_TYPE}", f"/records/{SETUP_REF}", "/modules")
    before = {path: _main(_get(hub, "wren", path)) for path in tabs}
    version = rec(hub)["meta"]
    hub.uninstall_module(M(hub, "lee"), "pump", "sold to a neighbour")
    for path in tabs:   # to the others the page is, word for word, what it was
        assert _main(_get(hub, "wren", path)) == before[path], path
    assert rec(hub)["meta"] == version
    assert "What it brings" in before[page] and "/modules/pump/" not in before[page] and "Remove" not in before[page]
    assert "Installed" in before[f"{page}?tab=history"]
    kai, lee = _main(_get(hub, "kai", page)), _main(_get(hub, "lee", page))
    assert "sold to a neighbour" in kai and "a second policy owner approves that" in kai and 'action="/modules/pump/approve-removal"' in kai
    assert "You asked to remove it" in lee and "&lt;span" not in kai
    assert "Asked to remove" in _get(hub, "kai", f"{page}?tab=history")
    code, _, _ = App(hub, dev=False).handle("GET", "/modules/pump", _at(hub, "wren"), b"")
    assert code == 403


def test_the_history_of_the_record_is_the_modules(tmp_path, mods, made):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    _add(hub, made("2"))
    _put_in(hub, "pump")
    _add(hub, made("3"))
    hub.drop_module_package(M(hub, "kai"), "pump")
    told = {who: [(r["change"], r["after"]) for r in hub.history_rows(M(hub, who), PUMP) if r["kind"] in ("move", "signature")]
            for who in ("lee", "wren")}
    assert told["lee"] == [("Reviewed", "version 1"), ("Installed", "version 1"), ("Added as a file", "version 2"), ("Reviewed", "version 2"), ("Upgraded", "version 2"),
                           ("Added as a file", "version 3"), ("Dropped", "version 3")]
    assert told["wren"] == [("Installed", "version 1"), ("Upgraded", "version 2")]


def test_setup_lists_the_modules_and_the_list_is_theirs(tmp_path, mods):
    _, hub = _organization(tmp_path, mods)
    page = _main(_get(hub, "wren", f"/records/{SETUP_REF}"))
    part = re.search(r'<section[^>]* id="installed".*?</section>', page, re.S)[0]
    assert f'href="/records/{PUMP}">Pump</a>' in part and "1 record type, 1 action" in part and "Installed" in part
    listed = _get(hub, "wren", f"/records/{MODULE_TYPE}")
    assert "Pump" in listed and "Create</a>" not in _main(listed)
    path = re.search(r'<nav[^>]*class="[^"]*crumbs.*?</nav>', _get(hub, "wren", f"/records/{PUMP}"), re.S)[0]
    assert f'href="/records/{SETUP_REF}">Setup</a>' in path and f'href="/records/{MODULE_TYPE}">Modules</a>' in path


def test_a_module_that_something_builds_on_says_so_in_place_of_a_form_that_would_be_refused(tmp_path, mods):
    _, hub = _organization(tmp_path, mods)
    page = _main(_get(hub, "lee", f"/records/{MODULE_TYPE}/kit"))
    assert "builds on kit: it is not removed." in page and "/modules/kit/remove" not in page
    refused(lambda: hub.uninstall_module(M(hub, "lee"), "kit", "unused"), "builds on kit: it is not removed")


def test_what_finds_the_records_people_work_with_does_not_find_modules(tmp_path, mods):
    from nova import query
    _, hub = _organization(tmp_path, mods)
    wren = M(hub, "wren")
    assert not {r["resourceType"] for r in query.run(hub, wren, "updated >= 2020-01-01", limit=500).rows} & {MODULE_TYPE}
    assert "/records/NovaModule" not in _main(html.unescape(_get(hub, "wren", "/search?q=pumps")))
