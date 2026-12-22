"""A hub installed before an organization could name several subjects (``[[subjects]]``) pinned one: ``subject``. The files
on disk now say ``[[subjects]]``, which a policy owner reviews and another upgrades to like any change to the pack;
until then the hub keeps the subject it was put into force with, in the new form, and the web app shows it."""

import json
import re
import shutil
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import defs
from conftest import M, workshop_overlay
from nova import pack as packmod
from nova.hub import Hub
from oldhub import install_as_before
from nova.web.server import App, make_handler

# the test organization, the subject it names, and the path of its pages
PACKS = [("workshop", "Customer", "customers"), ("neutral", "Holder", "holders")]


def _as_installed_before(hub):
    """The pinned settings as a hub installed before ``[[subjects]]`` holds them: one ``subject``, no ``subjects``."""
    cfg = dict(hub.db.get_setting("pack_config"))
    main = {k: v for k, v in cfg.pop("subjects")[0].items() if k not in ("icon", "search_hint")}
    hub.db.set_setting("pack_config", {**cfg, "subject": main})
    return main


def _earlier(tmp_path, monkeypatch, name):
    """A hub installed from a copy of the pack, whose pinned settings are those of an earlier version, and whose
    files then changed on disk (the pack as shipped today: a later version, not yet reviewed). Its state, and
    the directory of its files."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    if name == "workshop":
        copy = Path(workshop_overlay(tmp_path / "overlays"))
    else:
        copy = tmp_path / "overlays" / name
        shutil.copytree(Path(__file__).parent / "packs" / name, copy, ignore=shutil.ignore_patterns("__pycache__"))
    state = tmp_path / "state"
    hub = Hub(state, pack=str(copy))
    install_as_before(hub, copy, monkeypatch)  # before subjects, so before Nova kept a copy of the files too
    old = _as_installed_before(hub)
    defs.edit(copy / "pack", lambda d: d["organization"].update(name=d["organization"]["name"] + " Ltd"))  # a later version, on disk
    return state, copy, old


def _web(hub):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(hub, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    owner = next(m for m in hub.members("person") if hub.is_policy_owner(m))
    token = hub.issue_token(owner, owner["id"], "test")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None

    def get(path):
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}",
                                     headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.build_opener(NoRedirect).open(req, timeout=60) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()
    return httpd, get


def _nav(page):
    """The words of the sidebar's links, and their addresses."""
    side = page.split('<nav', 1)[-1]
    return dict((href, re.sub(r"<[^>]+>|\s+", " ", words).strip())
                for href, words in re.findall(r'<a [^>]*href="(/[a-z-]+)"[^>]*>(.*?)</a>', side, flags=re.S))


@pytest.mark.parametrize("name, subject, path", PACKS)
def test_a_hub_installed_before_shows_its_real_subject_and_an_upgrade_pins_the_new_setting(tmp_path, monkeypatch,
                                                                                         name, subject, path):
    """Rule: a hub installed before ``[[subjects]]`` keeps its pinned subject (what its policy owners put into force)
    as ``subjects`` when the pack on disk has changed and not yet been upgraded to: the sidebar says its subject, its
    pages are at its path. It does not take the subject from the files on disk, and it does not wait to show one.
    After the review and upgrade, ``subjects`` is pinned from the reviewed files (their own words) and ``subject`` is
    gone."""
    state, copy, old = _earlier(tmp_path, monkeypatch, name)
    hub = Hub(state)
    assert hub.pack_problem and "another upgrades to it" in hub.pack_problem
    assert hub.pack.subject_type == subject and hub.pack.subject["path"] == path
    assert {k: hub.pack.subject[k] for k in old} == old  # its own words, as put into force
    cfg = hub.db.get_setting("pack_config")
    assert cfg["subjects"] == hub.pack.subjects and "subject" not in cfg
    httpd, get = _web(hub)
    try:
        code, page = get("/")
        assert code == 200 and _nav(page).get(f"/{path}") == old["plural"] and "/subjects" not in _nav(page)
        assert get(f"/{path}")[0] == 200
    finally:
        httpd.shutdown()
        httpd.server_close()
    assert Hub(state).pack.subjects == hub.pack.subjects  # the same on the next start

    # a policy owner reviews, another upgrades: the new setting is the reviewed files'
    owners = [m["id"] for m in hub.members("person") if hub.is_policy_owner(m)]
    hub.review_pack(M(hub, owners[0]))
    hub.upgrade_pack(M(hub, owners[1]))
    hub = Hub(state)
    assert hub.pack_problem is None
    on_disk = packmod.load(str(copy), run_code=False).subjects
    assert hub.pack.subjects == on_disk == hub.db.get_setting("pack_config")["subjects"]
    assert "subject" not in hub.db.get_setting("pack_config")
    assert hub.pack.subject_type == subject


@pytest.mark.parametrize("carry", [True, False], ids=["with the carry", "without it (what an old hub showed)"])
def test_without_carrying_the_pinned_subject_an_old_hub_shows_no_subject(tmp_path, monkeypatch, carry):
    """What an old hub shows when the pinned subject is not carried over: no subject (``hub.pack.subjects`` empty, which an
    organization may now have), no subject entry in the sidebar (it once showed a placeholder "Subjects" at ``/subjects``), and
    the address of its customers' pages, ``/customers``, not found."""
    if not carry:
        monkeypatch.setattr(Hub, "PACK_CONFIG_CARRIED", {})
    state, copy, old = _earlier(tmp_path, monkeypatch, "workshop")
    hub = Hub(state)
    httpd, get = _web(hub)
    try:
        nav = _nav(get("/")[1])
        if carry:
            assert nav.get("/customers") == "Customers" and "/subjects" not in nav and get("/customers")[0] == 200
        else:
            assert hub.pack.subjects == [] and "/subjects" not in nav and "/customers" not in nav
            assert get("/customers")[0] == 404 and get("/subjects")[0] == 404
    finally:
        httpd.shutdown()
        httpd.server_close()


def test_a_hub_that_ran_on_the_new_code_first_still_carries_its_subject(tmp_path, monkeypatch):
    """A hub opened by code that pinned ``subjects`` empty (it did not know ``subject``) is carried over too: the old
    ``subject`` is still there, and an empty ``subjects`` does not hide it."""
    state, copy, old = _earlier(tmp_path, monkeypatch, "workshop")
    hub = Hub(state)
    cfg = hub.db.get_setting("pack_config")
    hub.db.set_setting("pack_config", {**cfg, "subjects": [], "subject": old})
    hub = Hub(state)
    assert hub.pack.subject_type == "Customer" and "subject" not in hub.db.get_setting("pack_config")


def test_a_pinned_subject_is_read_as_a_subject_or_left_for_review():
    one = packmod.subjects_from_pinned({"type": "Customer", "label": "Customer", "plural": "Customers", "path": "customers",
                                        "registered_event": "customer.registered",
                                        "register_label": "Start new-customer intake"})
    assert one == [{"type": "Customer", "label": "Customer", "plural": "Customers", "path": "customers", "icon": "people",
                    "registered_event": "customer.registered", "register_label": "Start new-customer intake",
                    "search_hint": "name or number"}]
    with pytest.raises(ValueError):
        packmod.subjects_from_pinned({"type": "Record", "path": "records"})  # an address of the hub's own
    with pytest.raises(ValueError):
        packmod.subjects_from_pinned({})
