"""An organization doing SBIR work, for the tests of the sbir module: a test overlay on document control and the module
(``ORG``: tests/packs/dunmarrow, an invented instrument maker), installed on its own, then what the work starts from: the
SBIR groups given to the policy owners, the agencies, the two private SBIR spaces, and the invented monthly summary
Word template, released by two different people. It makes no batch: the lead starts the month's. The data is invented, made
for tests only; the SBIR stand-in (``tests/builders/sbir_standin.py``) is the topic feed the tests collect from, put in place of
SBIR.gov's website by ``use_standin``.

Call ``build`` through ``snapshot_hub`` (``sbir_org``). The tests of an overlay that requires the module build that overlay the
same way (``pack``)."""

import functools
import json
import re
from pathlib import Path

from nova import pack as packmod
from nova.hub import member_ref

from . import sbir_own, sbir_standin

# the invented organization the module's tests run on; with NOVA_SBIR_OWN, the same one without the module (builders/sbir_own.py)
ORG = sbir_own.overlay_dir() if sbir_own.ON else Path(__file__).resolve().parents[1] / "packs" / "dunmarrow"
lib = None  # the module's code in the hub being built (``build`` and ``use_standin`` set it)

# (tag, name Word shows, what to write in it, kind)
SUMMARY_FIELDS = (
    ("month", "Month", "The month, such as December 2026", "text"),
    ("topic_count", "New topics", "How many new topics there are", "text"),
    ("programs", "Programs", "The programs the topics belong to, such as SBIR and STTR", "text"),
    ("lead", "Lead", "Who leads this month's review", "text"),
    ("date", "Date", "Pick the date", "date"),
)
SUMMARY_PLACES = (
    ("topics", "Topics", "The month's topics as a table, with a drop-down to choose who each one goes to. Written when the lead keeps or drops the review."),
    ("summary", "Summary", "Two or three sentences about what people decided. Written when the batch closes."),
    ("review", "Review", "The analyst's review, once it is kept: its text, why each topic, and what it could not establish."),
)
SUMMARY_MARKDOWN = """# SBIR monthly summary

**Month:** ⟦month⟧

**New topics:** ⟦topic_count⟧

**Programs:** ⟦programs⟧

**Lead:** ⟦lead⟧

**Date:** ⟦date⟧

## Topics

⟦⟦topics⟧⟧

## Summary

⟦⟦summary⟧⟧

## Review

⟦⟦review⟧⟧
"""
KINDS = (
    ("summary", "summary_template", "SBIR monthly summary", SUMMARY_MARKDOWN, SUMMARY_FIELDS, SUMMARY_PLACES,
     "The month's summary of new SBIR topics: the month, how many topics there are, their programs, a table of the topics, what people decided and, once "
     "it is kept, the analyst's review. A batch's own Word file is made from the latest released revision of this template. "
     "The words are invented."),
)

PLACEHOLDER_STYLE = ('<w:style w:type="character" w:styleId="PlaceholderText"><w:name w:val="Placeholder Text"/>'
                     '<w:basedOn w:val="DefaultParagraphFont"/><w:uiPriority w:val="99"/><w:semiHidden/>'
                     '<w:rPr><w:color w:val="808080"/></w:rPr></w:style>')
_BLOCK = re.compile(r'<w:p>(<w:pPr>.*?</w:pPr>)?<w:r><w:t(?: xml:space="preserve")?>⟦⟦(\w+)⟧⟧</w:t></w:r></w:p>')
_RUN = re.compile(r'<w:r>(<w:rPr>(?:(?!</w:rPr>).)*</w:rPr>)?<w:t(?: xml:space="preserve")?>([^<]*?)⟦(\w+)⟧([^<]*)</w:t></w:r>')



def sbir_code(hub):
    """The sbir module's own code in ``hub``, each file by its name (``config``, ``collect``...)."""
    mine = next((m.module for m in hub.pack.modules if m.id == "sbir"), None)
    # an organization that made the work its own runs none of the module; the tests' own set-up still uses its code
    return (mine or _files_of_the_module()).lib


@functools.cache
def _files_of_the_module():
    return packmod.load_module(str(sbir_own.MODULE)).module


def _files_of_the_module_standins() -> dict:
    return dict(getattr(_files_of_the_module(), "STANDINS", {}))   # the copy a test patches, as ``sbir_code`` gives it


def _lib(hub):
    """The document control module's lib/ (Word writer, fields, office files)."""
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib


def candidates(hub, title: str) -> list[dict]:
    return lib.templates.candidates(hub, title)


# ---------------------------------------------------------------------------------------------------- the file
def _esc(text: str) -> str:
    from xml.sax.saxutils import escape
    return escape(text, {'"': "&quot;"})


def _placeholder(guidance: str) -> str:
    return f'<w:r><w:rPr><w:rStyle w:val="PlaceholderText"/></w:rPr><w:t>{_esc(guidance)}</w:t></w:r>'


def _field(n: int, tag: str, alias: str, guidance: str, kind: str) -> str:
    inner = ('<w:date><w:dateFormat w:val="yyyy-MM-dd"/><w:lid w:val="en-CA"/><w:storeMappedDataAs w:val="dateTime"/>'
             '<w:calendar w:val="gregorian"/></w:date>' if kind == "date" else "<w:text/>")
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{_esc(alias)}"/><w:tag w:val="{tag}"/><w:id w:val="{n}"/><w:showingPlcHdr/>{inner}'
            f'</w:sdtPr><w:sdtContent>{_placeholder(guidance)}</w:sdtContent></w:sdt>')


def _place(n: int, tag: str, alias: str, guidance: str, ppr: str) -> str:
    return (f'<w:sdt><w:sdtPr><w:alias w:val="{_esc(alias)}"/><w:tag w:val="{tag}"/><w:id w:val="{n}"/><w:showingPlcHdr/></w:sdtPr>'
            f'<w:sdtContent><w:p>{ppr}{_placeholder(guidance)}</w:p></w:sdtContent></w:sdt>')


def template_file(hub, title: str, markdown: str, fields, places) -> bytes:
    """A Word template from ``markdown`` in the house style, each ``⟦tag⟧`` made a fill-in field of the table ``fields`` and each
    ``⟦⟦tag⟧⟧`` on a line of its own a place of the table ``places``, showing its guidance."""
    dms = _lib(hub)
    flat = dms.office_flip
    base = dms.word_write.document(markdown, title=title)
    zf = flat.open_zip(base)
    xml = flat.xml_text(zf, "word/document.xml")
    styles = flat.xml_text(zf, "word/styles.xml")
    ids = iter(range(101, 400))
    by_field = {tag: (alias, guidance, kind) for tag, alias, guidance, kind in fields}
    by_place = {tag: (alias, guidance) for tag, alias, guidance in places}
    xml = _BLOCK.sub(lambda m: _place(next(ids), m.group(2), *by_place[m.group(2)], m.group(1) or ""), xml)

    def inline(m):
        before = f"<w:r>{m.group(1) or ''}<w:t xml:space=\"preserve\">{m.group(2)}</w:t></w:r>" if m.group(2) else ""
        after = f"<w:r><w:t xml:space=\"preserve\">{m.group(4)}</w:t></w:r>" if m.group(4) else ""
        return before + _field(next(ids), m.group(3), *by_field[m.group(3)]) + after
    xml = _RUN.sub(inline, xml)
    assert "⟦" not in xml, "a field of the template is not in its table"
    styles = styles.replace("</w:styles>", PLACEHOLDER_STYLE + "</w:styles>")
    return flat.rewrite(base, {"word/document.xml": xml.encode("utf-8"), "word/styles.xml": styles.encode("utf-8")})


def monthly_summary(hub) -> bytes:
    """The invented monthly summary template, as a Word file."""
    kind = KINDS[0]
    return template_file(hub, kind[2], kind[3], kind[4], kind[5])



# -------------------------------------------------------------------------------------------- making the template
def space_of(hub, cfg: dict) -> dict | None:
    """The space the SBIR templates are kept in (``templates_space``), or None when it is not there."""
    return lib.pages.templates_space_of(hub, cfg)


def make_drafts(hub, actor: dict, cfg: dict, keepers: dict | None = None) -> list[dict]:
    """The template made as a draft directly in the SBIR templates space (a private space like the SBIR work's, made when it is not
    there), for a person to send for review and release: each one only when no document marked as a template carries its title,
    wherever it is kept (found again, never made twice). ``keepers``: ``{"summary": member}``, who writes and
    keeps it; one not named is kept by the lead the settings name (when they are an active person) and written by ``actor``.
    Returns what was made, ``[{"kind", "ref", "title"}]``: [] when it is there already, or the space cannot be made."""
    if hub.record_type("Document") is None or hub.record_type("Space") is None:
        return []
    todo = [(kind, cfg[kind[1]]) for kind in KINDS if not candidates(hub, cfg[kind[1]])]
    if not todo:
        return []
    try:
        space = lib.pages.ensure_space(hub, actor, cfg, which="templates_space")
    except ValueError:
        return []
    lead = next((m for m in hub.members("person") if m["id"] == cfg.get("lead") and m.get("status") == "active"), None)
    where = {"reference": f"Space/{space['id']}"}   # directly in the space: owned by it, with no parent
    made = []
    for kind, title in todo:
        keeper = (keepers or {}).get(kind[0]) or lead
        by = (keepers or {}).get(kind[0]) or actor
        att = hub.add_file(by, "Document", template_file(hub, kind[2], kind[3], kind[4], kind[5]), f"{title}.docx", _lib(hub).word_write.DOCX)
        doc = hub.create_record(by, "Document", {"title": title, "owned_by": where, "template": True, "file": att,
                                                 **({"keeper": keeper["id"]} if keeper else {})})
        made.append({"kind": kind[0], "ref": f"Document/{doc['id']}", "title": title})
    return made


def _release(hub, ref: str, keeper: dict, releaser: dict) -> bool:
    """From a draft to released by document control's own path: sent for review by its keeper, approved and signed by the other
    person. Whether it is released."""
    rtype, rid = ref.split("/", 1)
    run = next((r for r in hub.db.runs.find({"workflow_id": "dms-document", "record": ref, "status": "running"})), None)
    hub.update_record(keeper, ref, {"status": "review"})
    item = run and hub.db.items.find_one({"run_id": run["id"], "step_id": "approve", "kind": {"$ne": "notice"},
                                          "status": {"$in": ["open", "claimed"]}}, sort="n")
    if item is None:
        return False
    hub.engine.claim(releaser, item["id"])
    hub.engine.decide(releaser, item["id"], "approve", "Released for the tests.")
    return hub.records.read(rtype, rid)["status"] == "released"


def make_released(hub, cfg: dict) -> list[dict]:
    """The template made and released by two different invented people who may do so (an author keeps it, a
    document controller who did not write it releases it), so a batch is made from it at once. The people are
    those of the organization who reach the SBIR space (hold an SBIR role) and hold ``document-author`` (to keep one) or
    ``document-controller`` (to release one), the lead first; each template has another keeper and another releaser when there
    are two to be had. A template made with nobody to release it is left a draft. Returns what was made, each with ``released``."""
    people = [m for m in hub.members("person") if m.get("status") == "active" and set(m.get("roles") or []) & set(lib.config.SBIR_ROLES)]
    order = lambda m: (m["id"] != cfg.get("lead"), "document-controller" not in (m.get("roles") or []), m["id"])   # noqa: E731
    authors = sorted((m for m in people if "document-author" in (m.get("roles") or [])), key=order)
    controllers = sorted((m for m in people if "document-controller" in (m.get("roles") or [])), key=order)
    if not authors:
        return []
    keepers, releasers = {}, {}
    for kind in KINDS:
        keeper = next((m for m in authors if m not in keepers.values()), authors[0])
        others = [m for m in controllers if m["id"] != keeper["id"]]
        keepers[kind[0]] = keeper
        releasers[kind[0]] = next((m for m in others if m not in releasers.values()), others[0] if others else None)
    made = make_drafts(hub, authors[0], cfg, keepers)
    for m in made:
        who = releasers[m["kind"]]
        m["released"] = bool(who) and _release(hub, m["ref"], keepers[m["kind"]], who)
    return made



# the agencies by their codes (the names the stand-in's solicitations give them); any other code is its own name
AGENCY_NAMES = {"DOE": "Department of Energy", "NSF": "National Science Foundation", "NASA": "National Aeronautics and Space Administration",
                "DOD": "Department of Defense", "HHS": "Department of Health and Human Services"}


def _agencies(hub, me: dict, cfg: dict, lead: dict) -> None:
    """One Agency record for each code ``organization.sbir.agencies`` lists, when the organization has none of that code yet."""
    if hub.record_type("Agency") is None:
        return
    have = {str(a.get("identifier") or "").upper() for a in hub.records.search("Agency", limit=None)}
    for code in cfg["agencies"]:
        if code.upper() not in have:
            hub.create_record(me, "Agency", {"name": AGENCY_NAMES.get(code.upper(), code), "identifier": code, "responsible": lead["id"]})


def _holders(hub, role: str) -> list[dict]:
    return [m for m in hub.members("person") if m.get("status") == "active" and role in (m.get("roles") or [])]


def _grant(hub, role: str, people: list[dict]) -> None:
    """The role to those who should hold it, when nobody does (an overlay that gave it to its people keeps its choice)."""
    if not _holders(hub, role):
        hub.authz.write([(f"role:{role}", "assignee", member_ref(m["id"])) for m in people])


def ensure_document_space(hub, maker: dict, which: str = "space") -> str:
    """One of the organization's SBIR spaces, found or made by ``maker`` (a document controller): ``"space"`` is the one its
    settings name for the work ("SBIR Documents" when they name none; each month's folders are made in it when the month's batch is
    opened, ``sbir_pages.month_folders``), ``"templates_space"`` the one the SBIR templates are kept in ("SBIR Templates"). Returns
    the space's ref. Both are limited to the SBIR groups."""
    cfg = lib.config.settings(hub)
    pages = lib.pages
    found = (pages.templates_space_of if which == "templates_space" else pages.space_of)(hub, cfg)
    if found is not None and not pages.limited(hub, found):   # SBIR work is private, whatever space it was kept in before
        hub.write_limit(maker, f"Space/{found['id']}", "see", [], pages.space_roles(which == "templates_space"))
    return f"Space/{pages.ensure_space(hub, maker, cfg, which=which)['id']}"


def build(hub, pack=ORG) -> None:
    """Install the organization (``pack``: an overlay that requires the module), then the invented SBIR set-up above, and put the test
    stand-in in place."""
    global lib
    from nova.hub import Invalid
    try:
        hub.install(str(pack))
    except Invalid as exc:
        raise AssertionError(f"{exc}: {exc.problems}") from None
    lib = sbir_code(hub)
    from sbir_people import add_people   # an overlay names no person: the tests' are invented there
    add_people(hub)
    make(hub)
    use_standin(hub)


class StandinSite:
    """SBIR.gov's website as the collector's outside client sees it, answering its Download button with this month's invented topics
    (in the API's shape, which the reader of the file takes as well). Nothing leaves the machine."""

    def __init__(self, hub):
        self.hub = hub

    def submit_form(self, page, *, fields=None, button=None, max_bytes=None):
        return 200, {}, json.dumps(lib.standin.solicitations(self.hub.engine.now().date())).encode()


def use_standin(hub) -> None:
    """Put the test SBIR feed (``lib.standin``, for a test to change) in the place of SBIR.gov's website, the first the collector asks."""
    global lib
    lib = sbir_code(hub)
    lib.standin = sbir_standin
    src = lib.source
    real = getattr(src.connect_site, "real", src.connect_site)
    src.connect_site = lambda hub, cfg, actor=None: StandinSite(hub)
    src.connect_site.real = real   # for a test of the module's own client
    if sbir_own.ON:
        _own_standins(hub)


def _as_the_module_shows(standin):
    """The module's stand-in, given what an organization's own submission workflow shows a step under the names the module's has."""
    def told(ctx):
        got = dict(ctx.get("context") or {})
        if "action:own.topic" in got:
            got["provider:sbir-topic"] = {"topic": "\n".join(str(x.get("text") or "") for x in got["action:own.topic"].get("sections") or [])}
        for ours, theirs in (("provider:dms-scoring", "provider:sbir-scoring-next"), ("provider:dms-changes", "provider:sbir-changes")):
            if ours in got:
                got[theirs] = got[ours]
        element = got.get("element")
        if isinstance(element, dict) and str(element.get("ref") or "").startswith("dossier: "):
            got["element"] = _element(element)
        return standin({**ctx, "context": got})
    return told


def _element(part: dict) -> dict:
    """A part of ``own.research-areas`` as the module's area is: its name, the questions and the topic's words."""
    text = str(part.get("text") or "")
    under = lambda head: text.split(head, 1)[1].split("\n\n", 1)[0] if head in text else ""  # noqa: E731
    name = next((x.removeprefix("Area: ") for x in text.splitlines() if x.startswith("Area: ")), part["ref"])
    return {**part, "area": name, "topic": text,
            "questions": [x.removeprefix("- ") for x in under("Questions to start from:\n").splitlines() if x.startswith("- ")]}


def _own_standins(hub) -> None:
    """On the organization without the module: the module's own answers for its skills (a model is the test's, not the organization's),
    the feed above for what ``own.collect`` fetches, and a tick of the clock where a test calls the module's collection."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo
    from urllib.parse import parse_qs, urlsplit

    from nova import asks, clock, internet, outside

    for name, fn in _files_of_the_module_standins().items():   # where a test looks for one to change it
        hub.pack.standins.setdefault(name, _as_the_module_shows(fn))
    hub.models._standins = hub.pack.standins

    def site(address, send, most):
        cfg = {"site": f"https://{urlsplit(address).netloc}"}
        try:
            status, _headers, raw = lib.source.connect_site(hub, cfg).submit_form(urlsplit(address).path, fields=send)
        except outside.RateLimited as exc:
            return {"status": 429, "content_type": "", "text": "", "truncated": False, "size": 0, "wait_until": clock.stamp(exc.until, ZoneInfo("UTC"))}
        except outside.Refused as exc:
            return {"status": exc.status, "content_type": "", "text": "", "truncated": False, "size": 0}
        return {"status": status, "content_type": "", "text": raw.decode("utf-8-sig"), "truncated": False, "size": len(raw)}

    real = getattr(internet.fetch, "real", internet.fetch)

    def fetch(url, cfg, **how):
        parts = urlsplit(url)
        if parts.hostname != "api.www.sbir.gov":
            return real(url, cfg, **how)
        params = {k: v[0] if k == "agency" else int(v[0]) for k, v in parse_qs(parts.query).items()}
        try:
            status, _headers, body = lib.source.connect(hub, {"api": f"https://{parts.netloc}/public/api"}).get("/solicitations", params)
        except outside.RateLimited as exc:
            return {"url": url, "status": 429, "content_type": "", "text": "", "truncated": False, "size": 0, "title": "",
                    "wait_until": clock.stamp(exc.until, ZoneInfo("UTC"))}
        except outside.Refused as exc:
            status, body = exc.status, None
        text = json.dumps(body)
        return {"url": url, "status": status, "content_type": "application/json", "text": text, "truncated": False, "size": len(text), "title": ""}
    fetch.real = real
    asks.Asks._submit, internet.fetch = staticmethod(site), fetch

    def collect(hub, now):
        hub.engine.tick(now + timedelta(minutes=1))
        return {}
    lib.collect.collect = collect


def make(hub) -> None:
    try:
        cfg = lib.config.settings(hub)
    except ValueError:
        return
    if not hub.record_type("Space"):
        return
    people = [m for m in hub.members("person") if m.get("status") == "active"]
    owners = [m for m in people if hub.is_policy_owner(m)] or people[:1]
    if not owners:
        return
    for role in ("sbir-lead", "sbir-manager", "sbir-sme", "document-controller"):
        _grant(hub, role, owners if role != "sbir-sme" else people)
    lead = next((m for m in _holders(hub, "sbir-lead") if m["id"] == cfg["lead"]), None) or _holders(hub, "sbir-lead")[0]
    me = {"id": "pack:sbir-tests", "kind": "automation", "name": "Test set-up", "status": "active"}
    _agencies(hub, me, cfg, lead)
    maker = next(iter(_holders(hub, "document-controller")), None)
    if maker is not None:   # the space each batch and its submissions are kept in (a document controller makes a space)
        ensure_document_space(hub, maker)
        ensure_document_space(hub, maker, "templates_space")   # the private space the SBIR templates are kept in
    lib.pages.ensure_space(hub, me, cfg, lead["id"])   # the organization's SBIR space, when it names another: each month's batch goes in it
    lib.pages.ensure_space(hub, me, cfg, lead["id"], "templates_space")   # likewise the templates' space
    make_released(hub, cfg)   # the Word template a batch's file is made from, released by two people


def sbir_org(monkeypatch, pack=ORG):
    """The test organization with its invented SBIR set-up (``build``: the agencies, the two SBIR spaces, the released summary
    template) and the test topic feed, under one snapshot key for each ``pack`` (``sbir:org``): every file that wants it calls
    this, so whichever runs first on a worker builds the same hub (no internet switch in the environment, no tool list kept
    from an earlier test)."""
    from conftest import snapshot_hub
    from nova import web_access
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    monkeypatch.delenv(web_access.ENV, raising=False)
    web_access.forget_tools()
    h = snapshot_hub("sbir:org" if pack == ORG else f"sbir:org:{Path(pack).name}", str(pack), lambda hub: build(hub, pack))
    use_standin(h)
    return h
