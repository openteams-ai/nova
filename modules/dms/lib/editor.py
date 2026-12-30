"""The office editor, as this module gives it to Nova: the tables of ``nova/hooks.py`` that open, show, edit and save an office
file with Collabora (issue #30: this was the core's own until dms 91).

What does the work is beside this file: ``collabora.py`` (what is known of Collabora, blank files, a template's fields),
``wopi.py`` (Nova as the host Collabora reads from and saves to), ``office_pages.py`` (the buttons, the editor page and its
script), ``coolpass.py`` (Collabora under Nova's own address), ``doorkeeper.py`` (who
has to leave a document where it is not), ``coedit.py`` and ``coolws.py`` (an agent's edit in the open
document) and ``filecomments.py`` (the comments inside a file). ``pack.py`` puts the tables below in place.

**What edits here** is asked each time: ``hub.editor`` is what :func:`host` built when Nova started or this module was installed
or upgraded, None where Collabora is not set up. It keeps nothing of its own but Collabora's discovery: a file that is
open is a row of ``office_drafts``, so another one built in its place goes on with it.

**Addresses.** ``/wopi/`` (Collabora calls it: a token in the address, never a sign-in), ``/cool/`` (Collabora's own pages,
passed on), ``/records/<type>/<id>/office/...`` (the editor page), ``/dms/office.js`` (its script) and ``/dms/open`` (what the
page asks while it is open: may this person go on?)."""

# ruff: noqa: F821 - ``lib`` is this module's own code, put here when it is loaded
import ipaddress
import json
import urllib.parse
import urllib.request

from nova import selfcheck
from nova.hub import HubError

NAME = "dms.office"


# ---------------------------------------------------------------------------------------------- the addresses it answers
def _pages(app):
    return lib.office_pages.OfficePages(app)


def cool(handler):
    """Collabora's own addresses, passed on. A document somebody has open is theirs to see only as long as its record is
    (``Wopi.still_shown``): who has it is who is signed in to Nova on that connection, as on every page."""
    def watch(fid: str):
        app, wopi = handler.app, handler.app.hub.editor
        try:
            who = app.authenticate({k.lower(): v for k, v in handler.headers.items()}, {})
        except HubError:
            return None
        return wopi and wopi.still_shown(who["id"], fid)
    lib.coolpass.pass_through(handler, watch)


def page(app, method: str, raw_path: str, headers: dict, body: bytes):
    """What the editor page asks for: its script, and whether whoever has it open may go on (``Wopi.ask``: with the token of
    its editor and no sign-in, as they may be able to sign in no more). Nothing else is under ``/dms/``."""
    path, got = raw_path.partition("?")[0], None
    if (method, path) == ("GET", lib.office_pages.SCRIPT):
        return 200, {"Content-Type": "text/javascript; charset=utf-8"}, lib.office_pages.EDITOR_JS.encode()
    if (method, path) == ("POST", lib.office_pages.ASK) and app.hub.editor is not None:
        app.hub.editor.door.wake()   # (a page left open while Nova started again)
        got = app.hub.editor.ask(body[:8192].decode("ascii", "replace"))
    return (200 if got else 404), {"Content-Type": "application/json", "Cache-Control": "no-store"}, \
        json.dumps(got or {"error": "there is no such page"}).encode()


ROUTES = {
    "dms.wopi": {"kind": "own", "prefix": "/wopi/", "side": True,
                 "handle": lambda app, method, raw_path, headers, body: _pages(app).handle_wopi(method, raw_path, headers, body)},
    "dms.cool": {"kind": "pass", "prefix": "/cool/", "wants": lambda path: lib.coolpass.wants(path),
                 "handle": lambda handler: cool(handler)},
    "dms.script": {"kind": "own", "prefix": "/dms/", "handle": page},
    "dms.office": {"kind": "record", "segment": "office", "methods": ["GET", "POST"],
                   "handle": lambda app, req, rtype, rid, rest: _pages(app).office_record(req, rtype, rid, rest)},
}


# --------------------------------------------------------------------------------------------- a file on its record's page
def _revision(app, base: str, field: str, a: dict, version: int):
    ext, pages = lib.collabora.extension(str(a.get("name") or ""), str(a.get("contentType") or "")), _pages(app)
    if not (pages.office_ready() and pages.collabora.action(ext, "view")):
        return None
    link = f"{base}/office/{urllib.parse.quote(field)}/{a['blob']}?view=1&revision={version}"
    return link, link + "&embed=1"


def _commit(hub, member, ref) -> None:
    """Before a record moves, what an open editor has saved of its file is made a version of it."""
    if hub.editor is not None:
        hub.editor.commit_pending(member, ref)


VIEWERS = {NAME: {
    "extensions": sorted(lib.collabora.OFFICE_EXTENSIONS),
    "shown": ["docx", "xlsx", "pptx", "odt", "ods", "odp", "dotx", "xltx", "potx", "ott", "ots", "otp"],
    "extension": lib.collabora.extension,
    "embed": lambda app, rec, a: _pages(app).office_embed_src(rec, a),
    "ways": lambda app, rec, a: _pages(app).office_ways(rec, a),
    "buttons": lambda app, rec, a: _pages(app).office_note(rec, a),
    "refused": lambda app, rec, a: _pages(app).refused_save_html(rec, a),
    "without": "The live view of an office document comes with Collabora. Until it is set up, download the file to read it.",
    "revision": _revision,
    "commit": _commit,
    "edited_by": lambda: lib.wopi.EDITED_BY,
}}


# ------------------------------------------------------------------------------------------------- who edits office files
def host(hub):
    """This module's ``Wopi`` for ``hub``, or None: Collabora is not set up. Settings that cannot be right end a start in words."""
    collabora = lib.collabora.Collabora.from_env()
    return lib.wopi.Wopi(hub, collabora) if collabora else None


def edit(hub, mention_id: str, steps: list) -> dict:
    ce = lib.coedit
    try:
        got = ce.Coedit(hub.editor).edit(mention_id, {"steps": steps})
    except ce.EditRefused as exc:
        return {"refused": str(exc)}
    return {"saved": bool(got["saved"]), "applied": got["applied"], "report": ce.report_words(steps, got)}


def threads(data: bytes, name: str, content_type: str) -> list[dict]:
    fc, ext = lib.filecomments, lib.collabora.extension(name, content_type)
    return fc.threads(fc.comments_in(data, ext)) if fc.reads(ext) else []


EDITING = {NAME: {
    "host": host,
    "without": "documents are not edited here: Collabora is not set up",
    "events": {"coedit.step": "wrote in the document", "coedit.saved": "saved the document", "coedit.replied": "answered a comment",
               "coedit.stopped": "stopped writing in the document", "coedit.refused": "could not write in the document"},
    "refusal": lambda hub, mention_id: lib.coedit.Coedit(hub.editor).offer(mention_id),
    "check_plan": lambda args: lib.coedit.check_plan(args),
    "edit": edit,
    "file_of": lambda hub, mention, rec, rtype: lib.coedit.file_of(hub, mention, rec, rtype),
    "threads": threads,
    "reply": lambda hub, agent, mention, words: hub.editor.reply_in_file(agent, mention, words),
    "blanks": {k: (label, lib.collabora.blank_words(k)) for k, label in lib.collabora.BLANK_KINDS.items()},
    "offered": lambda app, f: _pages(app).blank_kinds_for(f),
    "make_blank": lambda app, member, rtype, kind, name: _pages(app).make_blank(member, rtype, kind, name),
    "page": lambda rtype, rid, field, blob: f"/records/{rtype}/{rid}/office/{field}/{blob}",
    "new_html": lambda app, rt, rec, files: _pages(app).office_new_html(rt, rec, files),
}}


# ------------------------------------------------------------------------------------------------------- settings and checks
ENV = {
    "NOVA_COLLABORA_URL": "office documents (Collabora): the address of the editor, with NOVA_WOPI_BASE and "
                          "NOVA_COLLABORA_DISCOVERY_URL",
    "NOVA_WOPI_BASE": "the address Collabora calls Nova back on",
    "NOVA_COLLABORA_DISCOVERY_URL": "Collabora's discovery, as Nova reaches it",
}


def collabora_answers(ctx):
    """When Collabora runs in the pod (``NOVA_COLLABORA_LOCAL``, set by the start script once coolwsd answered): it answers
    on this machine's loopback address, and its discovery offers to view .docx, .xlsx and .pptx. It only reads discovery (a public
    list of what it opens, which holds its public proof key) and prints none of it. Without Collabora in the pod there is
    nothing to check, unless the start script turned it off, which is said as a note."""
    local = str(ctx.env.get("NOVA_COLLABORA_LOCAL", "")).strip()
    if not local:
        off = str(ctx.env.get("NOVA_COLLABORA_OFF", "")).strip()
        return f"Collabora is off in this pod: {off}" if off else None
    at, _, port = local.rpartition(":")
    try:
        loopback = ipaddress.ip_address(at).is_loopback
    except ValueError:
        loopback = False
    if not loopback or not port.isdigit():
        raise selfcheck.CheckFailed(f"NOVA_COLLABORA_LOCAL ({local}) is not a loopback address and a port")
    base = str(ctx.env.get("NOVA_COLLABORA_DISCOVERY_URL", "")).strip().rstrip("/")
    if not base.startswith(f"http://{local}"):
        raise selfcheck.CheckFailed(f"NOVA_COLLABORA_DISCOVERY_URL does not point at {local}")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(base + "/hosting/discovery", timeout=selfcheck.TIMEOUT) as r:
            body = r.read(4_000_000)
    except (OSError, ValueError) as exc:
        raise selfcheck.CheckFailed(f"coolwsd does not answer on {local} ({type(exc).__name__})") from None
    try:
        found = lib.collabora.parse_discovery(body, str(ctx.env.get("NOVA_COLLABORA_URL", "")).strip() or base)
    except Exception:  # noqa: BLE001 - not XML, or not discovery
        raise selfcheck.CheckFailed(f"coolwsd's discovery on {local} is not readable") from None
    lacking = [e for e in ("docx", "xlsx", "pptx") if not found.action(e, "view")]
    if lacking:
        raise selfcheck.CheckFailed("coolwsd's discovery does not offer to view " + " and ".join("." + e for e in lacking))
    return f"coolwsd answers on {local}, and its discovery offers to view .docx, .xlsx and .pptx"


SELFCHECKS = {"collabora": collabora_answers}
