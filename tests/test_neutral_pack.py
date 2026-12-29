"""An organization that is none of the shipped ones (tests/packs/neutral, a boatyard) runs on the core as it stands: what
the core used to take from the workshop (a group, a scheme, a word) it now takes from the organization."""

import pytest

from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)


def _app(hub):
    from nova.web.server import App
    return App(hub, dev=True)


def test_a_new_workflow_starts_in_the_organization_s_own_words(hub, yard):  # noqa: F811
    """The workflow a new one starts from names this organization's subject and the subject's scheme, says nothing about
    who starts it or who takes its ways out (those are lists of groups on its Access tab), and it is a workflow the hub
    accepts as written."""
    boatyard, _ = yard
    source = _app(boatyard)._new_workflow(boatyard.member("mel"))
    for said in ('"record": "Holder"', '"record:berths"'):
        assert said in source, said
    for unsaid in ('"starters"', '"role"', "dock-office", "yard-lead"):   # no group: the lists of groups are the organization's
        assert unsaid not in source, unsaid
    wf = boatyard.check_workflow(source)
    assert wf.record == "Holder"
    workshop = _app(hub)._new_workflow(hub.member("jo"))
    assert '"record": "Customer"' in workshop and hub.check_workflow(workshop).record == "Customer"
    for other in ("workshop-front-desk", "workshop-manager", "workshop-demographics"):   # the workshop's words stay in the workshop
        assert other not in source


def test_the_outbox_is_read_under_the_organization_s_own_message_class(hub, yard):  # noqa: F811
    """Who reads the outbox is who may view the scheme the organization files messages under ([organization]
    message_class), whatever it is called: the core names no class of its own."""
    boatyard, _ = yard
    assert boatyard.message_class == "messages" and hub.message_class == "correspondence"
    app = _app(boatyard)
    assert app._may_open_outbox(boatyard.member("una")) and not app._may_open_outbox(boatyard.member("mel"))
    code, _, body = app.handle("GET", "/outbox", {"cookie": "nova_as=mel", "sec-fetch-site": "same-origin"}, b"")
    assert code == 403 and b"members who read messages" in body and b"correspondence" not in body
    assert _app(hub)._may_open_outbox(hub.member("jo"))   # the front desk reads the workshop's correspondence


def test_setting_up_an_organization_names_its_overlay():
    """``init`` has no overlay it assumes."""
    from nova import cli
    with pytest.raises(SystemExit) as stopped:
        cli.main(["init"])
    assert stopped.value.code == 2


# ------------------------------------------------------------------------------------------- several subjects
FORM = {"content-type": "application/x-www-form-urlencoded"}


def test_each_subject_has_its_own_pages_under_its_own_path(yard):  # noqa: F811
    """An organization says who and what its work is about ([[subjects]]): each has its list, its register form and its
    file's page under its own path, an entry in the sidebar with its own words, and the first is the one the top bar
    searches."""
    hub, ids = yard
    app = _app(hub)
    assert [sd["type"] for sd in app.subjects] == ["Holder", "Vessel"] and app.main["type"] == "Holder"
    mel = {"cookie": "nova_as=mel", "sec-fetch-site": "same-origin"}
    code, _, body = app.handle("GET", "/holders", mel, b"")
    page = body.decode()
    assert code == 200 and "Ida Rafuse" in page and "Register a berth holder" in page
    assert 'href="/holders"' in page and 'href="/vessels"' in page and ">Vessels<" in page   # both in the sidebar
    assert 'action="/search" method="get"' in page and 'placeholder="Search people, records and work"' in page
    assert "Search berth holders" not in page      # the top bar searches the first subject, in no pack's nouns
    assert "Start a new berth holder" in page                                                 # its intake box
    code, _, body = app.handle("GET", "/vessels", mel, b"")
    page = body.decode()
    assert code == 200 and "Marguerite" in page and "Register a vessel" in page
    assert f'href="/vessels/{ids["Vessel"]}"' in page and f'href="/holders/{ids["Holder"]}"' not in page
    assert 'name="intake"' not in page                                # this subject starts nothing when registered
    # registering under a subject's path makes one of that subject, and lands on its own page
    code, headers, _ = app.handle("POST", "/vessels", {**mel, **FORM}, b"name=Petrel&hull=NS+0912")
    assert code == 303 and headers["Location"].startswith("/vessels/")
    made = hub.records.read("Vessel", headers["Location"].rsplit("/", 1)[1])
    assert made["name"] == "Petrel" and len(hub.records.search("Holder")) == 1
    code, _, body = app.handle("GET", headers["Location"], mel, b"")
    assert code == 200 and b"Export this vessel" in body and b"Work about this vessel" not in body   # it has no work yet: no empty list


def test_a_part_lives_under_whichever_subject_owns_it(yard):  # noqa: F811
    """A part's address is under its owner's: a job under its berth holder, a survey under its vessel. Open work on
    a part goes to that page, whichever subject it is under."""
    hub, ids = yard
    app = _app(hub)
    survey, job = f"Survey/{ids['Survey']}", f"Job/{ids['Job']}"
    assert app.record_href(survey) == f"/vessels/{ids['Vessel']}/surveys/{ids['Survey']}"
    assert app.record_href(job) == f"/holders/{ids['Holder']}/yard-jobs/{ids['Job']}"
    assert app.flat_path(app.record_href(survey)) == f"/records/{survey}"
    wrong = f"/holders/{ids['Holder']}/surveys/{ids['Survey']}"       # a berth holder has no surveys: not found
    assert app.handle("GET", wrong, {"cookie": "nova_as=mel", "sec-fetch-site": "same-origin"}, b"")[0] == 404
    code, _, body = app.handle("GET", app.record_href(survey), {"cookie": "nova_as=mel", "sec-fetch-site": "same-origin"}, b"")
    page = body.decode()
    assert code == 200 and "Rudder bearing worn" in page and "Marguerite" in page       # under its vessel's banner
    code, headers, _ = app.handle("GET", f"/items/{ids['items'][0]}", {"cookie": "nova_as=bo"}, b"")
    run_item = hub.engine.run(hub.engine.item(ids["items"][0])["run_id"])["item"]
    assert code == 303 and headers["Location"] == app.record_href(job) + f"?tab=work#work-{run_item}"
    assert hub.subject_word(f"Vessel/{ids['Vessel']}") == "vessel"
    assert hub.subject_word() == "berth holder" and hub.subject_of(hub.records.read("Survey", ids["Survey"])) == \
        f"Vessel/{ids['Vessel']}"


def _pack_with(tmp_path, edit):
    """The neutral pack, copied, with its pack.json changed by ``edit(data)``."""
    import shutil
    import defs
    from test_core_is_neutral import NEUTRAL
    shutil.copytree(NEUTRAL, tmp_path / "pack")
    defs.edit(tmp_path / "pack" / "pack", edit)
    return str(tmp_path / "pack")


def _subject(**kw):
    """An edit of the neutral pack's second subject (the vessel)."""
    return lambda d: d["subjects"][1].update(**kw)


@pytest.mark.parametrize("edit, why", [
    (lambda d: d.update(subject=d["subjects"].pop(0)), r"\[subject\] is written \[\[subjects\]\]"),
    (_subject(path="holders"), "two subjects have the path 'holders'"),
    (_subject(path="records"), "/records is an address of the hub's own"),
    (_subject(path="pages"), "/pages is an address of the hub's own"),
    (_subject(path="Our Vessels"), "lower-case letters, digits and dashes"),
    (lambda d: d["subjects"][1].update(ikon=d["subjects"][1].pop("icon")), r"unknown key 'ikon' \(did you mean 'icon'\?\)"),
    (_subject(icon="anchor"), "icon is one of people"),
    (_subject(type="Holder"), "two subjects have the type 'Holder'"),
])
def test_a_pack_s_subjects_are_checked_when_it_is_read(tmp_path, edit, why):
    from nova import pack as packmod
    with pytest.raises(ValueError, match=why):
        packmod.load(_pack_with(tmp_path, edit), run_code=False)


def test_a_module_names_no_subject_of_its_own(tmp_path):
    """Who the work is about is the organization's to say: a module that declares a subject is refused."""
    import shutil
    from pathlib import Path
    from nova import pack as packmod
    shutil.copytree(Path(packmod.MODULES_DIR) / "dms", tmp_path / "dms")
    import defs
    defs.edit(tmp_path / "dms" / "module", lambda d: d.update(subjects=[{"type": "Page"}]))
    with pytest.raises(ValueError, match="the organization's \\[\\[subjects\\]\\] say who its work is about"):
        packmod.load_module(str(tmp_path / "dms"), run_code=False)


def test_no_subject_s_path_can_be_an_address_of_the_core(yard):  # noqa: F811
    """The first part of every address the core serves is reserved (pack.TOP_SEGMENTS): the list is the web app's
    routes, so a new page reserves its own address."""
    import re
    from nova import pack as packmod
    hub, _ = yard
    app = _app(hub)
    own = {sd["path"] for sd in app.subjects}
    firsts = set()
    for _method, rx, _fn, _auth in app.routes:
        pattern = rx.pattern.removesuffix("/?$")
        if pattern.startswith("/(?P<sp>"):
            continue
        firsts.add(re.match(r"/([A-Za-z0-9_.-]*)", pattern).group(1))
    assert firsts - own <= packmod.TOP_SEGMENTS, sorted(firsts - own - packmod.TOP_SEGMENTS)
    assert not own & packmod.TOP_SEGMENTS


# ------------------------------------------------------------------------------------------- the portal
def test_a_portal_asks_only_what_its_organization_says_to_sign_in(hub, yard):  # noqa: F811
    """What a person gives with their identifier is the organization's to say ([portal.identity] check). The boatyard
    asks nothing more than the berth and the code it sends; the workshop asks a date of birth, as a date of birth."""
    from nova.portal import Portal
    from test_core_is_neutral import portal_walk
    boatyard, ids = yard
    p = Portal(boatyard, dev=True)
    assert p.subject_type == "Holder" and p.checks() == [] and p.public()["identity"]["checks"] == []
    seen = dict((what, (status, page)) for what, status, page in portal_walk(boatyard))
    status, page = seen["GET /sign-in"]
    assert status == 200 and 'for="identifier">Berth' in page and "As on your mooring tag" in page
    assert "bday" not in page and "_day" not in page and "<fieldset" not in page    # one box: the berth
    assert seen["POST /sign-in"][0] == 303                                           # the berth alone starts a sign-in
    assert seen["POST /code"][0] == 303 and seen["GET /me"][0] == 200                # and the code finishes it
    made = [j for j in boatyard.records.search("Job") if j.get("asked_for") == "antifoul"]
    assert len(made) == 1 and made[0]["holder"]["reference"] == f"Holder/{ids['Holder']}"   # what they asked for
    workshop = Portal(hub, dev=True)
    assert [(c["name"], c["label"], c["autocomplete"]) for c in workshop.checks()] == \
        [("birthDate", "Date of birth", "bday")]


def test_a_person_is_found_by_everything_the_organization_asks(yard):  # noqa: F811
    """With no check the identifier finds the one active record that holds it, typed in any case; with a check,
    only the record that holds that too."""
    import dataclasses
    from nova.portal import Portal
    boatyard, ids = yard
    p = Portal(boatyard, dev=True)
    assert p._find("c 14") == f"Holder/{ids['Holder']}" and p._find("C15") is None and p._find("") is None
    asking = dataclasses.replace(boatyard.pack, portal={**boatyard.pack.portal, "identity": {
        **boatyard.pack.portal["identity"], "check": [{"field": "phone", "label": "Phone on file"}]}})
    boatyard.pack = asking
    p = Portal(boatyard, dev=True)
    assert [c["label"] for c in p.checks()] == ["Phone on file"]
    assert p._find("C14", {"phone": "902 555 0142"}) == f"Holder/{ids['Holder']}"
    assert p._find("C14", {"phone": "902 555 0000"}) is None and p._find("C14") is None


@pytest.mark.parametrize("edit, why", [
    (lambda d: d["portal"].pop("subject") and None, "which of the organization's subjects signs in here \\(Holder, Vessel\\)"),
    (lambda d: d["portal"].update(subject="Job"), "signs in here \\(Holder, Vessel\\), not 'Job'"),
    (lambda d: d["portal"]["identity"].update(check=[{"field": "asked"}]), "Holder has no field 'asked'"),
])
def test_a_portal_says_which_subject_signs_in_when_there_are_several(tmp_path, edit, why):
    from nova import pack as packmod
    with pytest.raises(ValueError, match=why):
        packmod.load(_pack_with(tmp_path, edit), run_code=False)
