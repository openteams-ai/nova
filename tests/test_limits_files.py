"""A record with a limit on who sees it is not there in a file or an export either (#682): the walk of tests/test_limits_everywhere.py, gone
on with where it asks nothing. A file's address by its hash, through whatever record; every export in every format, opened up, with the
counts beside it; a document package one of whose documents is limited; the pages and automations of the modules. All invented."""
import io
import json
import re
import urllib.parse
import zipfile

import pytest

from conftest import M
from dmslib import collabora as cool, opened
from dmstree import in_force, link, ref, release_document, revise_document
from nova import export, hooks
from nova.hub import HubError
from nova.limits import SEE
from nova.web.server import App
from test_limits import AUTHORS, may_limit
from test_limits_everywhere import WORD, Yard, differs, limited, plain, tells, yard  # noqa: F401 - yard is a fixture
from test_office import _call, mock_cool  # noqa: F401 - mock_cool is a fixture
from test_record_page import _ellen
from test_sbir import firm  # noqa: F401 - a fixture

pytestmark = pytest.mark.usefixtures("at_a_page")

NO_FILE = "f" * 64   # a hash of nothing


# ------------------------------------------------------------------------------------------------ what is asked, and all of what comes back
def opened_up(body: bytes) -> str:
    """The words of an answer: of an office file, those of every part in it."""
    if body[:2] != b"PK":
        return body.decode("utf-8", "replace")
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        return "\n".join(f"{n}\n{z.read(n).decode('utf-8', 'replace')}" for n in sorted(z.namelist()))


def whole(app, who: str, url: str, method: str = "GET", body: bytes = b"") -> tuple[int, str]:
    """An answer with every header but the cookies, a count beside a file among them."""
    code, headers, got = app.handle(method, url, {"cookie": f"nova_as={who}"}, body)
    return code, "\n".join(f"{k}: {v}" for k, v in sorted(headers.items()) if k != "Set-Cookie") + "\n" + opened_up(got)


def patterns(app, *words: str) -> set[str]:
    """The GET routes whose address has one of ``words`` in it: the core's, and those a module answers under a record's address or of its own."""
    own = {rx.pattern.removesuffix("/?$").lstrip("^") for method, rx, _fn, _auth in app.routes if method == "GET"}
    return {p for p in own if any(w in p for w in words)}


# ------------------------------------------------------------------------------------------------ a file by its hash
RECORD, TYPE, BLOB = r"(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)", r"(?P<rtype>[A-Za-z][\w]*)", "(?P<blob>[0-9a-f]{64})"
FILES = {  # every GET route with a file's hash in it, as it is asked for a record
    f"/records/{RECORD}/files/{BLOB}": ["/records/{ref}/files/{blob}"],
    f"/api/records/{RECORD}/files/{BLOB}": ["/api/records/{ref}/files/{blob}"],
    rf"/outbox/(?P<oid>\d+)/files/{BLOB}": ["/outbox/1/files/{blob}"],
    rf"/api/outbox/(?P<oid>\d+)/files/{BLOB}": ["/api/outbox/1/files/{blob}"],
}
OFFICE = ["/records/{ref}/office/file/{blob}", "/records/{ref}/office/file/{blob}?view=1", "/records/{ref}/office/file/{blob}?embed=1",
          "/records/{ref}/office/file/{blob}?view=1&revision=1", "/records/{ref}/office/file/{blob}/saves"]
MODULES = {  # every address a module answers, and what stands for it here
    "dms.office": "OFFICE, below", "dms.script": "a script, the same for everybody", "dms.cool": "Collabora's own pages, passed on",
    "dms.wopi": "asked with a token that Nova gave (tests/test_limits_work.py)"}


def test_a_file_under_a_limit_is_a_hash_of_nothing_at_every_address(yard, mock_cool):  # noqa: F811
    limited(yard)
    hub, app = yard.hub, App(yard.hub, dev=True)
    opened(hub, cool.Collabora(mock_cool, "http://hub.test"))
    assert patterns(app, "blob") == set(FILES) and set(hooks.routes(hub.pack)) == set(MODULES), "a new address of a file: give it one here"
    urls, differ = [*(u for some in FILES.values() for u in some), *OFFICE], {}
    for r in [*yard.at.values(), yard.kept["draft"], yard.kept["doc 1"]]:
        for url in urls:
            got = [whole(app, "jo", url.format(ref=r, blob=blob)) for blob in (yard.blobs[1], NO_FILE)]
            got = [(code, plain(text.replace(yard.blobs[1], "FILE").replace(NO_FILE, "FILE"))) for code, text in got]
            if got[0] != got[1] or got[0][0] == 200:
                differ[url.format(ref=r, blob="FILE")] = got
    assert differ == {}, json.dumps(differ, indent=1)
    assert [whole(app, "sam", url.format(ref=yard.kept["draft"], blob=yard.blobs[1]))[0] for url in (*FILES[f"/records/{RECORD}/files/{BLOB}"], *OFFICE[:3])] == [200] * 4


def test_a_file_somebody_has_open_in_the_editor_is_none_from_the_limit_on(yard, mock_cool):  # noqa: F811
    """By the token the editor was given: the released file of a document being revised, and that of its version by its number."""
    hub, r = yard.hub, yard.at["doc"]
    w = opened(hub, cool.Collabora(mock_cool, "http://hub.test"))
    release_document(hub, r)
    was = hub.records.read(*r.split("/", 1))["file"]["blob"]
    number = hub.revisions(M(hub, "sam"), r)[0]["version"]
    revise_document(hub, r, change_summary="Again")
    given = []
    for past in (None, number):
        sess = w.open(M(hub, "jo"), r, "file", was, past=past)
        given.append((sess["_id"], w.issue(M(hub, "jo"), sess["_id"], write=False, origin="http://hub.test")[0]))
    ask = lambda: [_call(w, "GET", fid, token, contents=contents)[::2] for fid, token in given for contents in (False, True)]   # noqa: E731
    assert [code for code, _ in ask()] == [200] * 4
    yard.by("sam", "set_limit", yard.at["folder"], SEE, people=["sam", "rana"], why="Not for everybody")
    assert ask() == [(404, b'{"error": "no such file"}')] * 4


def test_a_file_under_a_limit_is_put_in_no_other_record(yard):
    """By its hash, as somebody would who has it from before: in a field of a record of their own, a new one, and a comment."""
    limited(yard)
    hub, slip = yard.hub, yard.at["doc"]

    def answer(blob: str) -> list:
        att, out = {"blob": blob, "name": "Mine.docx", "contentType": "text/plain", "size": 1}, []
        for what in (lambda me: hub.update_record(me, slip, {"file": att}),
                     lambda me: hub.create_record(me, "Document", {"title": "Mine", "owned_by": link(yard.at["folder"]), "file": att})):
            try:
                out.append(("done", what(M(hub, "jo"))["id"]))
            except HubError as exc:
                out.append((type(exc).__name__, str(exc).replace(blob[:12], "FILE"), str(getattr(exc, "problems", "")).replace(blob[:12], "FILE")))
        return out
    got = [answer(blob) for blob in (yard.blobs[1], NO_FILE)]
    assert got[0] == got[1] and "done" not in [x[0] for x in got[0]]


# ------------------------------------------------------------------------------------------------ exports
KIT = {"id": "Kit", "label": "Kit", "plural": "Kits", "key": "KIT", "scheme": "documents", "title": "{name}",
       "field": [{"name": "name", "required": True},
                 {"name": "bom", "type": "table", "label": "Made of", "column": [
                     {"name": "part", "type": "reference", "target": ["Kit"], "rel": "made-of", "required": True, "graph": {"down": "Has", "up": "In"}},
                     {"name": "said"}]}]}
EXPORTS = {  # every GET route that hands out a file made of records: what is asked of it for each record, type and word
    f"/records/{RECORD}/export": ["/records/{ref}/export", *(f"/records/{{ref}}/export?format={f}" for f in export.FORMATS)],
    f"/records/{TYPE}/export": ["/records/{type}/export", "/records/{type}/export?all=1", "/records/{type}/export?q={word}",
                                *(f"/records/{{type}}/export?format={f}{more}" for f in export.FORMATS for more in ("", "&all=1", "&q={word}"))],
    f"/records/{RECORD}/trace": [f"/records/{{ref}}/trace?graph=bom.*.part&way={way}" for way in ("down", "up")],
    rf"/records/{RECORD}/history\.csv": ["/records/{ref}/history.csv", "/records/{ref}/history.csv?order=oldest"],
    "/search/advanced/export": [f"/search/advanced/export?q={urllib.parse.quote(q)}&format={f}{cols}" for f in ("csv", "xlsx", "ods", "print", "")
                                for q in ("type = Document", "type = Slip", "text ~ overhaul") for cols in ("", "&columns=about,also,lines,file,owned_by")],
    r"/api/records/(?P<rtype>[A-Za-z]+)/(?:\$|%24)export": ["/api/records/{type}/$export", "/api/records/{type}/$export?all=1", "/api/records/{type}/$export?_text={word}"],
    r"/api/file/(?P<rtype>[A-Za-z]+)/(?P<rid>[\w.-]+)": ["/api/file/{ref}"],
    "/define/views/(?P<vid>[\\w-]+)/file": ["/define/views/{view}/file"],
    "/access": ["/access?subject={ref}&format=csv", "/access?subject={ref}"],
}


def numbered(got: str) -> str:
    """The report of who saw what without each event's place among all events, which goes up with whatever anybody does."""
    return re.sub(r",\d+(?=\r?$)", "", got, flags=re.M)


def exported(y: Yard, who: str) -> dict[str, tuple[int, str]]:
    """All there is to export, as ``who``, each file opened up."""
    app = App(y.hub, dev=True)
    known = set(EXPORTS) - {"/access"}
    assert patterns(app, "export", "csv", "/file", "trace") - set(FILES) - {f"/records/{RECORD}/files-stamp"} == known, "a new export: give it an address here"
    refs, types = list(y.at.values()), ("Document", "Slip", "DocumentFolder", "DocumentPackage", "Kit")
    out, views = {}, [v.id for v in y.hub.record_views(M(y.hub, who), "Document")] or ["all-documents"]
    for some in EXPORTS.values():
        for url in some:
            for one in ([url.replace("{ref}", r) for r in refs] if "{ref}" in url else [url.replace("{type}", t) for t in types] if "{type}" in url
                        else [url.replace("{view}", v) for v in views] if "{view}" in url else [url]):
                one = one.replace("{word}", "overhaul")
                out[one] = whole(app, who, one)
                if one.startswith("/access?") and "format=csv" in one:
                    out[one] = (out[one][0], numbered(out[one][1]))
    assert [f"{code} {what}" for what, (code, _) in out.items() if code >= 500] == []
    for fmt in ("ndjson", "csv") if y.hub.is_policy_owner(M(y.hub, who)) else ():
        files, _ = export.everything(y.hub, M(y.hub, who), fmt)
        out |= {f"everything {fmt} {name}": (200, body.decode()) for name, body in files.items()}
    return out


@pytest.mark.parametrize("who", ["jo", "a policy owner who is kept out"])
def test_no_export_says_what_is_under_a_limit_and_more_of_it_changes_none(yard, who):
    hub = yard.hub
    in_force(hub, KIT)
    if who != "jo":
        hub.authz.write([("organization:main", "policy_owner", "member:jo")])
        assert hub.is_policy_owner(M(hub, "jo"))
    who = "jo"
    may_limit(hub, "Kit", AUTHORS)
    part = lambda name, *of: ref(yard.by("sam", "create_record", "Kit", {"name": name, "bom": [{"part": link(r), "said": f"{name} has it"} for r in of]}))   # noqa: E731
    limited(yard)

    def kept(name: str, *of: str) -> str:
        yard.kept[name] = part(f"{WORD} {name}", *of)
        yard.by("sam", "set_limit", yard.kept[name], SEE, people=["sam", "rana"], why=f"The {WORD}")
        return yard.kept[name]
    plate = part("A plate")
    yard.at |= {"plate": plate, "kit": part("A bench", plate, kept("drawer", kept("lock")))}   # what they see is made of what they don't, and the other way round
    kept("chest", plate)
    hub.db.events.delete({"actor": "jo"})   # (what they asked is told to them)
    before = exported(yard, who)
    told = tells(yard, before)
    hub.db.events.delete({"actor": "jo"})
    yard.more(2)
    kept("cupboard", plate)
    differ = differs(before, exported(yard, who))
    assert (told, differ) == ({}, {}), json.dumps({"told": told, "differ": differ}, indent=1)


def test_what_a_record_is_made_of_is_told_to_be_more_only_by_what_no_limit_keeps(yard, monkeypatch):
    """Where the kind of a part is not somebody's to read, how many there are is said: not those a limit keeps from them."""
    hub = yard.hub
    in_force(hub, KIT)
    may_limit(hub, "Kit", AUTHORS)
    made = lambda name, *of: ref(yard.by("sam", "create_record", "Kit", {"name": name, "bom": [{"part": link(r), "said": name} for r in of]}))   # noqa: E731
    plate, drawer = made("A plate"), made("A drawer")
    bench = made("A bench", plate, drawer)
    may = hub.may_read
    monkeypatch.setattr(hub, "may_read", lambda member, rtype: rtype != "Kit" and may(member, rtype))
    told = lambda: hub.graph_reach(M(hub, "jo"), bench, "made-of")   # noqa: E731
    assert (told()["rows"], told()["hidden"]) == ([], 2)
    yard.by("sam", "set_limit", drawer, SEE, people=["sam", "rana"], why="Not for everybody")
    assert (told()["rows"], told()["hidden"]) == ([], 1)


def test_the_file_of_a_customer_leaves_out_a_limited_record_and_does_not_count_it(hub):
    """The file somebody is handed of a customer: the records it leaves out are counted, but for those a limit keeps from them."""
    ellen, jo = _ellen(hub), M(hub, "jo")
    recs, hidden = export.gather(hub, jo, ellen)
    whole_ = export.gather(hub, M(hub, "amara"), ellen)[0]
    left, seen = {ref(r) for r in whole_} - {ref(r) for r in recs}, [ref(r) for r in recs if ref(r) != ellen]
    assert hidden == len(left) > 0 and seen
    for n, r in enumerate([seen[0], sorted(left)[0]]):   # one they read, and one they were told of as a number
        hub.write_limit(hub.member("amara"), r, SEE, people=["amara", "rana"], groups=[], why="Not for everybody")
        recs, now = export.gather(hub, jo, ellen)
        assert (ref_in(r, recs), now) == (False, hidden - n), r
    made = export.subject_file(hub, jo, ellen, "odt")
    assert made.left_out == hidden - 1 and export.left_out_words(hidden - 1) in opened_up(made.body)
    assert len(export.gather(hub, M(hub, "amara"), ellen)[0]) == len(whole_)


def ref_in(r: str, recs: list[dict]) -> bool:
    return r in {ref(x) for x in recs}


def test_an_export_of_all_there_is_stays_whole_for_who_is_on_the_limits(yard):  # noqa: F811
    """A bulk export by a policy owner has every record they may open, the limited ones among them."""
    limited(yard)
    files, _ = export.everything(yard.hub, M(yard.hub, "rana"), "ndjson")
    text = b"\n".join(files.values()).decode()
    assert [k for k, r in yard.kept.items() if k != "gone 1" and r.partition("/")[2] not in text] == []


# ------------------------------------------------------------------------------------------------ what the modules show and give
ASKED = {  # every page, panel and provider of the modules, and the test that asks it as somebody a limit keeps out (or why none does)
    "test_limits_packages.py": {"dms.fields-to-fill", "dms.left-blank", "dms.left-blank-in-package", "dms.score", "dms.suggestions", "dms.open-changes", "dms-still-to-fill", "dms-package-left",
                                "dms-next-to-fill", "dms-left-to-fill", "dms-left-blank", "dms-figures-drawn", "dms-package-score", "dms-template-undefined"},
    "test_limits_sbir.py": {"sbir.month", "sbir.still-open", "sbir-asks", "sbir-scoring-documents", "sbir-kept-review", "sbir-before-approval", "sbir-facts"},
    "of the run's own record alone": {"dms.page-watch", "dms-document-fields", "sbir-batch", "sbir-topic", "sbir-research-topics", "sbir-research-areas", "sbir-dossier", "sbir-dossier-notes", "sbir-solicitation"},
    "of the assessment of the run's own record, which leaves limited documents out as it is written": {"sbir-changes", "sbir-scoring-next", "sbir-left-to-score", "sbir-left-to-check"},
}


def test_every_page_panel_and_provider_of_the_modules_is_asked_as_somebody_a_limit_keeps_out(firm):  # noqa: F811
    """A new one is asked in one of these tests, and named here."""
    pack = firm.pack
    there = {n for n in (*pack.pages, *pack.panels, *pack.providers) if n.startswith(("dms", "sbir"))}
    assert there == {n for some in ASKED.values() for n in some}
