"""The test-only field station (``tests/packs/station``) with people in it: what the tests of core and of document control share
when they need a web agent that may only fetch, a step that drafts from the documents in force, private spaces,
groups for people or for agents alone, and an organization with no subject.

Priya keeps the briefings (HSE lead, a document author and controller), Ethan and Chloe are station members, Daniel is a station
manager and a director, Sophie is the managing director and the owner, Jacob holds nothing of the station's work. The scout is
the agent the overlay names. Every name and document is invented."""

from pathlib import Path

import pytest

from conftest import item_for, make_doc, private, snapshot_hub
from nova import web_access
from nova.hub import Invalid, member_ref

OVERLAY = Path(__file__).parent / "packs" / "station"
NAME = str(OVERLAY)
AGENT = "scout"
LEAD, MANAGER, MEMBER = "station-lead", "station-manager", "station-member"
COMPANY = "Company documents"   # an open space, with one ordinary document
SECRET = "Station records"      # the private space the station's groups and its agent reach
HANDBOOK = "Team handbook"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

PEOPLE = [
    {"id": "sophie", "name": "Sophie Tremblay", "title": "Managing director", "groups": ["director", MANAGER, "agent-sponsor"], "owner": True},
    {"id": "ethan", "name": "Ethan Bouchard", "title": "Senior engineer", "groups": [MEMBER, "document-author", "document-controller"]},
    {"id": "chloe", "name": "Chloe Campbell", "title": "Engineer", "groups": [MEMBER, "document-author"]},
    {"id": "daniel", "name": "Daniel MacDonald", "title": "Director of delivery", "groups": ["director", MANAGER]},
    {"id": "priya", "name": "Priya Singh", "title": "Engagement lead",
     "groups": [LEAD, "document-author", "document-controller", "agent-sponsor"]},
    # the agent the overlay names, made after the people, as the first owner's visit makes it
    {"id": AGENT, "kind": "agent", "name": "GIS scout agent", "title": "Drafts briefings and fills packs from the released documents",
     "sponsor": "sophie", "groups": [AGENT], "profile": {"model": "anthropic/claude-sonnet-5-5", "max_risk": "low",
                                                          "skills": ["station-brief", "station-fill"], "thinking": "high"}},
]


def add_people(hub, *, only=None):
    """Make the people (sophie, the owner, first) and then the agent she sponsors. ``only``: the ids to make."""
    installer = {"id": f"pack:{hub.pack.id}", "kind": "installer"}
    for m in sorted(PEOPLE, key=lambda m: m.get("kind", "person") != "person"):
        if only is not None and m["id"] not in only:
            continue
        hub._create_member(installer, {**m, "roles": list(m["groups"]), **{k: v for k, v in m.items() if k != "groups"}})
        if m.get("owner"):
            hub.authz.write([("organization:main", "owner", member_ref(m["id"]))])


def install_with_people(hub, name: str = NAME):
    """``hub.install`` of the overlay (or a copy of it), then its people."""
    try:
        hub.install(name)
    except Invalid as exc:
        raise AssertionError(f"{exc}: {exc.problems}") from None
    add_people(hub)


def spaces(h) -> str:
    """The private records space and the open one with one ordinary document in it: the open space's ref."""
    priya = h.member("priya")
    home = h.create_record(priya, "Space", {**h.space_defaults("Space"), "name": COMPANY})   # made first: a document with no place goes here
    private(h, h.create_record(priya, "Space", {**h.space_defaults("Space"), "name": SECRET}), [], [LEAD, MANAGER, MEMBER, AGENT])
    make_doc(h, priya, {"title": HANDBOOK, "words": "How the team works: weekly planning, review before release.",
                        "keeper": "priya", "owned_by": {"reference": f"Space/{home['id']}"}})
    return f"Space/{home['id']}"


def build(h):
    """The station as its tests find it: its people, Jacob (who holds nothing of it), the scout on the stand-in model and the
    two spaces."""
    install_with_people(h)
    h._create_member(h.member("priya"), {"id": "jacob", "kind": "person", "name": "Jacob Martin", "roles": []})
    h.db.members.set(AGENT, {"profile": {"model": "standin", "max_risk": "low", "skills": ["station-brief", "station-fill"]}})
    spaces(h)


def org(monkeypatch):
    """The station with its people and spaces, the scout on the model the overlay names and no internet switch in the
    environment (a test of the internet's two keys sets its own), under one snapshot key."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    web_access.forget_tools()

    def make(h):
        install_with_people(h)
        spaces(h)
    return snapshot_hub("station:org", NAME, make)


@pytest.fixture
def firm(monkeypatch):
    """The field station with its people (``build``), built once and copied per test; the scout is a web agent."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.setenv(web_access.ENV, "1")
    web_access.forget_tools()
    return snapshot_hub("station:firm", NAME, build)


@pytest.fixture
def web(firm):
    """The station's web app, served: its address."""
    import threading
    from http.server import ThreadingHTTPServer

    from nova.web.server import App, make_handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(firm)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


# ---------------------------------------------------------------------------------------------------------- what tests do there
def space(h, name: str = COMPANY) -> str:
    return next(f"Space/{s['id']}" for s in h.records.search("Space", limit=None) if s.get("name") == name)


def run_of(h, ref, workflow=None, *, status=None):
    """The newest run about ``ref`` (of ``workflow``, when named)."""
    rows = [r for r in h.engine.runs(record=ref, limit=50) if workflow in (None, r["workflow_id"]) and status in (None, r["status"])]
    assert rows, f"no run of {workflow} about {ref}"
    return rows[0]


def write_doc(h, by, title, body, number=None):
    """A controlled document written by ``by`` (a draft), as a person makes one."""
    from nova import office_write
    who = h.member(by)
    word = h.add_file(who, "Document", office_write.docx(title, [("p", para) for para in body.split("\n\n")]), f"{title}.docx", DOCX)
    d = make_doc(h, who, {"title": title, "words": body, "keeper": by, "file": word, **({"number": number} if number else {})})
    return f"Document/{d['id']}"


def release(h, ref, author="priya", controller="ethan", workflow="dms-document"):
    """The document (or template) sent for review by its author and approved (signed) by someone else: in force."""
    run = run_of(h, ref, workflow, status="running")
    h.update_record(h.member(author), ref, {"status": "review"})
    i = item_for(h, run, "approve")
    h.engine.claim(h.member(controller), i)
    h.engine.decide(h.member(controller), i, "approve")
    assert h.records.read(*ref.split("/", 1))["status"] == "released"


def briefing(h, who="priya", title="Harbour survey", space_name: str = SECRET) -> str:
    """A briefing kept by ``who`` in the private records space: its workflow opens the scout's draft of it."""
    b = h.create_record(h.member(who), "Briefing", {"title": title, "keeper": who, "owned_by": {"reference": space(h, space_name)}})
    return f"Briefing/{b['id']}"


def brief_item(h, step="review", ref: str | None = None):
    """``(run, item)``: the open work of ``step`` of a briefing (a new one unless ``ref`` names one)."""
    run = run_of(h, ref or briefing(h), "station-brief", status="running")
    return run, item_for(h, run, step)


def released_template(h, where: str = SECRET) -> str:
    """A released template "Site pack template" holding one Word volume with a field, in the space ``where``."""
    from dmstree import doc, ref, template
    from test_dms_templates import docx, para, sdt
    t = template(h, "priya", "Site pack template", space(h, where))
    release(h, ref(doc(h, "priya", "Technical volume", t, ("Technical volume.docx", docx(para("Objective: ", sdt(1, "objective", "Objective")))))))
    release(h, ref(t), "priya", "ethan", workflow="dms-template")
    return ref(t)


def pack(h, writer="ethan", title="North shore pack", briefing_ref: str | None = None, template_ref: str | None = None) -> str:
    """A GIS pack written by ``writer`` in the private records space, holding one Word document with a field to fill."""
    from dmstree import doc
    from test_dms_templates import docx, para, sdt
    data = {"title": title, "keeper": writer, "writer": writer, "lead": "priya", "owned_by": {"reference": space(h, SECRET)},
            **({"briefing": {"reference": briefing_ref}} if briefing_ref else {})}
    p = h.create_record(h.member("priya"), "SitePack", data)
    ref = f"SitePack/{p['id']}"
    doc(h, "priya", "Technical volume", ref, ("Technical volume.docx", docx(para("Objective: ", sdt(1, "objective", "Objective")))))
    return ref
