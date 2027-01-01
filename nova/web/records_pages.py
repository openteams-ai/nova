"""Pages for any record of any type (a client, a controlled document, a job), and for modules.

Nothing here knows a type: the page is drawn from the record type (its fields, lifecycle and signatures), and every
read, write, move and signature goes through the hub, which checks it. The server adds no permissions.
"""

from __future__ import annotations

import html
import itertools
import json
import logging
import re
import urllib.parse

from .. import hooks, markup
from .. import pack as packmod
from .. import agent_reads, connectors, module_package
from ..module_records import CONNECTOR_TYPE
from .. import export as exportmod
from .. import defaults, drawings, keep, keylinks, limits, listing, permission_lines, pictures, places, schema, setup_flow, specifications, visibility
from .. import screens as screensmod
from .. import board_rest, screen_rows, screen_widgets, written_for
from .. import query as querymod, query_help
from ..setup_space import SETUP_REF, SETUP_TYPE, is_setup_type
from .. import space_starts
from .. import naming
from ..schema import a_an  # noqa: F401  (said here too: pages and web modules import it from this module)
from ..hub import Conflict, HubError, Denied, Invalid, LockOutNeeded, MoveAsks, NotFound
from .. import clock, decimals, state_keys, views_rows
from ..people import MEMBER_KINDS, is_member_type, kind_of_type, names_all
from ..link_sets import link_sets
from ..records import fold
from . import setup_flow_pages
from ..setup_flow import MODULES, another, second, strictest
from .access_pages import _many
from .draft_pages import Says
from .empty_tree import empty_tree
from . import import_table
from .record_head import unsaid
from .record_held import Held, to_add
from .under_pages import Beneath
from .sidebar_types import SidebarTypes
from .outline import CONTROLS, Tree, adder, counted, nodes_of_rows, outline_html
from .picker import Choice, mark, picker
from .view_live import cell

e = html.escape
log = logging.getLogger(__name__)
SIMPLE, NESTED, SCALAR = schema.FORM_SIMPLE, schema.FORM_NESTED, schema.SCALAR  # what a form can edit
# shown in the browser; anything else is downloaded. Every file is served sandboxed, with no scripts.
INLINE = {"application/pdf", "image/png", "image/jpeg", "image/gif", "image/webp", "text/plain"}


def _row_ref(w: dict, r: dict) -> str:
    """The record a widget's row is, by its own type: a list of a family holds kinds."""
    return f"{r.get('resourceType') or w['type']}/{r['id']}"


def lines_html(text: str) -> str:
    """Text as a reader reads it: in the page's own type, its line breaks kept (never a code box)."""
    return f'<div class="lines">{e(text)}</div>' if "\n" in text else e(text)


DATE_IN_TEXT = re.compile(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?")


def keep_dates(text: str) -> str:
    """A title as HTML whose dates are never broken across lines ("due 2026-" / "12-29"): each date it holds is
    kept whole, the rest wraps as words do."""
    return DATE_IN_TEXT.sub(lambda m: f'<span class="nobr">{m.group(0)}</span>', e(str(text)))


def ran_summary(ran: list[dict]) -> str:
    """What a move ran, in one line: "3 automations ran, 1 record started" (and what did not go through or waits)."""
    n = lambda k, one, many: f"{k} {one if k == 1 else many}"
    done = sum(1 for a in ran if a.get("state") == "done")
    failed = sum(1 for a in ran if a.get("state") == "failed")
    held = sum(1 for a in ran if a.get("state") == "held")
    going = sum(1 for a in ran if a.get("state") in ("queued", "running"))
    started = sum(len(a.get("started") or []) for a in ran if not a.get("hidden"))
    unsent = sum(1 for a in ran if a.get("message") in ("failed", "refused") and not a.get("hidden"))
    parts = ([n(done, "automation", "automations") + " ran"] if done else []) \
        + ([n(going, "automation", "automations") + " under way"] if going else []) \
        + ([n(failed, "automation", "automations") + " did not go through"] if failed else []) \
        + ([n(held, "automation", "automations") + " waiting"] if held else []) \
        + ([n(unsent, "message", "messages") + " not delivered"] if unsent else []) \
        + ([n(started, "record", "records") + " started"] if started else [])
    return ", ".join(parts) or "Nothing ran"


def side_by_side(tab: dict, items: list[tuple[str, str]]) -> str:
    """The fields of a screen's tab that says how they are laid out, on its 12 columns: ``items``, each a field's name and its
    html, in the tab's order, which is the order in the page. One with no html is not there. A narrow box is one column (CSS)."""
    at, widths = tab.get("at") or {}, tab.get("widths") or {}
    under = max((p["y"] + p["h"] for p in at.values()), default=0)
    out = []
    for name, html in items:
        if not html:
            continue
        if p := at.get(name):
            style = f"grid-column:{p['x'] + 1}/span {p['w']};grid-row:{p['y'] + 1}/span {p['h']}"
        elif at:   # added to a placed tab by somebody else: under what is placed
            under += 1
            style = f"grid-column:1/-1;grid-row:{under}"
        else:
            style = f"grid-column:span {widths.get(name, schema.SCREEN_COLUMNS)}"
        out.append(f'<div class="scr-cell" style="{style}">{html}</div>')
    return f'<div class="scr"><div class="scr-grid">{"".join(out)}</div></div>' if out else ""


KEPT_SAID = "Some records may not be shown."


def details_widget(widget: dict, cells: list[tuple[str, str, bool]]) -> str:
    """The Details widget (``schema.SCREEN_WIDGETS``): many fields in little room, ``cells`` each a label, its value's html and
    whether it is long (it takes the whole line). With none, nothing."""
    if not cells:
        return ""
    title = f'<h3 class="det-title">{e(widget["title"])}</h3>' if widget["title"] else ""
    items = "".join(f'<div{" class=det-wide" if long else ""}><dt>{e(label)}</dt><dd>{html}</dd></div>' for label, html, long in cells)
    return f'<div class="det">{title}<dl class="det-list">{items}</dl></div>'


def laid_rows(tab: dict, fields: list[dict], row, block=None) -> str:
    """A record page's rows for a tab of its view screen (``row``: one field's; ``block``: one widget's html, "" for none), in the
    screen's order; laid out as the tab says, when it does."""
    by = {f["name"]: f for f in fields}
    widgets = tab.get("widgets") or {}
    keys = [k for k in tab.get("order") or [f["name"] for f in fields] if k in widgets or k in by]
    if not (tab.get("widths") or tab.get("at") or any("at" in w or w.get("width", 12) < 12 for w in widgets.values())):
        return "".join(f"<tr class='kv-wide kv-laid'><td colspan=2>{html}</td></tr>" if k in widgets and (html := block(widgets[k]))
                       else "" if k in widgets else row(by[k]) for k in keys)
    cells = [(k, block(widgets[k]) if k in widgets else f'<table class="kv rec-cell">{html}</table>' if (html := row(by[k])) else "")
             for k in keys]
    said = {key: {**(tab.get(key) or {}), **{k: w[one] for k, w in widgets.items() if one in w}}
            for key, one in (("widths", "width"), ("at", "at"))}
    out = side_by_side(said, cells)
    return f"<tr class='kv-wide kv-laid'><td colspan=2>{out}</td></tr>" if out else ""


class Download(tuple):
    """(headers, body): bytes a route returns as they are, on a page or on the API."""


def file_response(data: bytes, meta: dict) -> Download:
    ctype = meta["contentType"]
    name = meta["name"]
    ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", name)[:100] or "file"
    how = "inline" if ctype in INLINE else "attachment"
    csp = "default-src 'none'" + ("" if ctype == "application/pdf" else "; sandbox")  # a PDF viewer needs no sandbox
    return Download(({"Content-Type": ctype + ("; charset=utf-8" if ctype == "text/plain" else ""),
                      "Content-Disposition": f'{how}; filename="{ascii_name}"; '
                                             f"filename*=UTF-8''{urllib.parse.quote(name)}",
                      "Content-Security-Policy": csp}, data))


def multipart(req) -> dict:
    """A multipart/form-data body: {name: str} for fields, {name: (filename, content_type, bytes)} for files; a
    repeated field becomes a list, as in a plain form, and so do the files of one input that takes several."""
    import email.parser
    import email.policy
    ctype = (req.get("headers") or {}).get("content-type", "")
    if not ctype.lower().startswith("multipart/form-data"):
        raise Invalid("send the file as multipart/form-data")
    msg = email.parser.BytesParser(policy=email.policy.HTTP).parsebytes(
        b"Content-Type: " + ctype.encode("latin-1") + b"\r\n\r\n" + (req["body"] or b""))
    out: dict = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        v = (part.get_filename(), part.get_content_type(), data) if part.get_filename() is not None else \
            data.decode("utf-8", "replace")
        out[name] = v if name not in out else (out[name] if isinstance(out[name], list) else [out[name]]) + [v]
    return out


CARRIED = 8 * 1024 * 1024  # a file read for the import's table goes along in the page up to this size; past it, chosen again
PICK = 300  # options a picker lists; past this it is a search box
REQ = '<span class="req" aria-hidden="true"> *</span>'  # a required field's marker (the control says required)
REQ_NOTE = f'<p class="muted req-note">{REQ.replace(" *", "*")} required</p>'
_IDS = itertools.count(1)  # control ids: unique on a page, and against a page a dialog opens over


class _Without:
    """A record type seen without some of its fields (those a form does not offer)."""

    def __init__(self, rt, skip):
        self._rt, self.fields = rt, [f for f in rt.fields if f["name"] not in skip]

    def __getattr__(self, k):
        return getattr(self._rt, k)


ATTACH = "attach"   # the create form's choice to attach a completed file instead of starting from a blank


class RecordPages:
    @staticmethod
    def refusal_html(error, lead: str = "", doing: str = "") -> str:
        """A refusal in words, as every page that was refused shows it: its message (after ``lead``), then each of
        the reasons it carries (``HubError.problems``) that is not the message itself, as a list: what was wrong, not
        only that something was. ``error``: the refusal, or its words. ``doing``: for a record's form ("save",
        "create"), the refusal that only says "the bug has problems" reads "Can't save this bug" instead."""
        msg = str(error)
        probs_of = getattr(error, "problems", None)
        if doing and probs_of and (m := re.fullmatch(r"the (.+) has problems", msg)):
            msg = f"Can't {doing} this {m.group(1)}"
        probs = list(dict.fromkeys(str(p) for p in (probs_of or []) if str(p) not in ("", msg)))
        return (f"<p>{e(schema.sentence(lead + msg))}</p>"
                + (f'<ul class="problems">{"".join(f"<li>{e(schema.sentence(p))}</li>" for p in probs)}</ul>' if probs else ""))

    def member_choices(self, f: dict, current=None) -> list[dict]:
        """Whom a member field, or a table's member column, offers (``naming.people_offered``, which a chat's plain names are read
        among too)."""
        return naming.people_offered(self.hub, f, current)

    def record_routes(self, R):
        R("GET", r"/records", self.page_record_types)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)", self.page_records)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)", self.post_record_create)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/new", self.page_record_new)
        R("GET", r"/create", self.page_create)
        R("GET", r"/me/filters", self.page_saved_filters)
        R("POST", r"/me/filters", self.post_filter_save)
        R("POST", r"/me/filters/(?P<fid>[\w-]+)/(?P<verb>rename|delete)", self.post_filter_change)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/export", self.page_export_list)  # before a record's own page
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/import", self.page_import)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/import", self.post_import)
        R("POST", r"/api/records/(?P<rtype>[A-Za-z][\w]*)/(?:\$|%24)import", self.api_import)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/export", self.page_export_record)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/trace", self.get_trace)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/history\.csv", self.get_history_csv)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)", self.page_record)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/revisions/(?P<version>\d{1,9})", self.page_revision)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/activity", self.page_record_activity)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/files-stamp", self.page_record_files_stamp)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/journey", self.page_record_journey)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/changes", self.page_record_changes)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/(?P<verb>edit|move|sign)", self.post_record)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/move", self.page_move)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/place", self.post_place)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/attach", self.post_attach)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/draw", self.page_draw)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/draw", self.post_draw)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/tab", self.page_picture_tab)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/tab", self.post_picture_tab)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/link", self.page_link)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/(?P<verb>link|unlink)", self.post_link)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/(?P<verb>follow|unfollow)", self.post_follow)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/override", self.post_override)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/kind", self.page_kind)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/kind", self.post_kind)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/repin", self.post_repin)
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/files/(?P<blob>[0-9a-f]{64})", self.get_file)
        R("GET", r"/api/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/files/(?P<blob>[0-9a-f]{64})", self.get_file)
        R("POST", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/files/(?P<blob>[0-9a-f]{64})/read", self.post_read_file)
        R("POST", r"/api/files/(?P<rtype>[A-Za-z][\w]*)", self.api_add_file)
        R("GET", r"/api/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/signatures", self.api_signatures)
        R("POST", r"/api/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/signatures", self.api_sign)
        R("GET", r"/api/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/history", self.api_history)
        R("GET", r"/views/(?P<vid>[a-z][a-z0-9-]*)", self.page_view)
        R("POST", r"/modules", self.post_module)
        R("POST", r"/modules/add", self.post_module_package)
        R("POST", r"/modules/upgrade", self.post_upgrade_waiting)
        R("GET", r"/modules/(?P<mid>[a-z][a-z0-9-]*)", self.page_module)
        R("POST", r"/modules/(?P<mid>[a-z][a-z0-9-]*)/(?P<verb>upgrade|remove|review-code|approve-removal|withdraw-removal|give-role|drop|settings|approve-settings|withdraw-settings)", self.post_module_verb)

    # ------------------------------------------------------------------------------------------ export
    # Each is a small dialog (``data-modal``) listing the formats in plain words; choosing one downloads the file
    # (``?format=``). What goes out is a read on the track, as opening it is (nova/export.py).
    def _export_pick(self, items: list[tuple[str, str, str]]) -> str:
        """``items``: (href, format, hint). The print view opens in a tab of its own, the rest download."""
        out = []
        for href, fmt, hint in items:
            label, _, ext, what = exportmod.FORMATS[fmt]
            how = ' target="_blank" rel="noopener"' if fmt == "print" else " download"
            out.append(f'<li><a href="{e(href)}"{how} data-export="{e(fmt)}"><b>{e(label)}</b>'
                       f'<span class="muted">{e(hint or what)}</span></a></li>')
        return f'<ul class="pick">{"".join(out)}</ul>'

    def _export_page(self, req, title: str, intro: str, picks: str, crumbs, note: str = "") -> str:
        body = (f'<div data-modal-body><p>{intro}</p>{picks}'
                + (f'<p class="muted" role="note">{e(note)}</p>' if note else "")
                + '<p class="muted">Each record in the file is recorded as read by you, as opening it is. Keep the '
                  'file as safely as the record itself.</p></div>')
        return self.layout(req, title, body, crumbs=crumbs)

    @staticmethod
    def _download(x) -> Download:
        return Download((x.headers(), x.body))

    def _format(self, req) -> str | None:
        return (req["query"].get("format") or "").strip().lower() or None

    def page_export_record(self, req, rtype, rid):
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        fmt = self._format(req)
        if fmt:
            return self._download(exportmod.record(hub, me, ref, fmt))
        rt = hub.record_type(rtype)
        if not rt or hub.accounts_only(rtype):
            raise NotFound(f"there is no {ref}")
        hub.require_listed(me, "view", ref, f"read {hub.records_words(rtype)}")
        rec = hub.read_record(me, ref)  # refused when out of their reach, as opening it is
        base = f"/records/{rtype}/{urllib.parse.quote(rid)}/export?format="
        hints = {"json": "Its fields as JSON, for another system",
                 "file": "The file it holds, as it is kept: Word, Excel, PowerPoint or a PDF, to open in its own program"}
        picks = self._export_pick([(base + f, f, hints.get(f, "")) for f in exportmod.offered(hub, rtype, "record", rec)])
        return self._export_page(req, "Export", f"Export <b>{e(hub.short_title(rec))}</b> ({e(self._lower(rt.label))}):",
                                 picks, [("/records", "Records"), (f"/records/{rtype}", rt.plural),
                                         (self.record_href(ref), hub.short_title(rec)), (None, "Export")])

    def get_trace(self, req, rtype, rid):
        """A graph's whole reach from a record, as CSV (``?graph=<field>&way=down|up``): every level, past the rows
        its page shows (export.trace)."""
        q = req["query"]
        return self._download(exportmod.trace(self.hub, req["me"], f"{rtype}/{rid}", q.get("graph") or "",
                                              q.get("way") or "down"))

    def get_history_csv(self, req, rtype, rid):
        """A record's History as CSV, with the filters and order of its tab in the address (export.history)."""
        return self._download(exportmod.history(self.hub, req["me"], f"{rtype}/{rid}", req["query"]))

    def page_export_list(self, req, rtype):
        me, hub, q = req["me"], self.hub, req["query"]
        from .server import SHOWN
        text = (q.get("q") or "").lower() or None
        every = q.get("all") in ("1", "true", "yes")
        fmt = self._format(req)
        if fmt:
            return self._download(exportmod.records_list(hub, me, rtype, fmt, text=text, limit=SHOWN, every=every))
        rt = hub.record_type(rtype)
        if not rt or rt.abstract and not names_all(rt) or hub.accounts_only(rtype):
            raise NotFound(f"there is no record type {rtype}")
        hub.require_allowed(me, "view", ("type", rt.id), f"read {hub.records_words(rtype)}")
        n = len(hub.search_records(me, rtype, limit=SHOWN, text=text))
        qs = f"q={urllib.parse.quote(text)}&" if text else ""
        fmts = exportmod.offered(hub, rtype, "list")
        hints: dict = {}
        what = (f'the {n} {e(self._lower(rt.plural if n != 1 else rt.label))} matching “{e(text)}”' if text
                else f'the {n} {e(self._lower(rt.plural if n != 1 else rt.label))} this list shows')
        picks = self._export_pick([(f"/records/{rtype}/export?{qs}format={f}", f, hints.get(f, "")) for f in fmts])
        if hub.is_policy_owner(me):  # a bulk export: every record of the type, for the privacy officer
            total = hub.count_records(me, [rtype])  # the same reach as the list
            picks += (f'<h2 class="pick-head">Every {e(self._lower(rt.label))} record ({total})</h2>'
                      f'<p class="muted">A bulk export, which a policy owner may make. It is recorded as one.</p>'
                      + self._export_pick([(f"/records/{rtype}/export?all=1&format={f}", f, hints.get(f, ""))
                                           for f in fmts if f != "print"]))
        return self._export_page(req, f"Export {self._lower(rt.plural)}", f"Export {what}, with the list's columns, "
                                 "id, status and dates:", picks,
                                 [("/records", "Records"), (f"/records/{rtype}", rt.plural), (None, "Export")],
                                 note=exportmod.limits_line(hub, me))

    # ------------------------------------------------------------------------------------------ import
    # Records from a file, as a mapping says (nova/importer.py): every row checked as a form's write is, and
    # nothing written if any row has a problem. A dry run first is the default.
    def may_import(self, me, rtype) -> bool:
        """Whether Import is offered: to whoever may make a record of the type or change one, as each row does the one or the other."""
        rt = self.hub.record_type(rtype)
        return bool(rt and not rt.abstract and me.get("kind") != "agent" and rtype not in self.hub.member_types()
                    and (self.hub.may_write(me, rtype) or self._may_create(me, rtype)))

    def _imports_into(self, me, rt, ref: str) -> bool:
        """Whether Import is offered into the place ``ref``, from the list of what is kept there: to whoever may make a record of the type
        there, where the place takes one."""
        rec = self.hub.records.read(*ref.split("/", 1))
        return bool(rec is not None and self._owned_in(rt, rec) and self.may_import(me, rt.id)
                    and self._may_create(me, rt.id, self._kept_in(rt, ref)) and not self.hub.places(me).problem(rt, ref))

    def _import_place(self, me, rt, at: str | None) -> str:
        """The place an import was opened for (``?in=<Type/id>``), by reference, or "". One the reader may not open is told as one that
        never was (``_listed_in``); one they may not import into is refused."""
        place, _ = self._listed_in(me, rt, at)
        if place is None:
            return ""
        ref = f"{place['resourceType']}/{place['id']}"
        if not self._imports_into(me, rt, ref):
            raise Denied(f"{me['name']} may not import {schema.mid_sentence(rt.plural)} into {self.hub.title(place)}")
        return ref

    def _import_page(self, req, rtype, *, mapping: str | None = None, dry: bool = True, flash: str = "",
                     code: int = 200, asks: dict | None = None, read: tuple | None = None, checked: tuple | None = None) -> str:
        """The import page: the file is chosen and read, then its columns are matched in a table (``import_table``). ``read``:
        ``(data, name, form)`` of a file that has been read; ``mapping``: the text, where the mapping was written as text. ``checked``: after
        a check that found nothing wrong, ``(how many records an import would write, the text it was checked with or None)``."""
        from .server import Rendered
        from .. import importer
        me, hub = req["me"], self.hub
        rt = hub.record_type(rtype)
        if not rt or rt.abstract or rtype in hub.member_types():
            raise NotFound(f"there is no record type {rtype} to import")
        if not self.may_import(me, rtype):
            raise Denied(f"{me['name']} may not import {schema.mid_sentence(rt.plural)}")
        into = self._import_place(me, rt, req["query"].get("in"))
        there = f"?in={urllib.parse.quote(into, safe='')}" if into else ""
        called = self.hub.title(hub.face_of(me, hub.resolve_record(into)[1])) if into else ""
        table, carried = "", False
        text = importer.template(rt, hub) if mapping is None else mapping
        if read is not None:
            data, name, form = read
            try:
                fmt, heads, rows = import_table.read(rt, data, name)
            except Invalid as exc:
                flash, code = f'<div class="flash error" role="alert"><p>{e(str(exc))}</p></div>', 422
            else:
                got = import_table.chosen(hub, me, rt, form, heads, rows, into=self._import_places(me, rt, into))
                table = (f'<p>{e(name)}: {e(schema.counted(len(rows), "row"))}. <a href="/records/{e(rtype)}/import{e(there)}">Choose '
                         f'another file</a></p>' + import_table.table(hub, me, rt, heads, rows, got))
                if mapping is None:
                    try:
                        text = import_table.as_text(import_table.mapping(rt, fmt, got))
                    except Invalid:
                        pass
                carried = len(data) <= CARRIED
                if carried:
                    table += import_table.carried(data, name)
        chooser = (f'<label>File<input type="file" name="file" required accept=".csv,.ndjson,.jsonl,.txt,text/csv" '
                   f'data-max-bytes="{self.hub.MAX_FILE}"></label>')
        check = (("" if checked else
                  f'<label class="check"><input type="checkbox" name="dry_run" value="1"{" checked" if dry else ""}> '
                  f'Check only: say what it would do, and write nothing</label>')
                 + (f'<label class="check"><input type="checkbox" name="agreed" value="{e(asks["confirm"])}"> Move '
                    f'{"it" if len(asks["asks"]) == 1 else "them"} as said above</label>' if asks else ""))
        written = (f'<details><summary>Edit as text</summary><label>Mapping <span class="muted">(which column fills which field, '
                   f'and how a row finds a {e(self._lower(rt.label))} already there)</span><textarea class="mono" name="mapping" '
                   f'rows="{min(18, text.count(chr(10)) + 2)}" spellcheck="false">{e(text)}</textarea></label>'
                   + (check if not table else "")
                   + '<button class="secondary" name="step" value="text" formnovalidate>Import with this text</button></details>')
        if checked:   # the file was checked: one button, which writes what was checked
            n, with_text = checked
            button = (f'<button class="primary" name="step" value="{"table" if with_text is None else "text"}">Import '
                      f'{e(schema.counted(n, "record"))}</button>' if n else "")
            if with_text is not None:   # (what was checked is the text, not the table: the same is sent again)
                table = import_table.carried(read[0], read[1]) if read and carried else ""
                table += f'<input type="hidden" name="mapping" value="{e(with_text)}">'
            main = (table + ("" if carried else chooser) + check +
                    f'<div class="filters">{button}<a class="btn secondary" href="/records/{e(rtype)}{e(there)}" data-modal-close>Cancel</a></div>')
        elif table:
            main = (table + ("" if carried else chooser) + check +
                    f'<div class="filters"><button class="primary" name="step" value="table">Import</button>'
                    f'<a class="btn secondary" href="/records/{e(rtype)}{e(there)}" data-modal-close>Cancel</a></div>' + written)
        else:
            main = (chooser +
                    f'<div class="filters"><button class="primary" name="step" value="read">Read the file</button>'
                    f'<a class="btn secondary" href="/records/{e(rtype)}{e(there)}" data-modal-close>Cancel</a></div>' + written)
        # where the rows go is said wherever no drop-down says it: before the file is read, and where a column of the file names the place
        where = f"<p>They are written into <b>{e(called)}</b>.</p>" if into and 'name="owner"' not in table else ""
        body = (f'<div data-modal-body>{flash}<form method="post" action="/records/{e(rtype)}/import{e(there)}" '
                f'enctype="multipart/form-data" class="card stack" id="import">'
                f'<p class="muted">Bring {e(self._lower(rt.plural))} in from a CSV file (or NDJSON, a JSON object a '
                f'line). Each row is checked as a form\'s change is; if any row has a problem, nothing is written and '
                f'each one is listed. A blank cell leaves its field as it is.</p>{where}{main}</form></div>')
        page = self.layout(req, f"Import {self._lower(rt.plural)}", body,
                           crumbs=self._import_crumbs(rt, into, called, "Import"))
        if code != 200:
            raise Rendered(code, page)
        return page

    def _import_crumbs(self, rt, into: str, called: str, last: str) -> list:
        if into:
            return [(self.record_href(into), called), (f"/records/{rt.id}?in={urllib.parse.quote(into, safe='')}", rt.plural), (None, last)]
        return [("/records", "Records"), (f"/records/{rt.id}", rt.plural), (None, last)]

    def _import_places(self, me, rt, into: str):
        """For an import opened from a place: it, and the places its drop-down offers, ``(ref, title)``: those they may import into."""
        if not into:
            return None
        _, places = import_table.owners(self.hub, me, rt)
        offered = [(r, t) for r, t in places if r != into and self._imports_into(me, rt, r)]
        return into, [(into, self.hub.title(self.hub.face_of(me, self.hub.resolve_record(into)[1]))), *offered]

    def page_import(self, req, rtype):
        return self._import_page(req, rtype)

    @staticmethod
    def _import_form(form: dict) -> tuple[str, bytes, str, bool]:
        """The mapping (a field, or a file), the data file, its name, and whether it is a dry run."""
        mapping = form.get("mapping")
        if isinstance(mapping, tuple):
            mapping = mapping[2].decode("utf-8", "replace")
        f = form.get("file")
        if not isinstance(f, tuple) or not f[2]:
            raise Invalid("choose the file to import")
        return str(mapping or ""), f[2], f[0] or "", str(form.get("dry_run") or "").lower() in ("1", "true", "on",
                                                                                              "yes")

    def post_import(self, req, rtype):
        """``step``: ``read`` shows the file's table, ``table`` imports as it says, ``text`` (or none) as the mapping written."""
        from .. import importer
        me, hub = req["me"], self.hub
        form = multipart(req)
        step = form.get("step")
        mapping = form.get("mapping") if step not in ("read", "table") and isinstance(form.get("mapping"), str) else None
        read, into, lands, with_text = None, "", None, None
        try:
            rt = hub.record_type(rtype)
            if rt and self.may_import(me, rtype):   # (else refused below, as the page is)
                into = self._import_place(me, rt, req["query"].get("in"))
            lands = into or None
            if step in (None, ""):
                mapping, data, name, dry = self._import_form(form)
            else:
                f = form.get("file")
                data, name = (f[2], f[0] or "") if isinstance(f, tuple) and f[2] else import_table.unpack(form)
                dry = str(form.get("dry_run") or "") == "1"
                if step != "text":
                    if not rt or not self.may_import(me, rtype):   # (refused as the page is, before the file is read)
                        return self._import_page(req, rtype)
                    read = (data, name, {} if step == "read" else form)
                if step == "read":
                    return self._import_page(req, rtype, read=read)
                if step == "table":
                    fmt, heads, rows = import_table.read(rt, data, name)
                    said_so = import_table.chosen(hub, me, rt, form, heads, rows, into=self._import_places(me, rt, into))
                    spec = import_table.mapping(rt, fmt, said_so)
                    if into and rt.owner["path"] not in spec["columns"]:
                        lands = said_so["owner"]   # (the place picked in the drop-down, which may be another than they came from)
                    mapping = import_table.as_text(spec)
            if step not in ("read", "table"):   # (the text is what is run: the next press sends it again, not the table)
                with_text = mapping
            got = importer.run(hub, me, import_table.kept_at(rt, mapping, into) if into else mapping, data, name=name, dry_run=dry,
                               of=rtype, agreed=str(form.get("agreed") or "") or None, into=lands)
        except Invalid as exc:
            said = [p for p in exc.problems or [] if p != str(exc)]
            flash = (f'<div class="flash error" role="alert"><p>{e(str(exc))}</p>'
                     + (f'<ul>{"".join(f"<li>{e(p)}</li>" for p in said)}</ul>' if said else "") + '</div>')
            return self._import_page(req, rtype, mapping=None if read else mapping, dry=True, flash=flash, code=422, read=read)
        rt = hub.record_type(rtype)
        counts = ", ".join(f"{len(got[k])} {k}" for k in ("created", "updated", "unchanged", "skipped") if got[k])
        there = f"?in={urllib.parse.quote(into, safe='')}" if into else ""
        rows = f"{got['rows']} row{'' if got['rows'] == 1 else 's'}"
        unread = f'<p>{e(got["note"])}</p>' if got["note"] else ""
        if got["problems"]:
            flash = (f'<div class="flash error" role="alert"><p>Nothing was imported: {len(got["problems"])} of '
                     f'{got["records"]} {e(self._lower(rt.plural if got["records"] != 1 else rt.label))} have a '
                     f'problem. Put them right in the file and try again.</p>{unread}<ul>'
                     + "".join(f"<li>{e(p)}</li>" for p in got["problems"]) + "</ul></div>")
            return self._import_page(req, rtype, mapping=None if read else mapping, dry=dry, flash=flash, code=422, read=read)
        written = len(got["created"]) + len(got["updated"])
        again = "" if read and len(read[0]) <= CARRIED else "choose the file again, "   # (else the page carries the file)
        if got["asks"] and not got["written"]:   # rows that move a record to another space: asked together, before anything is written
            flash = (f'<div class="flash warning" role="alert"><p>Nothing was written yet. The {rows} would give {e(counts)}, and '
                     f'{e(schema.counted(len(got["asks"]), "record"))} would move to another space:</p>'
                     + "".join(f'<h3>{e(a["rows"][:1].upper() + a["rows"][1:])}: {e(a["title"])}</h3><ul>{"".join(f"<li>{e(s)}</li>" for s in a["says"])}</ul>'
                               for a in got["asks"][:50]) + f'<p>To go on, {again}tick <b>Move {"it" if len(got["asks"]) == 1 else "them"} as said '
                                                            f'above</b> and press <b>Import {e(schema.counted(written, "record"))}</b>.</p></div>')
            return self._import_page(req, rtype, mapping=None if read else mapping, flash=flash, code=200 if dry else 409,
                                     asks=got, read=read, checked=(written, with_text))
        if got["dry_run"]:
            flash = (f'<div class="flash info" role="status"><p>Every row is in order: the {rows} would '
                     f'give {e(counts or "no change")}. Nothing was written{"" if written else ", and there is nothing to import"}.'
                     f'{" To import, choose the file again." if again and written else ""}</p>{unread}</div>')
            return self._import_page(req, rtype, mapping=None if read else mapping, flash=flash, read=read, checked=(written, with_text))
        def listed(k, words):
            refs = got[k]
            if not refs:
                return ""
            def title(r):
                return hub.short_title(hub.face_of(me, hub.records.read(*r.split("/", 1))) or {})
            items = "".join(f'<li><a href="{e(self.record_href(r))}">{e(title(r))}</a></li>' for r in refs[:50])
            more = f'<p class="muted">and {len(refs) - 50} more</p>' if len(refs) > 50 else ""
            return f"<h2>{e(words)} ({len(refs)})</h2><ul>{items}</ul>{more}"
        body = (f'<div class="flash info" role="status"><p>Import {got["import"]}: {rows} of '
                f'{e(got["file"]["name"])} gave {e(counts or "no change")}. The file is kept with the import.</p></div>'
                + listed("created", "Created") + listed("updated", "Changed")
                + f'<p><a class="btn secondary" href="/records/{e(rtype)}{e(there)}">Back to {e(self._lower(rt.plural))}</a> '
                  f'<a class="btn secondary" href="/records/{e(rtype)}/import{e(there)}">Import another file</a></p>')
        called = hub.title(hub.face_of(me, hub.resolve_record(into)[1])) if into else ""
        return self.layout(req, f"Imported {self._lower(rt.plural)}", body,
                           crumbs=self._import_crumbs(rt, into, called, "Imported"))

    def api_import(self, req, rtype):
        """Records from a file: multipart/form-data with ``mapping`` (TOML, a field or a file; its type is this one
        when it names none), ``file`` and ``dry_run`` (1: only check). What it did, or with any row's problem the
        same report as a 422, nothing written (``importer.run``). Rows that move a record to another space are asked first: a 409 with
        the questions (``asks``) and the mark to send back as ``agreed`` (``confirm``)."""
        from .server import Rendered, _json
        from .. import importer
        form = multipart(req)
        mapping, data, name, dry = self._import_form(form)
        got = importer.run(self.hub, req["me"], mapping, data, name=name, dry_run=dry, of=rtype, agreed=str(form.get("agreed") or "") or None)
        if got["problems"] or got["asks"] and not got["written"] and not dry:
            raise Rendered(422 if got["problems"] else 409, _json(got).decode(), headers={"Content-Type": "application/json"})
        return got

    def page_export_subject(self, req, sp, pid):
        """A subject's whole file: what a person may ask to be given, or what goes to whoever takes the file over."""
        me, hub = req["me"], self.hub
        sc = self._subject_at(sp)
        ref = self.subject_ref(pid, sp)
        st = ref.split("/", 1)[0]
        fmt = self._format(req)
        if fmt:
            return self._download(exportmod.subject_file(hub, me, ref, fmt))
        recs, hidden = exportmod.gather(hub, me, ref)
        word = sc["label"].lower()
        base = f"/{sc['path']}/{urllib.parse.quote(pid)}/export?format="
        hints = {"odt": "Every record's fields as a labelled table, to give to the person who asked",
                 "docx": "Every record's fields as a labelled table, to give to the person who asked",
                 "json": "The whole file as JSON, for another system"}
        picks = self._export_pick([(base + f, f, hints.get(f, "")) for f in exportmod.offered(hub, st, "file")])
        name = hub.title(recs[0])
        return self._export_page(req, f"Export this {word}'s file",
                                 f"The whole file of <b>{e(name)}</b>: {len(recs)} record{'s' if len(recs) != 1 else ''}"
                                 f" — the {e(word)}, what is part of the file and what links to it.", picks,
                                 [(f"/{sc['path']}", sc["plural"]),
                                  (f"/{sc['path']}/{pid}", name), (None, "Export")],
                                 note=f"{exportmod.left_out_words(hidden)} {exportmod.limits_line(hub, me)}".strip())

    # ------------------------------------------------------------------------------------------ helpers
    @staticmethod
    def _redirect(to: str):
        from .server import Redirect
        return Redirect(to)

    def is_subject_type(self, t: str) -> bool:
        """Whether records of ``t`` are one of the organization's subjects: a type it declares, or a type under it (an
        individual, where the subject type is Client)."""
        return bool(self.subject_cfg(t))

    def subject_ref(self, pid: str, sp: str) -> str:
        """A subject's ref from its id in the address (``/clients/7f3a``, ``sp`` the path ``clients``), as
        ``Type/id`` of its own type."""
        st = self._subject_at(sp)["type"]
        return self.hub.resolve_ref(f"{st}/{pid}") or f"{st}/{pid}"

    def record_href(self, ref: str) -> str:
        t, _, rid = ref.partition("/")
        if t in self.hub.member_kind_types().values():
            return f"/records/{urllib.parse.quote(ref)}"
        if t in self.hub.member_types():  # a member, by what the organization calls them or by the type of them all: asked which it is
            return self.member_href(rid)
        sc = self.subject_cfg(t)
        if sc:
            return f'/{sc["path"]}/{rid}'
        rt = self.hub.record_type(t)
        if rt and rt.part_of and rid != "new":  # a part lives under its owner: /clients/7f3a/line-items/b147
            owner = self.hub.owner_ref(ref)
            if owner and not (self.reader() and self._shut(owner)):   # (one they may not open is not named in an address either)
                return f"{self.record_href(owner)}/{rt.slug}/{rid}"
        return f"/records/{t}/{rid}"

    def path_now(self, path: str) -> str:
        """An address that says the id a record type had before it was renamed or handed over, as the one that says its id now: the page
        it opens, and what is done from there (a follow, a comment, an edit), go by the new name."""
        m = re.match(r"((?:/api)?/records/)([A-Za-z]\w*)(?=/|$)", path)
        if m is None:
            return path
        now, rid = self.hub.renamed_type(m.group(2)), path[m.end():].partition("/")[2].partition("/")[0]
        if rid and now in self.hub.split_types():   # its records are those of the types under it now
            now = (self.hub.resolve_ref(f"{now}/{urllib.parse.unquote(rid)}") or now).partition("/")[0]
        return f"{m.group(1)}{now}{path[m.end():]}"

    def flat_path(self, path: str) -> str:
        """A part's nested address (``/clients/7f3a/visits/91c2/notes/44de/edit``) as the one its pages are routed
        by (``/records/Composition/44de/edit``); any other path as it is. Each layer must be the part of the one above
        it: a part named under a record that does not own it is not found."""
        sp = "|".join(re.escape(sd["path"]) for sd in self.subjects)
        subject = rf"(?P<sp>{sp})/(?P<pid>[\w.-]+)|" if sp else ""  # none named: only a record's own address nests
        m = re.fullmatch(rf"/(?:{subject}records/(?P<t>[A-Za-z]\w*)/(?P<rid>[\w.-]+))"
                         rf"(?P<rest>(?:/[\w.-]+)*)/?", path)
        if not m or not m.group("rest"):
            return path
        cur = (self.subject_ref(m.group("pid"), m.group("sp")) if "pid" in m.re.groupindex and m.group("pid")
               else f'{m.group("t")}/{m.group("rid")}')
        segs, i = m.group("rest").split("/")[1:], 0
        while i + 1 < len(segs):
            rt = self.hub.part_slugs(cur.split("/", 1)[0]).get(segs[i])
            if not rt:
                break
            ref = f"{rt.id}/{segs[i + 1]}"
            if self.hub.owner_ref(ref) != cur:
                return "/not-found"
            cur, i = ref, i + 2
        if i == 0:
            return path
        return f"/records/{cur}" + "".join(f"/{x}" for x in segs[i:])

    def reader(self) -> dict | None:
        """Who this request is for: set per request, per thread."""
        local = getattr(self, "_local", None)
        return getattr(local, "me", None) if local is not None else None

    def _shut(self, ref: str) -> bool:
        """Whether whoever reads this page may not open the record ``ref`` (``visibility.shut_to``, asked once of each for the request)."""
        me, held = self.reader(), getattr(self._local, "shut", None)
        reach = self.reach_of(me)
        if held is None or held[0] is not reach:
            self._local.shut = held = (reach, visibility.shut_to(self.hub, me, reach))
        return held[1](ref)

    def told(self, reasons) -> list[str]:
        """Reasons as the reader of the page may be told them (``specifications.told``), on what is drawn for them alone."""
        return specifications.told(self.hub, reasons, self.reader())

    def told_uses(self, uses: list[tuple[str, str | None]]) -> str:
        """What keeps a definition in use (``Hub.retire_blockers``), as the items of a list, each a link to the page that changes it: to a
        specification only for who may be told which."""
        said = [(words, href if not isinstance(why, specifications.Reason) or words != str(why) else None)
                for why, href in uses for words in self.told([why])]
        return "".join("<li>" + (f'<a href="{e(href)}">{e(words)}</a>' if href else e(words)) + "</li>" for words, href in said)

    def reach_of(self, me):
        """What ``me`` may reach under scopes, built once for the request (a page that checks many records asks
        once); never kept past it: the next request builds its own."""
        local = getattr(self, "_local", None)
        held = getattr(local, "reach", None) if local is not None else None
        if held is not None and held[0] is me:
            return held[1]
        reach = self.hub.reach(me)
        if local is not None:
            local.reach = (me, reach)
        return reach

    def start_buttons(self, me, rtype: str, ref: str, *, walks: bool | None = None, kind: str = "") -> str:
        """The workflows this member may start about a record of this type: one button each, opening its start
        form in the dialog with the record already chosen. Every page that offers work about a record uses these.
        A locked record's own workflow is not offered: it is not started again (``Engine.start_over_refusal``); nor
        is a scheduled one on a record its ``trigger.where`` leaves out (``Engine.where_refusal``), nor any on a
        record its package keeps as it was (``Engine.held_refusal``).

        ``walks``: True, only the work that walks this record itself and is not its type's own workflow (that one is
        its moves): offered beside its moves, on the record (filling a template into a new document); False, only
        the rest (the Work tab's, so the record's page offers each once). ``kind``: the buttons' look (``secondary``)."""
        hub = self.hub
        rt = hub.record_type(rtype)
        own = hub.own_workflows(rt) if rt else set()  # its moves, not work about it: each one a record of the type may follow
        if hub.engine.held_refusal(ref, me):   # its package keeps it as it was (withdrawn): no work is offered on it
            return ""

        def walking(wf) -> bool:
            return bool(wf.record) and not wf.new_record and wf.id not in own

        def button(wf) -> str:
            look = f'btn{" " + e(kind) if kind else ""}'
            if hub.engine.start_opens_form(wf):  # nothing to ask, and a form next: one click starts it, no empty dialog first
                return (f'<form method="post" action="/start" class="inline"><input type="hidden" name="_workflow" '
                        f'value="{e(wf.id)}"><input type="hidden" name="_record" value="{e(ref)}">'
                        f'<input type="hidden" name="_fixed" value="1"><button class="{look}">{e(wf.title)}</button></form>')
            return (f'<a class="{look}" href="/start/{e(wf.id)}?record={e(urllib.parse.quote(ref, safe=""))}" '
                    f'data-modal>{e(wf.title)}</a>')

        return "".join(
            button(wf)
            for wf in (w["workflow"] for w in hub.workflows())
            if (walks is None or walking(wf) == walks)
            and rtype in hub.engine.start_on(wf) and hub.start_offered(me, wf)
            and not hub.engine.start_over_refusal(wf, ref) and not hub.engine.where_refusal(wf, ref)
            and not self._open_twin(wf, ref) and not hub.engine.guard_refusal(wf, me, ref))

    def _open_twin(self, wf, ref: str) -> bool:
        """A workflow that allows one open run for each record (``trigger.one_open_per = "record"``), with one open on
        this record already: starting another is refused, so it is not offered (its own work is on the record's page)
        unless the trigger lets a starter confirm another."""
        return (getattr(wf, "one_open_per", None) == "record" and not wf.allow_duplicate
                and self.hub.engine.open_duplicate(wf, ref, {}) is not None)

    def key_tag_of(self, rec: dict | None, text: str = "", *, seen: bool = False) -> str:
        """A record's key, muted, to go before its name wherever a page lists records related to the one it shows
        (its children, what links to it, what was made from it): ``CatalogMixin.key_shown`` says which key, or none
        (a type that keys none, a record a restriction withholds, a name that already begins with it)."""
        key = self.hub.key_shown(rec, seen=seen)
        return f'<span class="key">{e(key)}</span> ' if key and not text.startswith(key) else ""

    def record_link(self, ref: str, read=None) -> str:
        """``read``: how the record is read (``ref`` -> the record), for a page that names many and reads each once."""
        t, _, rid = ref.partition("/")
        if t in self.hub.member_types():
            return self.who(rid) if self.hub.db.members.exists({"_id": rid}) else e(ref)
        me = self.reader()
        rt = self.hub.record_type(t)
        if rt and self._record_closed(me, ref):  # its title is what it holds, and out of their reach there is no title and no link
            return f'<span class="muted">{e(rt.label)} you may not open</span>'
        rec = (read(ref) if read else self.hub.records.read(t, rid)) if self.hub.record_type(t) else None
        if rec:  # named by its title; the field's label says what it is
            name = self.hub.short_title(rec)
            gone = ' <span class="muted">(deleted)</span>' if self.hub.is_gone(rec) else ""
            return f'{self.key_tag_of(rec, name)}<a href="{e(self.record_href(ref))}">{e(name)}</a>{gone}'
        return f'<a href="{e(self.record_href(ref))}">{e(rt.label if rt else ref)}</a>'

    WAITS_FOR = 10   # the most records one refusal names

    def waits_html(self, no) -> str:
        """The records a way out waits for, beside a gate's words (``gates.Refusal.waits_for``): of those the reader may open, each its key
        and title, a link, and past the first ten how many more. Nothing says that there are others. "" when there are none, or there
        was no gate (``no`` None)."""
        me, refs = self.reader(), tuple(getattr(no, "waits_for", ()))
        named = sorted((r for r in refs if not self._record_closed(me, r)), key=lambda r: ((k := self.hub.key_of(r) or r).rpartition("-")[0], len(k), k))
        said = [self.record_link(r) for r in named[:self.WAITS_FOR]]
        if more := len(named) - len(said):
            said.append(f"{more} more")
        return f'<p class="waits">Waiting for {", ".join(said[:-1])}{" and " if len(said) > 1 else ""}{said[-1]}.</p>' if said else ""

    def _record_closed(self, me, ref: str) -> bool:
        """Whether a record of a kind this organization has is not for this reader to open: their groups may not read its kind, or
        it is out of their reach under scopes. (``record_link`` and ``linked_words`` both ask it, so they never differ.)"""
        return me is None or not self.hub.may(me, "view", ref, reach=self.reach_of(me))

    def _told_of(self, me, ref: str) -> bool:
        """Whether a page that shows something else names the record ``ref`` to this reader: one they may open, and any member, who is
        named to everybody (but for one out of their reach)."""
        if ref.partition("/")[0] in self.hub.member_types() or self.hub.record_type_for_reading(ref.partition("/")[0]) is None:
            return not self.reach_of(me).keeps_from(ref)
        return not self._record_closed(me, ref)

    def linked_words(self, text: str, links) -> str:
        """Words as HTML, with each record key Nova itself named in them (``links``, from the code that wrote the words:
        ``nova/keylinks.py``) a link to that record, for a reader who may open it. Any other key in the words, one that was
        not named in ``links``, one whose record this reader may not open, and one that names no record, is plain text like the rest
        (never a link, and never a title or other word of a record they may not read). The words and each key are escaped."""
        text = str(text or "")
        me = self.reader()
        out, at = [], 0
        for link in keylinks.clean(text, links):
            start, key = link["at"], link["key"]
            out.append(e(text[at:start]))
            at = start + len(key)
            found = self.hub.find_key(None, key)   # which record the key names: who may open it is asked below, as ``record_link`` asks
            ref = (found or {}).get("ref")
            rt = self.hub.record_type(ref.partition("/")[0]) if ref else None
            out.append(f'<a href="{e(self.record_href(ref))}">{e(key)}</a>' if rt and not self._record_closed(me, ref) else e(key))
        out.append(e(text[at:]))
        return "".join(out)

    def _ref_text_html(self, ref: str) -> str:
        """A record a text field holds as its reference (the record a workflow wrote in as what posted this one):
        linked by its key and title (JOB-4 Fix the autoclave), not as ``Type/id``; one the reader may not open, or
        that is gone, as ``record_link`` gives it."""
        from ..views import ref_words
        me = self.reader()
        if me is None or ref.partition("/")[0] in self.hub.member_types() or self._record_closed(me, ref):
            return self.record_link(ref)
        words = ref_words(self.hub, me, ref)
        return self.record_link(ref) if words == ref else f'<a href="{e(self.record_href(ref))}">{e(str(words))}</a>'

    @staticmethod
    def _lower(label: str) -> str:
        """Lower-case a label for a sentence, keeping acronyms (SOP, PDF) as they are."""
        return schema.mid_sentence(label)

    @staticmethod
    def _control_id(name: str, described: bool) -> tuple[str, str]:
        """An id for a form control, and its attributes (``aria-describedby`` its help, when it has some)."""
        cid = f"f-{re.sub(r'[^A-Za-z0-9_-]', '-', name)}-{next(_IDS)}"
        return cid, f' id="{cid}"' + (f' aria-describedby="{cid}-help"' if described else "")

    @staticmethod
    def mark_html(words: str) -> str:
        """What a proposed type changes of a field ("New", "Changed: now required"), as a tag; "" for nothing."""
        return f' <span class="loz {"new" if words == "New" else "moved"} type-mark">{e(words)}</span>' if words else ""

    def _label_words(self, f) -> str:
        """A field's label as its control's; in the preview of a proposed type (``_mark``) with what is changed of it."""
        return (e(str(f.get("label") or f.get("name") or "")) + (REQ if f.get("required") else "")
                + self.mark_html(f.get("_mark", "")))

    def _labelled(self, f, ctl: str, cid: str, helps: list[str]) -> str:
        """A control in its label; its help below the label, read with the control (``aria-describedby``)."""
        if not helps:
            return f"<label>{self._label_words(f)}{ctl}</label>"
        # a field's own help may carry keys its writer named (``help_links``), linked where the reader may open the record
        said = " · ".join(self.linked_words(h, f.get("help_links")) if n == 0 and h == f.get("help") else e(h)
                          for n, h in enumerate(helps))
        return (f'<div class="field"><label>{self._label_words(f)}{ctl}</label>'
                f'<small id="{cid}-help" class="help">{said}</small></div>')

    CARDS = 5   # a single choice of this many or fewer is a row of option cards, not a drop-down
    CHIPS = 12  # a choice of several, of this many or fewer, is a row of chips to tick

    @staticmethod
    def _sent(name: str) -> str:
        """An empty value sent with a choice of several, so a form that showed it says so even with none ticked
        (unticking every one clears the list; a form that did not show it leaves it as it is)."""
        return f'<input type="hidden" name="{e(name)}" value="">'

    def _option_cards(self, f, options: list[tuple[str, str]], chosen: list[str], *, multi: bool = False) -> str:
        """A short choice as option cards (one of them) or chips (several): the native radio or checkbox is kept,
        hidden, for the keyboard, screen readers, ``required`` and posting; the card around it is what shows."""
        name = f["name"]
        cid, ids = self._control_id(name, bool(f.get("help")))
        kind, req = ("checkbox", "") if multi else ("radio", " required" if f.get("required") else "")
        if not multi and not f.get("required"):  # an optional choice can be left unset, as the empty option was
            options = [("", self._unset_words(f, options))] + list(options)
            chosen = chosen or [""]
        cards = (self._sent(name) if multi else "") + "".join(
            f'<label class="radio{" multi" if multi else ""}"><input type="{kind}" class="opt-input" '
            f'name="{e(name)}" value="{e(v)}"{req}{" checked" if v in chosen else ""}> <span>{e(lbl)}</span></label>'
            for v, lbl in options)
        group = (f'<fieldset class="choices options"{ids}><legend>{self._label_words(f)}</legend>{cards}</fieldset>')
        if not f.get("help"):
            return group
        return f'<div class="field">{group}<small id="{cid}-help" class="help">{e(f["help"])}</small></div>'

    @staticmethod
    def _unset_words(f, options=()) -> str:
        """What a form's empty choice says: the field's own words for empty (``empty``: "As its level sets"), else
        None, or Not set where one of its choices is itself None (signed off by none)."""
        if f.get("empty"):
            return f["empty"]
        return "Not set" if any(str(lbl).strip().lower() == "none" for _, lbl in options) else "None"

    @staticmethod
    def _req_note(controls: str) -> str:
        """The one "* required" note a form with a required field starts with."""
        return REQ_NOTE if REQ in controls else ""

    @staticmethod
    def _editable(rt, moves: bool = False) -> list[dict]:
        """What a form edits; ``moves``: also what a lifecycle move decides (``by = "move"``), for its own screen."""
        return schema.form_fields(rt, moves=moves)

    def _value_html(self, f, rec) -> str:
        vals = [v for v in schema.get(rec, schema.locate(rec, f["path"], f.get("with"))) if v not in (None, "", [], {})]
        if f["type"] == "table":
            left = f["name"] in schema.rows_left_out(rec)
            return self._table_html(f, vals[0] if vals else [], left) if vals or left else "<span class='muted'>—</span>"
        out = []
        for v in vals:
            for item in (v if isinstance(v, list) else [v]):
                item = visibility.text_told(self.hub, None, item, self._shut) if isinstance(item, str) and f["type"] != "markdown" else item
                if f["type"] in ("decimal", "number") and decimals.number(item) is not None:
                    shown = decimals.words(item, f.get("unit")) if isinstance(item, decimals.Decimal) else str(item)
                    out.append(e(shown) + (f' <span class="unit">{e(f["unit"])}</span>' if f.get("unit") else ""))
                elif isinstance(item, bool):  # a yes or no, in words
                    out.append("Yes" if item else "No")
                elif f["type"] == "attachment" and isinstance(item, dict):
                    out.append(self._attachment_html(rec, item))
                elif f["type"] == "markdown" and isinstance(item, str):
                    out.append(self.markdown_html(item, rec))
                elif f["type"] == "reference" and schema.ref_of(item):
                    link = self.record_link(schema.ref_of(item)) + self._pin_html(f, rec, item)
                    out += [link] if link not in out or "<a " in link else []   # (that there are some they may not open is said once, not how many)
                elif (isinstance(item, str) and schema.REF_TEXT.fullmatch(item)
                      and self.hub.record_type(item.partition("/")[0])):  # a record kept as text (what posted it)
                    out.append(self._ref_text_html(item))
                elif f["type"] == "member" and isinstance(item, str):
                    out.append(self.who(item.removeprefix("member:")))
                elif f.get("people") and isinstance(item, str):  # a role or a member, by name: never an id
                    out.append(self._named_html(item))
                elif f["type"] == "datetime" and isinstance(item, str) and self._datetime_words(item):
                    out.append(f'<time datetime="{e(item)}">{e(self._datetime_words(item))}</time>')
                elif (f["type"] == "choice" and f["path"].endswith(".code") and str(item) not in (f.get("labels") or {})
                      and self._display_of(rec, f, item)):  # the type's own words for a code come first
                    out.append(e(self._display_of(rec, f, item)))  # a coded value: its display, not its code
                elif isinstance(item, (dict, list)):
                    out += [self._plain_html(told)] if (told := visibility.told(self.hub, self.reader(), item, self.reach_of(self.reader()))) else []
                elif isinstance(item, str) and f.get("language"):
                    out.append(f'<pre class="code" tabindex="0">{e(item)}</pre>')
                elif isinstance(item, str) and "\n" in item:
                    out.append(self._paras_html(schema.unlabelled(item, f.get("label"))))
                elif f["type"] == "choice":
                    out.append(e(self._choice_label(f, item)))
                elif isinstance(item, str):
                    out.append(lines_html(schema.unlabelled(item, f.get("label"))))
                else:
                    out.append(e(str(item)))
        return "<br>".join(out) if out else "<span class='muted'>—</span>"

    def _details_block(self, rt, widget: dict, rec: dict, left_out, empty: list) -> str:
        """A Details widget of a record's page. ``left_out``: whether the page has no row for a field (kept from the reader, not
        shown, ...); one with nothing in it is left out unless it says what that means, and a required one is named in ``empty``."""
        cells = []
        for f in (rt.field(n) for n in widget["fields"]):
            if left_out(f):
                continue
            if self._has_value(f, rec):
                html = self._value_html(f, rec)
                long = html.startswith("<div") or len(re.sub(r"<[^>]+>", "", html)) > 80
            elif f.get("empty"):
                html, long = f'<span class="muted">{e(f["empty"])}</span>', False
            else:
                if f.get("required") and schema.filled_in_by_hand(rt, f):
                    empty.append(f["label"])
                continue
            cells.append((f["label"], html, long))
        return details_widget(widget, cells)

    @staticmethod
    def _kept_words(listed: list) -> str:
        """Said under a page's lists, boards and numbers, as under a view's: always, so it tells nothing."""
        return f"<tr class='kv-wide'><td colspan=2><p class='muted small'>{KEPT_SAID}</p></td></tr>" if listed else ""

    def _beside_cards(self, req, me, ref: str, rt, rec: dict, view, unseen) -> list[str]:
        """The cards beside a record's page (#770): the widgets of the screen its space gives the type under ``schema.BESIDE``, each a
        section. One with nothing to say draws nothing, its title included, and one the page itself places (its view screen) is not
        drawn twice."""
        sc = self.hub.screen_for(rt, schema.BESIDE, rec)
        if sc is None:
            return []
        same = lambda w: (w["widget"], w.get("of"), str(w.get("fields")), str(sorted((w.get("said") or {}).items())))
        placed = {same(w) for t in (view.tabs if view is not None else ()) for w in t.get("widgets", {}).values()}
        shown = visibility.told(self.hub, me, rec, self.reach_of(me))   # what this person is shown, as the panels were given it
        out = []
        for tab in sc.tabs:
            widgets = tab.get("widgets") or {}
            for w in (widgets[k] for k in tab.get("order") or widgets if k in widgets):
                if same(w) in placed or not screen_widgets.stands(self.hub, me, w, rt, shown):
                    continue
                if w["widget"] == "details":
                    html = self._details_block(rt, w, shown, lambda f: f in unseen or not schema.shows(rt, f, shown), [])
                elif "of" in w:
                    html = self._viewer_widget(me, rt, w, shown, unseen, attach_below="")
                else:
                    html = self._listing_block(req, me, rt, w, ref, sc.id, quiet=(w.get("said") or {}).get("empty") in (None, "hide"))
                if html:
                    # a list an action works out after the page is drawn: its card is not there until it has something to say
                    later = " data-later hidden" if (w.get("said") or {}).get("action") else ""
                    out.append(f'<section class="side-block"{later}>{html}</section>')
        return out

    def _listing_block(self, req, me, rt, widget: dict, ref: str, sid: str, quiet: bool = False) -> str:
        """A list, a board or a number of a record's page (``nova/screen_widgets.py``), for ``me``: worked out and drawn as a
        view of this record does it, with nothing to move or add. One that can't be drawn says so, and the page goes on.
        ``quiet``: a list or a board with no row draws nothing."""
        if key := widget.get("said", {}).get("action"):   # worked out after the page is drawn (``list_pages.py``)
            return f'<div class="scr-listed">{self.listed_later(widget["title"], key, self.listed_screen_address(sid, key, ref))}</div>'
        try:
            _, ctx, w = screen_widgets.drawn(self.hub, me, widget, sid, rt.id, ref)
            if w["kind"] == "picture":   # in its own space, whatever the page is of; one they may not open leaves nothing
                if w["absent"]:
                    return ""
                req["_pictured"] = True   # the page needs what draws it (``pictured``)
                return f'<div class="scr-listed">{self.view_widget(req, me, w)}</div>'
            self.widget_locks(me, [w], ref)
            if quiet and w["kind"] != "count" and w.get("total") == 0 and not w.get("note"):
                return ""
            of = self.hub.record_type(w.get("type") or "")
            many = of.plural if of else "Records"
            w = {**w, "title": w["title"] or (f"Number of {self._lower(many)}" if w["kind"] == "count" else many)}
            out = self.view_widget(req, me, w, live=False)
            if w["kind"] == "list" and not w.get("note") and (more := w["total"] - len(w["rows"])) > 0:
                href = board_rest.every(self.hub, me, w, ctx, w["total"])
                go = f'<a href="{e(href)}">All of them<span class="vh">: {e(w["title"])}</span></a>' if href else f"{more} more are not shown here."
                out = out.removesuffix("</div>") + f'<p class="col-rest">{go}</p></div>'
            return f'<div class="scr-listed">{out}</div>'
        except Exception as exc:  # noqa: BLE001 - one part that fails never breaks the page
            logging.getLogger(__name__).warning("a %s of screen %s was not drawn: %s", widget["widget"], sid, type(exc).__name__)
            return "<div class='section'><p class='muted'>This part of the page can't be shown.</p></div>"

    def _screen_tab(self, rt, tab: dict, rec: dict, row, empty: list, *, block, filled: bool) -> str:
        """One tab of a record's view screen (``screens.page_tabs``), read: its long texts, then its fields as Details draws them
        (``row``, which names in ``empty`` a required one with nothing in it: said below, while the record can be ``filled`` in)."""
        fields = [rt.field(n) for n in tab["fields"]]
        texts = [] if rt.layout == "page" else [f for f in fields if f["type"] == "markdown" and f.get("show", True) is not False]   # (a page's are its content)
        if tab.get("widths") or tab.get("at"):   # laid out: a long text stands in its own place among them
            texts = []
        empty.clear()
        rows = laid_rows(tab, [f for f in fields if f not in texts], row, block)
        if empty and filled:
            rows += f"<tr><th>Not filled in</th><td class='muted'>{e(', '.join(dict.fromkeys(empty)))}</td></tr>"
        words = "".join(f"<h2 class='prose-label'>{e(f['label'])}</h2>{self._value_html(f, rec)}" for f in texts if self._has_value(f, rec))
        return words + (f"<table class='kv rec-details'>{rows}</table>" if rows else "") or "<p class='muted'>Nothing is filled in here yet.</p>"

    def _prose_html(self, prose, rec) -> str:
        """A page's long-text fields, read: each under its label when the type has two or more. One with nothing in
        it is left out, as an empty field is no row of the details table (never a bare dash)."""
        return "".join((f"<h2 class='prose-label'>{e(f['label'])}</h2>" if len(prose) > 1 else "") + self._value_html(f, rec)
                       for f in prose if self._has_value(f, rec))

    def _named_html(self, value: str) -> str:
        """One value of a ``people = true`` field: a role by its name, marked a role; a member as ``who`` shows
        them; anything else as written."""
        kind, words = self.hub.named_by(value)
        if kind == "role":
            return f'{e(words)} <span class="muted small">(group)</span>'
        if kind == "member":
            return self.who(value.strip())
        return e(words)

    # a table column's room: a date, a number, a yes or no stays as narrow as its words; a text column takes what is left
    _SHORT_COLUMNS = ("number", "decimal", "boolean", "date", "datetime", "choice")
    # a string longer than this in a column (a title, a sentence) makes it a column that wraps at its spaces, not a short one
    _LONG_STRING = 40
    _ADDRESS = re.compile(r"https?://\S+")

    @staticmethod
    def _cell_values(c, row) -> list:
        """What a table row holds in column ``c``, as ``_value_html`` reads it: its values with the empty ones left out."""
        return [v for v in schema.get(row, schema.locate(row, c["path"], c.get("with"))) if v not in (None, "", [], {})]

    def _table_html(self, f, rows, left: bool = False) -> str:
        """A table field's rows as a table: a column's values right-aligned when they are numbers, and each column given
        room by what it holds. A date or a yes or no is no wider than its words (``col-short``), and so is a text column
        with nothing in any row, which would only take room to show a dash. A text column with words, or a string with
        a long value in these rows (a title), is given room to wrap at its spaces (``col-long``); the rest are
        ``col-mid``. A cell whose whole value is a web address is marked ``url``, so it may break anywhere (it has no
        spaces to wrap at), and one whose whole value is a short key, id or date is marked ``tok``, so it stays on one line. Each cell carries its column's label (``data-label``) for a phone, where a row is stacked.
        A row about a record the reader may not open is left out, since its words are about that record, and it is said that there are such rows,
        not how many, here or where the record was handed out without some (``left``; ``visibility.rows_shown``, which leaves a link to one out
        of a row that stays)."""
        if not isinstance(rows, list):
            return self._plain_html(rows)
        cols = f["columns"]
        every = [row for row in rows if isinstance(row, dict)]
        me = self.reader()
        rows, kept = visibility.rows_shown(self.hub, me, cols, every, self.reach_of(me) if me else None)
        said = '<p class="muted small">Rows about records you may not open are not shown.</p>' if kept or left else ""
        if not rows and said:
            return said

        def kind(c):
            if c["type"] in self._SHORT_COLUMNS:
                return "col-short"
            vals = [v for row in rows for v in self._cell_values(c, row)]
            if c["type"] == "text":
                return "col-long" if vals else "col-short"
            return "col-long" if any(isinstance(v, str) and len(v) > self._LONG_STRING for v in vals) else "col-mid"
        kinds = {c["name"]: kind(c) for c in cols}

        def cls(c, row=None):
            names = (["num"] if c["type"] in ("number", "decimal") else []) + [kinds[c["name"]]]
            vals = self._cell_values(c, row) if row is not None else []
            if len(vals) == 1 and isinstance(vals[0], str):
                if self._ADDRESS.fullmatch(vals[0].strip()):
                    names.append("url")
                elif c["type"] not in self._SHORT_COLUMNS and markup.cell_class(vals[0]) == "tok":
                    names.append("tok")                   # a key, an id or a date in a string: one line, never ``CALL-`` over ``C01-01``
            return f' class="{" ".join(names)}"'
        head = "".join(f"<th{cls(c)} scope='col'>{e(c['label'])}"
                       + (f" <span class='unit'>({e(c['unit'])})</span>" if c.get("unit") else "") + "</th>"
                       for c in cols)
        body = "".join("<tr>" + "".join(f"<td{cls(c, row)} data-label=\"{e(c['label'])}\">{self._value_html({**c, 'unit': None}, row)}</td>"
                                        for c in cols)
                       + "</tr>" for row in rows)
        return (f'<div class="tablewrap"><table class="rows"><thead><tr>{head}</tr></thead><tbody>{body}</tbody>'
                f'</table></div>{said}')

    def _grant_line(self, t) -> str:
        """A grant tuple (``["scheme:clinical", "viewer", "group:partner#member"]``, or one recorded under the older names:
        ``["data_class:clinical", "reader", "role:partner#assignee"]``) as a sentence: "The partner group may view Clinical
        records", never the tuple."""
        obj, rel, who = (list(t) + ["", "", ""])[:3]
        rid = who.removeprefix("group:").removeprefix("role:").removesuffix("#member").removesuffix("#assignee")
        by = "Everyone" if rid == "everyone" else self.hub.role_name(rid).capitalize()
        kind, _, name = obj.partition(":")
        if kind in ("scheme", "data_class"):
            what = self.hub._class_label(name)
            words = {"viewer": "may view", "reader": "may view", "writer": "may create, edit, move and delete",
                     "editor": "may edit", "creator": "may create", "mover": "may move", "deleter": "may delete", "commenter": "may comment on",
                     "limiter": "may limit"}
            return f"{by} {words.get(rel, rel)} {what} records"
        if rel in ("starter", "taker"):
            wid, _, edge = name.partition("/")
            return f"{by} may start {wid}" if rel == "starter" else f"{by} may take the exit {edge} of {wid}"
        says = {"policy_owner": "approves changes to how the organization works", "member_admin": "manages members",
                "break_glass": "may open what a subject's restriction withholds"}
        return f"{by} {says[rel]}" if rel in says else " ".join(str(x) for x in t)

    def _kv_row(self, f, rec, label: str | None = None) -> str:
        """One field of a record's details, as a row of its table of labels and values. A field that is a table of
        rows takes the whole width under its label (Jira's and Confluence's way): squeezed into the value column its
        long text would wrap a word to a line and its last column would run over the side panel."""
        label = label or f["label"]
        html = self._value_html(f, rec)
        if f["type"] == "table" and html.startswith('<div class="tablewrap">'):
            return (f"<tr class='kv-wide'><th colspan=2 scope=colgroup>{e(label)}</th></tr>"
                    f"<tr class='kv-wide'><td colspan=2>{html}</td></tr>")
        return f"<tr><th>{e(label)}</th><td>{html}</td></tr>"

    @staticmethod
    def _grid_fixed(f) -> bool:
        """Whether a table's rows are the workflow's alone: its row key is written only by the workflow, so a person
        cannot make a row (nor take one away) and the grid offers no new row, "Add a row" or "Remove"."""
        return any(c.get("row_key") and c.get("by") == "workflow" for c in f["columns"])

    @staticmethod
    def _grid_labels(f) -> list[dict]:
        """The columns that say which row is which in a grid of fixed rows, shown read-only on each row: the row key
        and the first text column the workflow writes (a topic's number and its title)."""
        cols = [c for c in f["columns"] if c.get("by") == "workflow"]
        keys = [c for c in cols if c.get("row_key")]
        text = next((c for c in cols if not c.get("row_key") and c["type"] in ("string", "text")), None)
        return keys + ([text] if text else [])

    def _table_grid(self, f, rows, me) -> str:
        """A table field as a grid of inputs: each row's cells named ``<table>.<row>.<column>``, the rows it holds and no
        more. With the script the new row that is drawn after them (``data-grid-new``: its place) is out of sight and is what
        "Add a row" adds; without it that row is there to fill in, left blank it is dropped, and saving and editing again gives
        the next. A table that is full (``max_rows``) has none to fill in. With no row it says what it is for: the field's help,
        else what a row holds. A column only a workflow writes is not in it (the record's page shows it), except in a
        table whose rows only the workflow makes (``_grid_fixed``): there its row key and title are shown on each
        row, read-only, to say which row is which, and no new row is offered. In a type's preview
        (``_preview``) nothing adds or removes a row, one blank row shows the columns, and those only a workflow writes are named
        below; below the form (``kept``: a table the form does not ask for) it is every column over that row."""
        name, preview = f["path"], f.get("_preview")
        rows = [r for r in (rows or []) if isinstance(r, dict)]
        kept = preview == "kept"
        fixed = self._grid_fixed(f) and not kept
        most = f.get("max_rows") or schema.MAX_ROWS
        cols = [{**c, "_preview": preview} if preview else c for c in f["columns"] if kept or c.get("by") != "workflow"]
        labels = self._grid_labels(f) if fixed else []
        if fixed and not (rows and cols):
            return ""

        # (the same in every row; a type's preview offers no record, and a workflow or a screen is one)
        lists = {c["name"]: [] if preview and c.get("choices_from") in ("kept-workflows", "kept-screens") else self.choices_of(c)
                 for c in cols if c["type"] == "choice"}

        def cell(c, i, row):
            n = f"{name}.{i}.{c['name']}"
            v = row.get(c["name"])
            lab = f' aria-label="{e(c["label"])}, row {i + 1}"'
            if c["type"] == "boolean":  # a tick; unticked sends the hidden "false" before it, so it saves as no
                return (f'<input type="hidden" name="{e(n)}" value="false">'
                        f'<input type="checkbox" name="{e(n)}" value="true"{lab}{" checked" if v is True else ""}>')
            if c["type"] in ("choice", "member"):
                cur = "" if v is None else str(v).removeprefix("member:")
                opts = [*lists[c["name"]]] if c["type"] == "choice" else self.people_to_choose(self.member_choices(c, v))
                if cur and c.get("choices_from") and cur not in [o.value for o in opts]:   # one the list no longer gives: kept as it is
                    opts.append(Choice(cur, cur))
                return picker(n, opts, cur, attrs=lab)
            if c["type"] == "reference":
                shown = schema.ref_of(v) or ""
                now = [Choice(shown, self.ref_called(me, shown))] if shown else []
                if set(self.hub.concrete(c["target"])) <= self.hub.member_types():   # people, by name
                    offered = [x for x in self._refs_to_choose(self.hub.members_offered(c)) if x.value != shown]
                    return picker(n, offered + now, shown, attrs=lab)
                return picker(n, now, shown, attrs=lab, find="" if preview else self._find_for(c), typed=True, hint="a name or key")
            if c["type"] == "decimal":
                shown = decimals.text(v) if isinstance(v, decimals.Decimal) else "" if v is None else str(v)
                return (f'<input name="{e(n)}"{lab} inputmode="decimal" value="{e(shown)}" '
                        f'placeholder="{e(decimals.example(c["scale"]))}">')
            kind = {"number": "number", "date": "date", "datetime": "datetime-local"}.get(c["type"], "text")
            step = ' step="any"' if c["type"] == "number" else ""
            shown = "" if v is None else str(v)[:16] if c["type"] == "datetime" else str(v)
            known = f' list="{e(name)}-{e(c["name"])}" autocomplete="off"' if c.get("_offers") else ""   # offered, not the only words taken
            return f'<input type="{kind}" name="{e(n)}"{lab}{step}{known} value="{e(shown)}">'

        def unit(c):
            return f" <span class='unit'>({e(c['unit'])})</span>" if c.get("unit") else ""
        head = ("".join(f"<th scope='col'>{e(c['label'])}</th>" for c in labels)
                + "".join(f"<th scope='col'>{self._label_words(c)}{unit(c)}</th>" for c in cols))

        def drawn(i, row, mark=""):
            return (f"<tr{mark}>" + "".join(f"<td class='grid-label'>{e('' if row.get(c['name']) is None else str(row[c['name']]))}</td>"
                                            for c in labels)
                    + "".join(f"<td>{cell(c, i, row)}</td>" for c in cols) + "</tr>")
        body = "".join(drawn(i, row) for i, row in enumerate(rows))
        if preview:
            body += "" if fixed or rows else drawn(0, {})
        elif not fixed:
            new = drawn(len(rows), {}, f' data-grid-new="{len(rows)}"')
            body += new if len(rows) < most else f"<template>{new}</template>"   # full: only once a row is taken out
        keyed = [c["label"] for c in cols if c.get("row_key")]
        helps = [f["help"]] if f.get("help") else []
        if keyed and not (fixed or kept):
            helps.append(f"A row with no {keyed[0].lower()} is dropped.")
        if preview and not kept and (theirs := [c["label"] for c in f["columns"] if c.get("by") == "workflow"]):
            helps.append(f"The workflow writes: {', '.join(theirs)}.")
        # each help a sentence of its own (a capital, a full stop), so they read apart under the grid
        says = " ".join(h[:1].upper() + h[1:] + ("" if h[-1:] in ".!?" else ".") for h in (x.strip() for x in helps) if h)
        grows = add = ""
        if not (fixed or preview):
            grows = f' data-grid="{e(name)}" data-wide data-max="{most}"'   # data-wide: a row of inputs side by side asks the dialog it opens in for room, as a broad map does
            add = ("" if f.get("help") else f'<p class="grid-none">Nothing here yet. A row holds: {e(", ".join(c["label"] for c in cols))}.</p>') + (
                '<button type="button" class="btn secondary" data-grid-add hidden>Add a row</button>'
                '<small class="help no-script">A row left blank is dropped. Save, then edit again, to add another.</small>')
        return (f'<fieldset class="grid{" none" if grows and not rows else ""}"{grows}><legend>{self._label_words(f)}</legend>'
                f'<input type="hidden" name="{e(name)}" value="rows">'
                f'<div class="tablewrap"><table class="rows"><thead><tr>{head}</tr></thead><tbody{" data-grid-rows" if grows else ""}>{body}</tbody></table>'
                f'</div>{add}' + (f'<small class="help">{e(says)}</small>' if says else "")
                + "".join(f'<datalist id="{e(name)}-{e(c["name"])}">' + "".join(f'<option value="{e(v)}">{e(words)}</option>' for v, words in c["_offers"])
                          + '</datalist>' for c in cols if c.get("_offers")) + '</fieldset>')

    def _rows_from_form(self, f, form: dict, before=None) -> list[dict]:
        """A grid's rows as the form sent them, each cell as its column's type; a blank row is dropped. ``before``:
        the rows the record holds, which the grid shows in order: a datetime cell sent back as it was shown (to the
        minute) keeps its seconds and zone, and a row kept keeps what a column only a workflow writes holds in it
        (never taken from the form)."""
        name, found = f["path"], {}
        old = before if isinstance(before, list) else []
        form = self.lines_sent(f, form, old)
        for k in form:
            m = re.fullmatch(re.escape(name) + r"\.(\d{1,4})\.([A-Za-z_][A-Za-z0-9_]*)", k)
            if m:
                found.setdefault(int(m.group(1)), {})[m.group(2)] = form[k]
        old = [r for r in old if isinstance(r, dict)]  # the grid shows the rows that are rows, in order
        cols = {c["name"]: c for c in f["columns"] if c.get("by") != "workflow"}
        hubs = [c["name"] for c in f["columns"] if c.get("by") == "workflow"]
        fixed = self._grid_fixed(f)
        rows = []
        # a table whose rows only the workflow makes: every row the record holds stays (a person edits its cells, never
        # adds or drops one), one the form did not mention as it was
        for i in (range(len(old)) if fixed else sorted(found)):
            row = {}
            if i not in found:
                rows.append(dict(old[i]))
                continue
            for col, raw in found[i].items():
                c = cols.get(col)
                if c is None:
                    continue
                was = old[i].get(col) if i < len(old) and isinstance(old[i], dict) else None
                if c["type"] == "datetime" and isinstance(was, str) and isinstance(raw, str) and raw \
                        and raw == was[:16]:
                    row[col] = was     # shown to the minute and not changed
                    continue
                try:
                    v = self._coerce(c, raw)
                except Invalid as exc:
                    raise Invalid(f"{f['label']}, row {len(rows) + 1}: {exc}") from None
                if v not in (None, ""):
                    row[col] = v
            if fixed:
                row.update({n: old[i][n] for n in hubs if old[i].get(n) not in (None, "")})
                rows.append(row)
                continue
            if all(v is False for v in row.values()):
                row = {}  # a box left unticked is no cell: a row of only those is a row left blank
            kept = old[i] if row and i < len(old) else {}
            row.update({n: kept[n] for n in hubs if kept.get(n) not in (None, "")})
            if row and not all(row.get(n) not in (None, "") for n, c in cols.items() if c.get("row_key")):
                continue  # a row left without its key cell (``row_key``) is dropped, as one left blank
            if row:
                rows.append(row)
        return rows

    @staticmethod
    def _same_rows(new: list, old) -> bool:
        """Whether rows as sent are the rows the record holds: a reference held as {reference} or Type/id alike, and
        an empty cell (which a grid sends back as nothing) the same as none."""
        flat = lambda rows: [{k: (schema.ref_of(v) or v) if isinstance(v, dict) else v for k, v in x.items()  # noqa: E731
                              if v not in (None, "")} if isinstance(x, dict) else x for x in (rows or [])]
        return flat(new) == flat(old)

    def _pin_html(self, f, rec, item) -> str:
        """A pinned reference's version, named as its readers know it ("revision 4" where its type numbers its
        versions, ``Hub.version_words``; else the hub's "version 1"), and, when its record has changed since, the
        version now and a button that moves the pin on ("Use revision 5", "Use version 2"; "Use it as it is now"
        where its number is the same) for someone who may change the record."""
        if not f.get("pin") or not isinstance(item, dict) or "version" not in item:
            return ""
        ref = schema.ref_of(item)
        me = self.reader()
        word, was = self.hub.version_words(me, ref, item["version"])
        out = f' <span class="muted">{e(word)} {e(was)}'
        if self.hub.record_version(ref) == item["version"]:
            return out + "</span>"
        now = self.hub.version_words(me, ref)
        same = now == (word, was)
        out += (" (changed since)" if same else f" (now {e(now[1])})" if now[0] == word
                else f" (now {e(now[0])} {e(now[1])})") + "</span>"
        if rec.get("id") and rec.get("resourceType") and self.hub.may(me, "edit", rec, reach=self.reach_of(me)):
            out += (f'<form method="post" action="/records/{e(rec["resourceType"])}/{e(rec["id"])}/repin" class="inline">'
                    f'<input type="hidden" name="field" value="{e(f["name"])}">'
                    f'<input type="hidden" name="target" value="{e(ref)}">'
                    f'<button class="btn subtle">{"Use it as it is now" if same else f"Use {e(now[0])} {e(now[1])}"}'
                    f'</button></form>')
        return out

    def _datetime_words(self, v: str) -> str:
        """A stored date and time in words: Sun 22 Nov 2026, 09:44 (as kept; one with a zone in the organization's)."""
        from datetime import datetime
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return ""
        d = clock.local(d, self.hub.engine.zone())
        return f"{d:%a} {d.day} {d:%b %Y}, {d:%H:%M}"

    @staticmethod
    def _display_of(rec, f, code) -> str:
        """The words a coding keeps beside its code (``class.display`` beside ``class.code``), if any."""
        for c in schema.get(rec, f["path"][:-5]):
            for x in (c if isinstance(c, list) else [c]):
                if isinstance(x, dict) and x.get("code") == code and isinstance(x.get("display"), str) and x["display"]:
                    return x["display"]
        return ""

    def markdown_html(self, text: str, rec: dict | None, me: dict | None = None) -> str:
        """Formatted text as HTML for the member reading it: a ``[[link]]`` to what they may not open says "Not shown", and goes nowhere
        (``visibility.text_told``)."""
        from .. import markup
        hub = self.hub
        me = me or self.reader()
        rt = hub.record_type((rec or {}).get("resourceType", "")) if rec else None
        reach = self.reach_of(me) if me is not None else None
        text = visibility.text_told(hub, rt, str(text or ""), self._shut if me is self.reader() else visibility.shut_to(hub, me, reach))

        def resolve(target):
            if target.startswith("work:"):
                rid = target[5:].strip()
                try:  # anyone may open a piece of work; its title names its record only to who may read it
                    run = hub.engine.run(rid) if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", rid) else None
                except Exception:  # noqa: BLE001 - no such work
                    run = None
                return (self.run_href(run), hub.run_title(me, run), True) if run else None
            ref = hub.mention_ref(rt, target)  # no record (a draft's text): a ref or a key (DOC-9) still resolves
            if not ref:
                return None
            r = hub.records.read(*ref.split("/", 1)) if me is not None and hub.may(me, "view", ref, reach=reach) else None
            return (self.record_href(ref), hub.title(r), True) if r else None
        members: dict = {}

        def member(mid, plain=False):  # an ``@id`` of a member shows as that member; the text keeps the id
            if mid not in members:
                try:
                    members[mid] = hub.member(mid)
                except NotFound:
                    members[mid] = None
            return None if members[mid] is None else self.member_at(members[mid], plain)
        resolve.member = member
        return f'<div class="prose">{markup.render(text, resolve)}</div>'

    @staticmethod
    def _has_value(f, rec) -> bool:
        return schema.holds(rec, f)

    def _attachment_html(self, rec, a: dict) -> str:
        name = str(a.get("name") or a.get("title") or "file")
        if isinstance(a.get("blob"), str) and re.fullmatch(r"[0-9a-f]{64}", a["blob"]) and rec.get("id"):
            size = a.get("size")
            kb = f' <span class="muted">{max(1, round(size / 1024))} KB</span>' if isinstance(size, int) else ""
            href = f"/records/{urllib.parse.quote(str(rec.get('resourceType', '')))}/{urllib.parse.quote(rec['id'])}/files/{a['blob']}"
            viewer = hooks.viewer_for(self.hub.pack, name, str(a.get("contentType") or ""))  # a module's, or the office editor
            office = hooks.ask(viewer[0], "buttons", "", self, rec, a, kind=str) if viewer else ""
            return f'<a href="{e(href)}">{e(name)}</a>{kb}{self._ways_html(self.file_ways(rec, a))}{office}'
        url = str(a.get("url") or "")
        if re.match(r"https?://", url):
            return f'<a href="{e(url)}" rel="noopener noreferrer">{e(name if a.get("name") else url)}</a>'
        return e(name)

    HIDDEN_KEYS = {"resourceType", "id", "meta", "implicitRules", "contained", "extension", "modifierExtension"}

    @staticmethod
    def _plain_of(item):
        """A common shape as one short phrase, or None: a code, an amount, a name, a span of time."""
        if not isinstance(item, dict):
            return None
        keys = set(item)
        if keys & {"coding", "text"} and keys <= {"coding", "text"}:  # a coded concept: its words
            codes = item.get("coding") or []
            return item.get("text") or next((c.get("display") or c.get("code") for c in codes if isinstance(c, dict)
                                             and (c.get("display") or c.get("code"))), None)
        if "code" in keys and keys <= {"system", "code", "display", "version", "userSelected"}:
            return item.get("display") or item.get("code")
        if "value" in keys and keys <= {"value", "unit", "system", "code", "comparator"}:  # an amount
            return " ".join(str(x) for x in (item.get("comparator"), item.get("value"), item.get("unit") or
                                             item.get("code")) if x not in (None, ""))
        if keys & {"given", "family"} and keys <= {"given", "family", "prefix", "suffix", "use", "text"}:
            return item.get("text") or " ".join([*(item.get("prefix") or []), *(item.get("given") or []),
                                                 item.get("family") or "", *(item.get("suffix") or [])]).strip()
        if keys & {"start", "end"} and keys <= {"start", "end"}:
            return " – ".join(RecordPages._when(item.get(k)) for k in ("start", "end") if item.get(k))
        if "value" in keys and keys <= {"system", "value", "use", "rank", "period", "type"}:  # a phone, an id
            how = item.get("system")
            return f"{item['value']}" + (f" ({how}{', ' + item['use'] if item.get('use') else ''})" if how else "")
        return None

    @staticmethod
    def _when(v) -> str:
        v = str(v)
        return v[:16].replace("T", " ") if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d.*", v) else v

    def _key_words(self, k) -> str:
        k = str(k)
        if re.fullmatch(r"(value|effective|onset|abatement|deceased|multipleBirth|occurrence|performed|born)[A-Z]\w*", k):
            k = re.match(r"[a-z]+(?:Birth)?", k).group(0)  # valueQuantity is the value; effectiveDateTime is when
        return {"effective": "When", "issued": "Reported", "authoredOn": "Written"}.get(k, self.human(k))

    @staticmethod
    def _paras_html(text: str) -> str:
        """Words of more than one line, as the person wrote them: a paragraph for each part a blank line ends, a
        line break for each other new line, in the page's own type (not a box of code)."""
        parts = [p.strip("\n") for p in re.split(r"\n\s*\n", text.strip()) if p.strip()]
        return '<div class="paras">' + "".join(f"<p>{'<br>'.join(e(x) for x in p.split(chr(10)))}</p>"
                                               for p in parts) + "</div>"

    def _plain_html(self, item, depth: int = 0) -> str:
        """A nested value in words, not JSON: a {title, text} section as a heading and its text, a {text} as its
        text, a reference as a link, a code or amount or name as its words, other objects as labelled lines."""
        if isinstance(item, list):
            return "".join(f"<div>{self._plain_html(x, depth + 1)}</div>" for x in item if x not in (None, "", {}, []))
        if not isinstance(item, dict):
            if isinstance(item, bool):
                return "Yes" if item else "No"
            text = "" if item is None else self._when(item) if isinstance(item, str) else str(item)
            return f"<span class='wrap'>{e(text)}</span>" if "\n" not in text else self._paras_html(text)
        if schema.ref_of(item) and set(item) <= {"reference", "display", "type"}:
            return self.record_link(schema.ref_of(item))
        if "text" in item and set(item) <= {"title", "text", "status", "div"}:
            head = f"<h4 class='section-title'>{e(item['title'])}</h4>" if item.get("title") else ""
            body = str(item.get("text") or "")
            return head + (f"<p class='wrap'>{e(body)}</p>" if body else "<p class='muted'>—</p>")
        phrase = self._plain_of(item)
        if phrase:
            return f"<span class='wrap'>{e(phrase)}</span>"
        shown = {k: v for k, v in item.items() if v not in (None, "", {}, []) and k not in self.HIDDEN_KEYS}
        if depth > 3:  # deep: its words on one line, never JSON
            return "<span class='wrap'>" + e("; ".join(f"{self._key_words(k)}: {self._flat(v)}" for k, v in shown.items())) + "</span>"
        rows = "".join(f"<div><span class='muted'>{e(self._key_words(k))}:</span> {self._plain_html(v, depth + 1)}</div>"
                       for k, v in shown.items())
        return f"<div class='kv'>{rows}</div>"

    def record_words_html(self, rec) -> str:
        """A whole record in words, as its Details tab says it (a peek at it, what a step reads): its state, and each
        field that holds something by its label, a reference by its title, a member by name, a choice in words. A
        field of a class the reader may not read is not there; a value of no known type is said as ``_plain_html``."""
        rt = self.hub.record_type_for_reading(rec.get("resourceType") or "") if isinstance(rec, dict) else None
        if rt is None:
            return self._plain_html(rec)
        unseen = visibility.hidden_fields(self.hub, self.reader(), rt, where=rec)
        lc = rt.lifecycle
        st = schema.first(rec, lc["path"]) if lc else None
        lf = rt.field(lc["path"]) if lc else None  # its state, by its field's own name (a lab result's Review)
        rows = [((lf or {}).get("label") or "Status", e(rt.state_label(st)))] if st else []
        for f in rt.fields:
            if (f.get("show", True) is False or f.get("advanced") or f in unseen or (lc and f["path"] == lc["path"])
                    or (f["type"] == "list" and any(g["path"] == f["path"] + ".*" for g in rt.fields))
                    or not self._has_value(f, rec) or not schema.shows(rt, f, rec)):
                continue
            rows.append((f["label"], self._value_html(f, rec)))
        if not rows:
            return "<p class='muted'>Nothing filled in.</p>"
        return "<div class='kv'>" + "".join(f"<div><span class='muted'>{e(lbl)}:</span> {v}</div>" for lbl, v in rows) + "</div>"

    def _flat(self, v) -> str:
        if isinstance(v, dict):
            if schema.ref_of(v):
                return v.get("display") or schema.ref_of(v)
            return self._plain_of(v) or ", ".join(self._flat(x) for k, x in v.items() if k not in self.HIDDEN_KEYS)
        if isinstance(v, list):
            return ", ".join(self._flat(x) for x in v)
        return self._when(v) if isinstance(v, str) else str(v)

    def _resolve_ref(self, f, typed: str) -> str:
        """A reference as the form sent it: ``Type/id``; a key (REQ-12), an own number or an identifier, which names
        its record as ``[[...]]`` does, when that record is one the field may point at; or a name typed into a search
        box, found in the store by its words."""
        typed = str(typed).strip()
        targets = self.hub.concrete(f["target"])  # a base type's target (Subject) takes each type extending it
        if "/" in typed and typed.split("/", 1)[0] in (set(targets) | self.hub.member_types()):
            return typed
        if "*" in targets and "/" in typed and self.hub.record_type(typed.split("/", 1)[0]):
            return typed  # a reference to any record: its address, of a type the hub has
        me = getattr(getattr(self, "_local", None), "me", None)
        if "*" in targets:  # any record: picked from the suggestions ("its title · its key"), or its key typed
            tail = typed.rsplit(" · ", 1)[1].strip() if " · " in typed else typed
            if "/" in tail and self.hub.record_type(tail.split("/", 1)[0]):
                return tail
            hit = self.hub.find_key(me, tail) if me is not None else None  # None would be the hub's unchecked lookup
            if hit and hit.get("ref"):
                return hit["ref"]
        elif me is not None:  # a key names its record, never another whose words merely hold it (REQ-12 in "REQ-120")
            hit = self.hub.find_key(me, typed)
            if hit and str(hit.get("ref") or "").split("/", 1)[0] in targets:
                return hit["ref"]
        if all(t == "*" for t in targets):
            if str(f.get("path") or "").endswith(".*") or not typed:
                raise Invalid(f"{f['label']}: {typed!r} is not a record's address (Type/id, as its page's address "
                              f"ends) or key")
            # one record, by its name: found among the records the member reads, of any type
            words = re.split(r" \(| · ", typed, maxsplit=1)[0].strip()
            found = self.hub.search_records(getattr(getattr(self, "_local", None), "me", None), None, limit=50,
                                            text=words)  # (a member's own: only what they reach)
            exact = [r for r in found if words.lower() == self.hub.title(r).strip().lower()]
            hits = list(dict.fromkeys(f"{r['resourceType']}/{r['id']}" for r in (exact or found)))
            if len(hits) == 1:
                return hits[0]
            raise Invalid(f"{f['label']}: " + (f"no record is called {typed!r}: type its name or key, or pick one of "
                                               f"those suggested" if not hits else
                                               f"{len(hits)} records are called {typed!r}: type its key, or pick it "
                                               f"from those suggested"))
        if " › " in typed and not f.get("list") and not str(f.get("path") or "").endswith(".*") and (placed := self._place_by_path(f, typed)):
            return placed   # a place typed by its path
        hits = []
        if " · " in typed:  # picked from the suggestions: the id after the dot decides
            rid = typed.rsplit(" · ", 1)[1].strip()
            for t in targets:
                if t != "*" and t not in self.hub.member_types() and self.hub.records.read(t, rid):
                    return f"{t}/{rid}"
        lead = lambda text: re.sub(r"^[A-Za-z][A-Za-z0-9]{0,7}-\d+\s+(?=\S)", "", re.split(
            r" \(| · ", text, maxsplit=1)[0].strip())  # "WEB-3 Name (born …) · card …": its name part, without the key
        for t in targets:
            if t == "*" or t in self.hub.member_types() or not self.hub.record_type(t):
                continue
            words = lead(typed)  # a title as shown is searched by its name part
            try:  # as the member (their reach is in the query); no member: what every reader sees, no stub of what is closed
                found = self.hub.within_reach(me, self.hub.search_records(me, t, limit=50, text=words))
            except Denied:  # a type they may not read has no record called so, for them
                found = []
            name = lambda r: self.hub.title(r).strip().lower()
            exact = [r for r in found if r["id"] == typed or typed.lower() in (name(r), lead(name(r)))]
            hits += [f"{r.get('resourceType') or t}/{r['id']}" for r in (exact or found)]
        hits = list(dict.fromkeys(hits))  # a type and one under it are both targets: a record is found by each
        if len(hits) == 1:
            return hits[0]
        raise Invalid(f"{f['label']}: " + (f"no record is called {typed!r}" if not hits else
                                           f"{len(hits)} records are called {typed!r}: type more of it (a date "
                                           f"or number), or open the one you mean and link it from there"))

    def _ref_options(self, f, refs: list[str], me, rec: dict | None = None) -> tuple[list[tuple[str, str]], bool]:
        """The records a reference field may be set to, as (Type/id, key and title), and whether there are too many to
        list (then a name is typed). What it points at now (``refs``) is always one, even beyond the list or not
        readable by this member: saving the form never drops a link the member did not touch. A field with ``same``
        offers only the records that share that field's value with ``rec`` (a parcel's crate at its own site);
        while ``rec`` has none yet, all of them are offered, told apart, and saving refuses one that is not of its
        own. Records that still share a name are told apart. A new record that is owned and sits in a tree (its owner
        is preset) is offered, as its parent, only its owner and what is owned inside it, down the owner chain; one
        already made, where it is kept and its place in the tree, only the root it is kept under (its space) and what
        is inside that (``_home_root``). Either way each is named by its path (``_path_label``). A field that names a
        place (a space or a folder, ``_is_place_field``), or that says where its record is kept (``_is_location``), offers only
        the places the record may go (``_place_options``)."""
        if self._is_place_field(f):
            return self._place_options(me, f, refs, rec)
        options, many = [], False
        within = self._within_owner(f, rec)  # the owner a new record's parent must be in, or None
        home = None if within else self._home_root(f, rec)  # the root a record already made stays under, or None
        pathed = bool(within) and self._folder_tree(self.hub.record_type((rec or {}).get("resourceType") or ""))
        scope = None  # the value of the field ``same`` names, in the record the form is for
        if f.get("same") and rec:
            own = self.hub.record_type(rec.get("resourceType") or "")
            sf = own.field(f["same"]) if own else None
            if sf is not None:
                scope = schema.ref_of(schema.first(rec, sf["path"])) if sf["type"] == "reference" \
                    else schema.first(rec, sf["path"])
        members = self.hub.member_types()
        options += self.hub.members_offered(f)   # a reference to a member of the organization: the people on the team
        for t in self.hub.concrete(f["target"]):
            if t in members:
                continue
            elif t in specifications.KINDS and (specifications.KINDS[t].kept or specifications.KINDS[t].powers) and not self._may_read(me, t):
                options += [(r, specifications.choice(self.hub, me, r)) for r in specifications.in_force_of(self.hub, t)]   # by name: they may not open one
            elif t != "*" and self.hub.record_type(t) and self._may_read(me, t):
                tt = self.hub.record_type(t)
                tsf = tt.field(f["same"]) if f.get("same") and tt else None
                if tsf is not None and scope:  # only the records of the same scope (a crate at its own site)
                    found = [r for r in self.hub.records.search(t, limit=None, **self.hub._reach_arg(me, [t]))
                             if (schema.ref_of(schema.first(r, tsf["path"])) if tsf["type"] == "reference"
                                 else schema.first(r, tsf["path"])) == scope]
                elif (within and tt.owner) or home:   # only the owner (the root) and what is inside it, every one
                    top = within or home                  # asked before the cut
                    found = [r for r in self.hub.records.search(t, limit=None, **self.hub._reach_arg(me, [t]))
                             if f"{t}/{r['id']}" == top or top in self.hub.owner_chain(r)]
                else:
                    found = self.hub.records.search(t, limit=PICK + 1, **self.hub._reach_arg(me, [t]))
                found = self.offered_of(me, t, found)
                many = many or len(found) > PICK
                # no scope yet: every one, each with the record it is of, to tell them apart
                options += [(f"{t}/{r['id']}", self._path_label(r) if home or (within and pathed) else
                             self._with_scope(self.hub.labelled(r), r, tsf)
                             if tsf is not None and not scope else self.hub.labelled(r)) for r in self.hub.as_shown(me, found[:PICK])]
        if home or (within and pathed):   # named by their paths: in path order, so the tree reads from its root down
            options.sort(key=lambda o: o[1].casefold())
        have = {v for v, _ in options}

        reach = self.reach_of(me)

        def shown(r):
            t, _, rid = r.partition("/")
            if t in members:
                m = self.hub.db.members.find_one({"_id": rid}, fields=["name"])
                return m["name"] if m else r
            if t in specifications.KINDS and not self._may_read(me, t):
                return specifications.choice(self.hub, me, r)
            return (self.hub.labelled(self.hub.records.read(t, rid) or {}) or r) \
                if self._may_read(me, t) and not reach.keeps_from(r) else r
        options = [(r, shown(r)) for r in refs if r not in have] + options
        names: dict[str, int] = {}
        for _, lbl in options:
            names[lbl] = names.get(lbl, 0) + 1
        # records that still share a name are told apart by the end of their address
        return [(v, f"{lbl} · {v.split('/', 1)[1][-6:]}" if names[lbl] > 1 else lbl) for v, lbl in options], many

    def offered_of(self, me, t: str, recs: list[dict]) -> list[dict]:
        """Of these records of the type ``t``, those a field may be set to anew: a space follows a specification that was approved, and a
        picture is drawn with a drawing in force."""
        if t in specifications.KINDS:
            return [r for r in recs if specifications.says(self.hub, f"{t}/{r['id']}")]
        return drawings.offered(self.hub, me, recs) if t == drawings.DRAWING_TYPE else recs

    def ref_text(self, rec: dict, any_type: bool = False) -> str:
        """What the box of a field that names a record holds for it, read back by ``_resolve_ref``: its name and its id; where it may be
        of ``any_type``, its title, its type and its key (or address)."""
        if not any_type:
            return f"{self.hub.labelled(rec, seen=True)} · {rec['id']}"
        ref, rt = f"{rec['resourceType']}/{rec['id']}", self.hub.record_type(rec["resourceType"])
        return f"{self.hub.title(rec, seen=True) or ref}" + (f" ({rt.label})" if rt else "") + f" · {self.hub.key_shown(rec, seen=True) or ref}"

    def ref_called(self, me, ref: str) -> str:
        """What a record is called, for a reader who may open it; else its address, which the form holds already."""
        if ref.partition("/")[0] in self.hub.member_types():
            return self.member_name(ref.partition("/")[2]) or ref
        rec = self._seen_by(me, ref)
        return self.hub.labelled(rec, seen=True) if rec else ref

    def _seen_by(self, me, ref: str) -> dict | None:
        """A record as ``me`` may see it, or None where they may not open it."""
        t, _, rid = ref.partition("/")
        if not self.hub.record_type(t) or not self._may_read(me, t) or self.reach_of(me).keeps_from(ref):
            return None
        return self.hub.face_of(me, self.hub.records.read(t, rid))

    @staticmethod
    def _find_for(f: dict) -> str:
        """The address that finds the records a reference field may be set to, by its types (``api_choices``)."""
        return "/api/choices" + ("" if "*" in f["target"] else f"?of={urllib.parse.quote(','.join(f['target']), safe=',')}")

    def choices_of(self, f: dict) -> list[Choice]:
        """The choices of a choice field, each by its words, with the line its provider gives it (``choices_from``)."""
        lines = f.get("lines") or {}
        return [Choice(str(x), self._choice_label(f, x), lines.get(str(x), "")) for x in f["choices"]]

    def people_to_choose(self, members: list[dict]) -> list[Choice]:
        """These members, by name, each with what they are: an agent, a service, or a person's title."""
        kinds, titles = {"agent": "An agent", "service": "A service"}, self._titles()
        return [Choice(m["id"], m["name"], kinds.get(m.get("kind") or "") or titles.get(m["id"], "")) for m in members]

    def person_picker(self, name: str, members: list[dict], value=None, **more) -> str:
        """A picker of one of these members (``picker``, which ``more`` is for)."""
        return picker(name, self.people_to_choose(members), value, **more)

    def types_to_choose(self, types) -> list[Choice]:
        """These record types, each by its label, with its summary."""
        return [Choice(rt.id, rt.label, rt.summary, origin=self.hub.origin("type", rt.id)) for rt in types]

    def _titles(self) -> dict[str, str]:
        """The people's titles, by id, as whoever the page is for reads them in the people's records: none for one who doesn't."""
        me, rtype = self.reader(), self.hub.member_kind_types().get("person", "")
        if me is None or not self._shows_member_record(me) or not self.hub.record_type(rtype):
            return {}
        return self.hub._row_once(("people's titles", me["id"]), lambda: {
            r["id"]: str(r["title"]) for r in self.hub.search_records(me, rtype, limit=None) if r.get("title")})

    def _refs_to_choose(self, options: list[tuple[str, str]], places: bool = False) -> list[Choice]:
        """The records a field offers (``(ref, words)``), each with its type where they are of several, or, of a member, what they are.
        ``places``: named by their paths, so what tells one apart is said first, and the whole path is kept."""
        types, called = {v.partition("/")[0] for v, _ in options}, self.hub.member_types()
        people = {c.value: c.line for c in self.people_to_choose(self.hub.members())} if types & called else {}
        kinds = {t: rt.label for t in types if len(types) > 1 and (rt := self.hub.record_type(t))}
        return [Choice(v, self._tail_last(lbl) if places else lbl, people.get(v.partition("/")[2]) or kinds.get(v.partition("/")[0], ""),
                       whole=lbl if places else "")
                for v, lbl in options]

    def _sits_below(self, rt, ref: str) -> set[str]:
        """Every record that sits under ``ref`` in the tree of the type ``rt``, at any depth: one search for each type of it."""
        kids: dict[str, list[str]] = {}
        for t in self.hub.tree_types(rt.id):
            tt = self.hub.record_type(t)
            for r in self.hub.records.search(t, limit=None):
                if up := self.hub.parent_of(tt, r):
                    kids.setdefault(up, []).append(f"{t}/{r['id']}")
        found, layer = set(), [ref]
        while layer:
            layer = [k for up in layer for k in kids.get(up, ()) if k not in found]
            found.update(layer)
        return found

    def _is_place_field(self, f: dict) -> bool:
        """Whether a reference field names a place: only spaces and folders (a document control space, a folder, a
        template or a package, which are kinds of folder), one value; or the field a form asks its record's Location with
        (``_form_input`` marks it)."""
        if f.get("_place"):
            return True
        if f.get("list") or f["path"].endswith(".*") or f.get("_plain"):
            return False
        kinds = self.hub.concrete(f["target"]) if "*" not in f["target"] else []
        spaces = set(self.hub.space_types())
        return bool(kinds) and all(t in spaces or (self.hub.record_type(t) is not None and self.hub.record_type(t).is_a("Folder"))
                                   for t in kinds)

    def _place_options(self, me, f: dict, refs: list[str], rec: dict | None, index=None) -> tuple[list[tuple[str, str]], bool]:
        """The places a record may go (a Location, or a start form's place): every space and folder the member may read,
        each named by its path, in path order, except those the record may not go into (``Places.problem``, the one question
        the start guards and the server ask too: the record itself and what is inside it, a folder a package locks or keeps
        as it was, a closed one, a package inside a package). The place the record is in now is always one. A record already
        made stays in the space it is kept in, when it sits in a tree of folders; a new one that has its owner (a "+" on a folder) goes
        only in it or inside it. ``f["_source"]``: the record a start form's work is about; ``f["makes"]``: the type it keeps there. Past
        ``PICK`` places the list is the first of them and the rest are found by typing their path. Read once: the places are
        indexed, and paths, owners and locks follow from memory. ``index``: a ``hub.places(me)`` shared by a caller that asks for
        several types, so that the places are read once for all of them."""
        from nova.places import is_folder_tree, moves_by_place
        hub = self.hub
        rt = hub.record_type((rec or {}).get("resourceType") or "")
        making = rt or hub.record_type(f.get("makes") or "")
        mine = rec if rec and rec.get("id") and rt is not None else None
        own = rt is not None and (is_folder_tree if mine else moves_by_place)(hub, rt) and f["path"] in (rt.owner["path"], rt.parent)
        top = None
        if own and rec:
            top = (hub.owner_chain(rec, rt) or [None])[-1] if rec.get("id") else hub.direct_owner(rec, rt)
        kinds = [t for t in hub.concrete(f["target"]) if hub.record_type(t) and self._may_read(me, t)]
        idx = (index or hub.places(me)).load(kinds)
        found = []
        for ref in list(idx.recs):  # a copy: reading a place's chain may index more of them
            if ref.split("/", 1)[0] not in kinds or not idx.reaches(ref):
                continue
            if top and ref != top and top not in idx.chain(ref):
                continue
            if ref not in refs and idx.problem(making, ref, source=f.get("_source") or None, rec=mine):
                continue
            found.append(ref)
        options = sorted(((ref, idx.label(ref)) for ref in found), key=lambda o: o[1].casefold())
        many = len(options) > PICK
        have = {v for v, _ in options}
        options = options[:PICK]
        for ref in refs:   # what it points at now is always one, even where it could not be put again
            if ref not in have and "/" in ref and idx.get(ref) is not None:
                options.insert(0, (ref, idx.label(ref) if idx.reaches(ref) else ref))
        names: dict[str, int] = {}
        for _, lbl in options:
            names[lbl] = names.get(lbl, 0) + 1
        return [(v, f"{lbl} · {v.split('/', 1)[1][-6:]}" if names[lbl] > 1 else lbl) for v, lbl in options], many

    def _place_by_path(self, f: dict, typed: str) -> str | None:
        """A place found by its path as the picker names it (Space › Folder › Title (KEY)), typed in the search box past the
        list's end; its address, or None when none or several are so called."""
        me = getattr(getattr(self, "_local", None), "me", None)
        if me is None:
            return None
        text = re.sub(r" · [0-9a-f]{6}$", "", typed).strip().casefold()
        idx = self.hub.places(me).load([t for t in self.hub.concrete(f["target"]) if self.hub.record_type(t)])
        hits = [r for r in idx.recs if r.split("/", 1)[0] in self.hub.concrete(f["target"]) and idx.reaches(r)
                and idx.label(r).casefold() == text]
        if len(hits) > 1:
            hits = [r for r in hits if typed.endswith(r.split("/", 1)[1][-6:])] or hits
        return hits[0] if len(hits) == 1 else None

    def _within_owner(self, f: dict, rec: dict | None) -> str | None:
        """For the parent field of a type that is owned and in a tree, on a form for a record not made yet that has its
        owner already (a "+" on a space or a folder): that owner's reference. Its parent is then the owner or a record
        inside the owner (never a record of another owner's tree). None when any of that does not hold."""
        rt = self.hub.record_type((rec or {}).get("resourceType") or "")
        if rt is None or rec.get("id") or not (rt.owner and rt.parent and not rt.part_of) or rt.parent != f["path"] \
                or rt.parent == rt.owner["field"]:
            return None
        return self.hub.direct_owner(rec, rt)

    def _is_moved_field(self, rt, f: dict) -> bool:
        """Whether ``f`` says where a record of ``rt`` is kept (its owner or its parent), for a type that is moved, not edited (``Hub.place``,
        with no new version): a form of a record already made leaves it out, and a save does not take it. Only a type a side tree
        draws (``Hub.side_tree_types``): its row there is what moves it. Any other keeps both on its form, its one way to move."""
        from nova.places import moves_by_place
        return bool(rt is not None and moves_by_place(self.hub, rt) and rt.id in self.hub.side_tree_types()
                    and f["path"] in (rt.owner["path"], (rt.field(rt.parent) or {}).get("path"), rt.parent))

    def _is_location(self, rt, f: dict) -> bool:
        """Whether ``f`` is where a record of ``rt`` is kept and a choice among places: its owner, when a type that may own it is
        a space, a kind of folder or a type that is itself owned (a task under a task), so that a path tells one from another.
        Not an owner that is no place (a visit's client), nor a part's, which is asked first."""
        if rt is None or not rt.owner or rt.part_of or f["path"] != rt.owner["path"] or f.get("same") or "*" in f["target"]:
            return False
        kinds, members = self.hub.concrete(f["target"]), self.hub.member_types()
        return not any(t in members for t in kinds) and any(
            t in self.hub.space_types() or ((k := self.hub.record_type(t)) is not None and (k.owner or k.is_a("Folder"))) for t in kinds)

    def _one_place(self, rt, rec: dict | None) -> bool:
        """Whether a record of ``rt`` has one place, which a form asks once, by its owner: the parent field says the same again
        (``places.moves_by_place``). One whose two fields were given apart keeps both, so that neither is changed unseen."""
        from nova.places import moves_by_place
        if rt is None or not moves_by_place(self.hub, rt):
            return False
        up = self.hub.parent_of(rt, rec) if rec else None
        return self._folder_tree(rt) or not up or up == self.hub.direct_owner(rec, rt)

    def _folder_tree(self, rt) -> bool:
        """Whether ``rt`` sits in a tree of folders (the core ``Folder`` base) that is one with its owners: owned, its parent
        field naming only kinds of folder, and the owner following the parent (``Hub.owner_follows_parent``: a
        document's "In folder" and "Kept in"). A record whose owner and whose parent are two different things is not in one."""
        from nova.places import is_folder_tree
        return is_folder_tree(self.hub, rt)

    def _home_root(self, f: dict, rec: dict | None) -> str | None:
        """For the fields that place a record already made in a tree of folders (``_folder_tree``: its owner and its
        parent): the root its owners end at (a space), whose records alone the field then offers. So a record
        is moved within the space it is kept in, never into another space's folder by its form (a private space's
        record is never put where another space's readers read it). None for any other field, a record not made yet
        (``_within_owner``) or one kept under nothing."""
        rt = self.hub.record_type((rec or {}).get("resourceType") or "")
        if rt is None or not rec.get("id") or not self._folder_tree(rt):
            return None
        names = {rt.owner.get("field"), rt.owner.get("path"), rt.parent, (rt.field(rt.parent) or {}).get("path")}
        if f.get("name") not in names and f.get("path") not in names:
            return None
        chain = self.hub.owner_chain(rec, rt)
        return chain[-1] if chain else None

    def _path_label(self, r: dict) -> str:
        """A record named by where it is kept: its owners' titles from the root down, then its own title and key
        (Space › Folder › Folder (DFOLD-3)), so two folders of one name in different places are told apart."""
        ups = [self.hub.title(o) for _, o in self.hub.owners_up(r) if o]
        return " › ".join([*reversed(ups), self.hub.labelled(r, key_last=True)])

    @staticmethod
    def _tail_last(label: str) -> str:
        """A place's path label (Space › Folder › Title (KEY)) as a select box shows it: what tells it apart first, the
        places above it after (Title (KEY), in Space › Folder). A narrow select box cuts the end of its text off, and a
        path begins with the root every choice shares; the full path stays as the option's ``title``."""
        *above, own = label.split(" › ")
        return f"{own}, in {' › '.join(above)}" if above else label

    def _with_scope(self, label: str, r: dict, sf: dict) -> str:
        """A record's label with the record it is of (``same``): Crate 1 (North site)."""
        ref = schema.ref_of(schema.first(r, sf["path"])) if sf["type"] == "reference" else None
        if not ref or "/" not in ref:
            return label
        t, _, rid = ref.partition("/")
        me = self.reader()
        there = self.hub.records.read(t, rid) if self.hub.record_type(t) and (me is None or self._told_of(me, ref)) else None
        return f"{label} ({self.hub.title(there)})" if there else label

    def _any_record_input(self, f, name: str, refs: list[str], me) -> str:
        """A reference to one record of any type (what an enquiry became): a search box suggesting the records the
        member reads, each as its title, its type and its key (or address). Saving finds the one picked, a key typed
        (CLI-3), an address (Type/id) or a name that only one record has."""
        def pick(r: dict) -> Choice:
            rt = self.hub.record_type(r["resourceType"])
            return Choice(self.ref_text(r, True), self.hub.labelled(r, seen=True, key_last=True), rt.label if rt else "")
        found = [r for r in self.hub.search_records(me, None, limit=PICK)
                 if r.get("resourceType") and r.get("id")]
        cur = ""
        if refs:
            rec = self._seen_by(me, refs[0])
            cur = self.ref_text(rec, True) if rec else refs[0]
            found = [r for r in found if f"{r['resourceType']}/{r['id']}" != refs[0]] + ([rec] if rec else [])
        cid, ids = self._control_id(name, True)
        ctl = picker(name, map(pick, found), cur, attrs=ids, find="/api/choices", hint="type a name or key", required=bool(f.get("required")))
        helps = ([f["help"]] if f.get("help") else []) + [
            "Type a name or key; recent records are suggested, and any record you read can be found."]
        return self._labelled(f, ctl, cid, helps)

    def _for_form(self, rec: dict | None, me: dict | None) -> dict | None:
        """The record as a form shows it, and reads back what is sent beside it: without what names a record this member may not open
        (``visibility.told``). Told once for all the fields of a form."""
        kept = getattr(self._local, "in_form", None)
        if kept is None or kept[0] is not rec or kept[1] != (me or {}).get("id"):
            self._local.in_form = kept = (rec, (me or {}).get("id"), visibility.told(self.hub, me, rec, self.reach_of(me)) if me else rec)
        return kept[2]

    def _input(self, f, rec, me, rt=None) -> str:
        """A form control for a field, filled from the record (none for a field of a class they may not write). In a
        type's preview (``_preview``) it is drawn whoever reads it, and offers no person and no record."""
        preview = f.get("_preview")
        rt = rt or (self.hub.record_type_for_reading(rec.get("resourceType") or "") if rec else None)
        if not preview and not visibility.may_field(self.hub, me, rt, f, write=True, where=rec if rec and rt else None):
            return ""
        name = f["path"].removesuffix(".*")
        held = lambda r: [v for v in schema.get(r, schema.locate(r, f["path"], f.get("with"))) if v not in (None, "", [], {})]   # noqa: E731
        vals = held(self._for_form(rec, me)) if rec else []
        if rec and not vals and held(rec):   # it names what they may not open: it stays unless they choose another (``visibility.put_back``)
            f = {**f, "required": False, "help": " ".join(filter(None, [f.get("help"), "It holds a record you may not open, which stays unless you choose another."]))}
        if f.get("required_unless") and rec:  # not required while the record is in the state that excuses it
            f = {**f, "required": schema.is_required(f, rec)}
        spec = {**f, "name": name}
        if f["type"] == "member" and rec and rec.get("resourceType") and (
                rt := self.hub.record_type(rec["resourceType"])) is not None:
            if f.get("form_default") != "me" and (team := self.hub.scope_to_name_in(rt, rec)):  # the people its scope lists are those it may name
                spec["_team_of"] = team   # (a stamp field, who raised it, is not given work, so no team limits it)
            if limits.in_use(self.hub):
                spec["_opens"] = rec
        if f["type"] == "table":
            return self._table_grid(self.picture_places(f, rec, me), vals[0] if vals else [], me)
        people = f["type"] == "list" and bool(f.get("people"))  # people and groups, by id: picked by name
        if preview and (f["type"] in ("member", "reference") or people):
            return self._preview_pick(f, name)
        if preview and f["type"] == "attachment":
            return self._file_box(f, name, [f["help"]] if f.get("help") else [])
        if f["type"] == "reference":
            # a list field (list = true) holds its references as one list; a path through a list (x.*) one each
            refs = [schema.ref_of(x) for v in vals for x in (v if isinstance(v, list) else [v]) if schema.ref_of(x)]
            multi = f["path"].endswith(".*") or bool(f.get("list"))
            if all(t == "*" for t in f["target"]) and not multi:
                return self._any_record_input(f, name, refs, me)
            if all(t == "*" for t in f["target"]):  # any records, several: their addresses are typed
                req = " required" if f.get("required") else ""
                cid, ids = self._control_id(name, True)
                ctl = (f'<input name="{e(name)}"{ids} value="{e(", ".join(refs))}" autocomplete="off" '
                       f'spellcheck="false" placeholder="Type/id"{req}>')
                helps = ([f["help"]] if f.get("help") else []) + [
                    "Its address, Type/id, as its page's address ends" + (": several, separated by commas." if multi
                                                                          else ".")]
                return self._labelled(f, ctl, cid, helps)
            options, many = self._ref_options(f, refs, me, rec)
            own = self.hub.record_type((rec or {}).get("resourceType", ""))
            if own and rec.get("id") and (own.parent == f["path"] or any(self.hub.is_a(own.id, t) for t in f["target"])):
                # a record is never its own parent, nor the one that replaces it (a reference to its own kind)
                options = [(v, lbl) for v, lbl in options if v != f"{own.id}/{rec['id']}"]
                if own.parent == f["path"]:   # nor under what is under it
                    below = self._sits_below(own, f"{own.id}/{rec['id']}")
                    options = [(v, lbl) for v, lbl in options if v in refs or v not in below]
            if many and not multi:  # too many to list: type a name; the store is searched when the form is saved
                cur = refs[0] if refs else ""
                tag = lambda v, l: f"{l} · {v.split('/', 1)[1]}"  # a name and its id: two people may share a name
                cid, ids = self._control_id(name, True)
                # one limited to a place, to the records of the same scope or to where it may sit is not looked for among all the rest
                limited = f.get("same") or self._is_place_field(f) or (own and own.parent == f["path"]) or (
                    rec and (self._within_owner(f, rec) or self._home_root(f, rec)))
                find = "" if limited else self._find_for(f)
                ctl = picker(name, [Choice(tag(v, l), l) for v, l in options], tag(cur, dict(options).get(cur, cur)) if cur else "", attrs=ids,
                             find=find, typed=True, hint="type a name or number", required=bool(f.get("required")))
                helps = ([f["help"]] if f.get("help") else []) + [
                    "Type a name; the closest few are suggested, and any record can be found."]
                return self._labelled(f, ctl, cid, helps)
            if multi and len(options) <= self.CHIPS and options:  # a few to choose several of: chips to tick
                return self._option_cards({**f, "name": name}, options, refs, multi=True)
            where = self._is_place_field(f) or bool(rec and (self._within_owner(f, rec) or self._home_root(f, rec)))
            cid, ids = self._control_id(name, bool(f.get("help")))
            ctl = (self._sent(name) if multi else "") + picker(
                name, self._refs_to_choose(options, where), refs, attrs=ids, several=multi, size=4, required=bool(f.get("required")))
            return self._labelled(f, ctl, cid, [f["help"]] if f.get("help") else [])
        val = vals[0] if vals else None
        if self._as_json(f, val):  # structured values are edited as JSON, never as Python's repr
            txt = json.dumps(val, indent=1, ensure_ascii=False, default=decimals.jsonable) if val not in (None, "", [], {}) else ""
            req = " required" if f.get("required") else ""
            cid, ids = self._control_id(name, True)
            ctl = (f'<textarea class="mono" name="{e(name)}"{ids} rows="{min(12, txt.count(chr(10)) + 2)}" '
                   f'spellcheck="false"{req}>{e(txt)}</textarea>')
            return self._labelled(f, ctl, cid, ["JSON"] + ([f["help"]] if f.get("help") else []))
        if f["type"] == "datetime" and isinstance(val, str):
            if "T" in val:
                val = val[:16]  # what a datetime-local input shows; seconds and zone are kept unless changed
            elif val:  # a date-only value: a date input, so saving does not blank it
                spec = {**spec, "type": "date"}
        if f["type"] == "member" and isinstance(val, str):
            val = val.removeprefix("member:")
        if f["type"] == "boolean" and not f.get("required"):  # not ticked is not "no": unknown stays unknown
            cur = "" if val is None else ("true" if val else "false")
            opts = "".join(f'<option value="{v}"{" selected" if v == cur else ""}>{lbl}</option>'
                           for v, lbl in (("", e(f.get("empty") or "Not set")), ("true", "Yes"), ("false", "No")))
            cid, ids = self._control_id(name, bool(f.get("help")))
            return self._labelled(f, f'<select name="{e(name)}"{ids}>{opts}</select>', cid,
                                  [f["help"]] if f.get("help") else [])
        choices = [{"value": c.value, "label": c.words, "about": c.line} for c in self.choices_of(f)] if f["type"] == "choice" else None
        if people:
            choices = [{"value": c.value, "label": c.words, "about": c.line} for c in self.people_to_choose(self.member_choices({}))] \
                + [{"value": r["id"], "label": f"{r['name']} (group)", "about": r.get("description") or ""} for r in self.hub.roles()]
        if choices is not None and f.get("choices_from") and val not in (None, "") and \
                str(val) not in [str(c["value"]) for c in choices]:  # one the list no longer gives: kept as it is
            choices.append({"value": val, "label": str(val)})
        if preview and f["type"] == "markdown":  # a plain box: the editor the script makes of one is not kept off by ``disabled``
            spec = {**spec, "type": "text", "help": " · ".join(h for h in (f.get("help"), "Formatted text") if h)}
        elif f["type"] == "markdown":  # the editor starts from the text as its reader sees it, and offers the titles
            rt = self.hub.record_type((rec or {}).get("resourceType", "")) if rec else None
            spec["_start"] = self.markdown_html(str(val or ""), rec if rt else None, me)
            if rt:
                spec["_type"] = rt.id
                if rec.get("id"):
                    spec["_ref"] = f"{rec['resourceType']}/{rec['id']}"  # the @ list asks who may be mentioned on this record
            if rt and self._may_read(me, rt.id):
                spec["_titles"] = sorted({self.hub.title(r) for r in self.hub.records.search(rt.id, limit=300, **self.hub._reach_arg(me, [rt.id]))})
        return self._field(spec, choices, val)

    def _new_files(self, rt, me, rec: dict | None = None, preview: bool = False) -> list[dict]:
        """The attachment fields a new record's form takes a file for: shown, at a path a form writes, not a
        workflow's, of a class the member may write (a type's ``preview`` has them all), and on its create screen when it
        has one (``CatalogMixin.screen_for``; ``rec``: ``_kept_in``)."""
        screen = self.hub.screen_for(rt, "create", rec)
        named = set(screen.fields) if screen is not None else None
        hidden = set() if preview else {f["name"] for f in visibility.hidden_fields(self.hub, me, rt, write=True, where=rec)}
        return [f for f in rt.fields if f["type"] == "attachment" and SIMPLE.fullmatch(f["path"])
                and f.get("show", True) is not False and schema.written_by(rt, f) == "anyone" and f["name"] not in hidden
                and (named is None or f["name"] in named)]

    def _file_box(self, f, name: str, helps: list[str]) -> str:
        """An attachment field's file box, in its label."""
        cid, ids = self._control_id(name, bool(helps))
        req = " required" if f.get("required") else ""
        return self._labelled(f, f'<input type="file" name="{e(name)}"{ids}{req} data-max-bytes="{self.hub.MAX_FILE}">', cid, helps)

    def _new_files_html(self, rt, me, kept: dict | None, rec: dict | None = None) -> str:
        """A file box for each of them; a form shown again after a refusal asks for its files again (a browser
        never fills a file box in). A single office field also offers a blank file to start from: one drop-down of the
        blank kinds on offer (``_blanks_for``) and "Attach a completed file", which shows the file box; the first
        blank kind is the choice unless the form was refused with another."""
        out = []
        for f in self._new_files(rt, me, rec):
            name = f["path"].removesuffix(".*")
            helps = ([f["help"]] if f.get("help") else []) + [f"at most {self.hub.MAX_FILE // (1024 * 1024)} MB"] + (
                ["choose the file again"] if (kept or {}).get("_files") else [])
            blanks = [] if f["path"].endswith(".*") else self._blanks_for(f)
            if not blanks:
                out.append(self._file_box(f, name, helps))
                continue
            cid, ids = self._control_id(name, True)
            chosen = ((kept or {}).get("_blank") or {}).get(name, blanks[0][0])
            words = hooks.blank_kinds(self.hub.pack)
            opts = "".join(f'<option value="{e(k)}"{" selected" if k == chosen else ""}>Blank {e(words.get(k, (lbl, lbl))[1])} (.{e(k)})</option>'
                           for k, lbl in blanks)
            opts += f'<option value="{ATTACH}"{" selected" if chosen == ATTACH else ""}>Attach a completed file</option>'
            out.append(
                f'<div class="field" data-attach><label>{self._label_words(f)}<select name="_blank_{e(name)}" data-attach-choice>'
                f'{opts}</select></label>'
                f'<div data-attach-box{"" if chosen == ATTACH else " hidden"}><label>Completed file'
                f'<input type="file" name="{e(name)}"{ids} data-max-bytes="{self.hub.MAX_FILE}"></label></div>'
                f'<small id="{cid}-help" class="help">{" · ".join(e(h) for h in helps)}</small></div>')
        return "".join(out)

    def _blanks_for(self, f: dict) -> list[tuple[str, str]]:
        """The blank files a field may be started from now, as (extension, label): none where nothing edits office files here
        (``EDITING``, nova/hooks.py)."""
        return hooks.ask(hooks.editing(self.hub.pack), "offered", [], self, f, kind=list)

    def _graph_panels(self, me, rt, rec, ref: str) -> str:
        """For each graph (``graph``; fields sharing the same words are one, as a lot's parts and what it was split
        from), where it leads from this record at every level, both ways: down (what it points at, and what those
        point at), shown when it goes deeper than the record's own fields; up (everything that leads here). A row's
        other values (how many, which positions) go beside each record, and the field it came by when the graph has
        several. Past ``TRACE_ROWS`` the rest are counted, and the trace export has them all."""
        out = []
        held = {ref: self.hub.face_of(me, rec)}
        for g in rt.graph_groups:
            by_rel = {f["rel"]: f for f in g["fields"]}
            for way in ("down", "up"):
                got = self.hub.graph_reach(me, ref, g["rels"], way)
                rows, hidden, more = got["rows"], got["hidden"], got["more"]
                if way == "down" and not more and not any(d > 1 for d, *_ in rows):
                    continue  # one level: the record's own fields show it already
                if not rows and not hidden:
                    continue
                for _, r, x, _, _ in rows:
                    held[r] = x
                items = []
                for d, r, x, via, rel in rows:
                    f = by_rel.get(rel) or g["fields"][0]
                    holder, target = (held.get(via), r) if way == "down" else (x, via)
                    words = [f["label"]] if len(g["fields"]) > 1 and not f.get("table") else []
                    if f.get("table") and holder:
                        words += schema.row_words(rt, f, holder, target)
                    items.append(f'<li style="--depth:{d - 1}">{self.record_link(r)}'
                                 + (f' <span class="muted">{e(" · ".join(words))}</span>' if words else "") + "</li>")
                notes = []
                if more:
                    href = (f"{self.record_href(ref)}/trace?graph={urllib.parse.quote(g['fields'][0]['path'])}"
                            f"&amp;way={way}")
                    notes.append(f"And more: the first {len(rows)} are shown. <a href=\"{href}\">Download the whole "
                                 f"trace</a> (CSV).")
                if hidden:
                    notes.append("And some you may not see.")
                note = "".join(f"<p class='muted'>{n}</p>" for n in notes)
                out.append(f"<section class='section graph'><h2>{e(g[way])}</h2>"
                           + (f"<ul class='tree'>{''.join(items)}</ul>" if items else "") + note + "</section>")
        return "".join(out)

    def _kept_in(self, rt, place) -> dict:
        """A new record of ``rt`` as far as its create screen asks about it (``CatalogMixin.screen_for``): what it is to be kept in, the
        reference ``place``, or nothing yet."""
        new = {"resourceType": rt.id}
        ok = rt.owner and isinstance(place, str) and place.partition("/")[0] in self.hub.concrete(rt.owner["target"])
        return schema.put(new, rt.owner["path"], {"reference": place}) if ok else new

    def _sent_for(self, rt, form: dict) -> dict:
        """``_kept_in`` for a create form that was sent: what it was opened for (``_in``), whichever place was chosen on it since, for its
        fields are the ones that were shown. A post without it says where the record goes, and no more."""
        return self._kept_in(rt, form["_in"] if "_in" in form else form.get(rt.owner["path"]) if rt.owner else "")

    def _form_place(self, me, rt, seed: dict | None, kept: dict | None) -> str:
        """What the record a create form is for is to be kept in, as the form was opened, by reference, or "". One shown again after a
        refusal is the same form. A place the reader may not open is not said."""
        place = (kept.get("_in") or "") if kept and "_in" in kept else self.hub.direct_owner(seed, rt) or ""
        try:
            return place if place and self.hub.read_record(me, place) else ""
        except HubError:
            return ""

    def _on_screen(self, rt, op: str, rec: dict | None = None) -> list[dict] | None:
        """The tabs of a record's screen for ``op`` (``CatalogMixin.screen_for``), each with the editable fields it shows (None: no
        screen)."""
        editable = {f["name"]: f for f in self._editable(rt)}
        screen = self.hub.screen_for(rt, op, rec)
        tabs = screen.tabs if screen is not None else None
        # (a record specification says its types and all about each in one list, so its form is not cut into tabs)
        if tabs is None and op in ("create", "edit") and rt.id != specifications.RECORDS:  # one built from its fields (``nova/defaults.py``)
            tabs = defaults.screen(self.hub, rt, self._named_first(rt))
        if tabs is None:
            return None
        out = []
        for t in tabs:
            mine = schema.tab_of(t, [n for n in t["fields"] if n in editable])
            out.append({**mine, "fields": [editable[n] for n in mine["fields"]]})
        return out

    def _asked_inputs(self, asked: dict[str, dict], tabs: list[dict], rec: dict, me: dict, key: str) -> str:
        """The controls of what a move, or work as it ends, asks of the record itself: its screens' ``tabs`` (labels and field names),
        then, under them, whatever else of ``asked`` (name to field) no screen shows."""
        draw = lambda f: self._input(f, rec, me)  # noqa: E731
        on = {n for t in tabs for n in t["fields"]}
        shown = [{**t, "fields": [asked[n] for n in t["fields"] if n in asked]} for t in tabs]
        return self._tabbed(shown, draw, key) + "".join(draw(f) for n, f in asked.items() if n not in on)

    ON_SCREEN = "record:"   # what a dialog for work that asks a screen of the record names its controls with: the work has fields of its own

    def _work_screen(self, me: dict, run: dict, step, outcome: str, kept: dict, error=None) -> str:
        """The record's screens as whoever ends the work this way fills them in (``Engine.screen_view``), in their tabs, with what the
        record holds or what was ``kept`` from a form refused; "" when nothing is asked."""
        view = self.hub.engine.screen_view(me, run, step, outcome)
        if view is None:
            return ""
        rec = self.hub.read_record(me, run["record"], stored=True)
        rt = self.hub.type_for(self.hub.record_type(run["record"].split("/", 1)[0]), rec)
        asked = {f["name"]: {k: v for k, v in f.items() if k != "value"} for t in view["tabs"] for f in t["fields"]}
        typed, sent = rec, self._sent_on_screen(kept)
        if sent:
            typed = self._typed(rt, sent, before=rec, only=list(asked))
        inputs = self._mark_refused(rt, self._asked_inputs(
            asked, [{**t, "fields": [f["name"] for f in t["fields"]]} for t in view["tabs"]], typed, me, f"ask-{step.id}"), error)
        inputs = re.sub(r'(?<=\s)(name|data-grid)="', rf'\1="{self.ON_SCREEN}', inputs)
        version = str((rec.get("meta") or {}).get("versionId", ""))
        return self._req_note(inputs) + inputs + f'<input type="hidden" name="_record_version" value="{e(version)}">'

    def _sent_on_screen(self, form: dict) -> dict:
        return {k[len(self.ON_SCREEN):]: v for k, v in form.items() if k.startswith(self.ON_SCREEN)}

    def _screen_values(self, me: dict, item: dict, outcome: str, form: dict) -> dict | None:
        """What a dialog sent for the record's screens (``_work_screen``), by the names of its fields: those changed. None when the
        work ended this way asks none."""
        eng = self.hub.engine
        run, _, step = eng.step_of(item)
        view = eng.screen_view(me, run, step, outcome)
        if view is None:
            return None
        rec = self.hub.read_record(me, run["record"], stored=True)
        rt = self.hub.type_for(self.hub.record_type(run["record"].split("/", 1)[0]), rec)
        return self._changed_values(rt, self._sent_on_screen(form), rec, [f["name"] for t in view["tabs"] for f in t["fields"]])

    def _to_keep(self, me: dict, item: dict, form: dict) -> dict:
        """What a shown screen's form holds that the record it was drawn from does not, entry for entry as it was sent, whether or not it
        would be taken: a field left alone is not kept, so opened again it shows what the record holds then."""
        view = self.hub.engine.screen_view(me, run := self.hub.engine.run(item["run_id"]), self.hub.engine.step_of(item)[2])
        if view is None:
            return {}
        rec, sent = self.hub.read_record(me, run["record"], stored=True), self._sent_on_screen(form)
        rt = self.hub.type_for(self.hub.record_type(run["record"].split("/", 1)[0]), rec)
        drawn = str(form.get("_record_version") or "")
        if drawn.isdigit() and drawn != str((rec.get("meta") or {}).get("versionId", "")):
            row = self.hub.db.record_versions.get(f'{run["record"]}@{int(drawn)}')
            rec = self.hub.redact(me, row["data"]) if row else rec
        out = {}
        for f in (f for tab in view["tabs"] for f in tab["fields"]):
            key = f["path"].removesuffix(".*")
            entries = {k: v for k, v in sent.items() if k == key or k.startswith(key + ".")}
            try:
                same = not self._changed_values(rt, sent, rec, [f["name"]])
            except Invalid:   # not a value its field takes, yet: theirs to finish
                same = False
            if entries and not same:
                out.update({self.ON_SCREEN + k: v for k, v in entries.items()})
        return out

    def _changed_values(self, rt, form: dict, rec: dict, asked: list[str]) -> dict:
        """The fields of ``asked`` a form changed, by name."""
        changes = self._from_form(rt, form, partial=True, before=rec, only=asked)
        merged = {**rec, **changes}
        return {n: schema.first(merged, f["path"]) for n in asked if (f := rt.field(n)) and f["path"].split(".")[0] in changes}

    def _advanced_off_screen(self, rt, op: str, rec: dict | None = None) -> list[dict]:
        screen = self.hub.screen_for(rt, op, rec)
        shown = set(screen.fields) if screen is not None else set()
        return [f for f in self._editable(rt) if f.get("advanced") and f["name"] not in shown]

    def _tabbed(self, tabs: list[dict], draw, key: str, extra: str = "") -> str:
        """Tabs drawn as labelled groups, with links between them when there are several (no script needed).
        ``extra``: html that ends the first part (the form's file boxes: they belong with its first page, before Next).
        With no ``key`` they are groups one under the other, with no links and no ids (a type's preview, of which a page
        may show several)."""
        tabs = [t for t in tabs if t["fields"]]
        if not tabs:
            return extra

        def body(t):   # a form is in order: a place says nothing on it, a width does
            return side_by_side(t, [(f["name"], draw(f)) for f in t["fields"]]) if t.get("widths") else "".join(draw(f) for f in t["fields"])
        if len(tabs) == 1 and not tabs[0]["label"]:
            return body(tabs[0]) + extra
        if not key:
            return "".join(f'<fieldset class="tabpanel"><legend>{e(t["label"] or "Details")}</legend>'
                           f'{body(t)}{extra if n == 0 else ""}</fieldset>'
                           for n, t in enumerate(tabs))
        ids = [f"{key}-{i}" for i in range(len(tabs))]
        nav = ('<nav class="tabs form-tabs" aria-label="Parts of the form">' + "".join(
            f'<a href="#{i}">{e(t["label"] or "Details")}</a>' for i, t in zip(ids, tabs)) + "</nav>") \
            if len(tabs) > 1 else ""
        return nav + "".join(f'<fieldset id="{i}" class="tabpanel"><legend>{e(t["label"] or "Details")}</legend>'
                             f'{body(t)}{extra if n == 0 else ""}</fieldset>'
                             for n, (i, t) in enumerate(zip(ids, tabs)))

    @staticmethod
    def _mark_refused(rt, inputs: str, error) -> str:
        """A refused form's controls with each field its refusal names marked ``aria-invalid`` (red, and the part of a form
        in tabs that holds it opens). A reason names a field by its label at its start ("Amount: must be a number",
        "Title is required"), as the form shows the label."""
        if error is None or not inputs:
            return inputs
        reasons = [str(error)] + [str(p) for p in (getattr(error, "problems", None) or [])]
        named: set[str] = set()
        for r in reasons:   # the field whose label opens the reason (the longest, so "Title page" is not "Title")
            hits = [f for f in rt.fields if f.get("label") and re.match(re.escape(str(f["label"]).casefold()) + r"\b", r.casefold())]
            if hits:
                longest = max(len(str(f["label"])) for f in hits)
                named |= {f["path"] for f in hits if len(str(f["label"])) == longest}
        for path in named:
            name = re.escape(e(path))
            inputs = re.sub(rf'<(input|select|textarea)\b(?=[^>]*\bname="{name}(?:\.[^"]*)?")(?![^>]*\baria-invalid)',
                            r'<\1 aria-invalid="true"', inputs)
        return inputs

    def _inputs(self, rt, rec, me, op: str = "edit", skip=(), files: str = "", draw=None, place: str = "") -> str:
        """The form's controls: the record's screen for ``op`` (create, edit) in its tabs, or, with no screen, every
        field with the pack's ``advanced`` ones (whole structures, as JSON) folded away below. ``skip``: names of
        fields the form does not offer (a part's owner, set already). ``files``: the file boxes, which end the form's
        first part (before Next). ``draw``: how a field is drawn in place of ``_form_input``, in a type's preview, where the
        tabs are groups one under the other. ``place``: what a new record is to be kept in, whose space may give it a screen of its own."""
        tabs = self._on_screen(rt, op, rec if op == "edit" else None if draw else self._kept_in(rt, place))
        rec = {"resourceType": rt.id, **rec} if rec else rec  # (a new record's seed names its type: its scope's team)
        if skip:
            tabs = [{**t, "fields": [f for f in t["fields"] if f["name"] not in skip]} for t in tabs] \
                if tabs is not None else None
            rt = _Without(rt, skip)
        key = "" if draw else f"{op}-{rt.id.lower()}"
        draw = draw or (lambda f: self._form_input(rt, f, rec, me))
        if tabs is not None:
            out = self._tabbed(tabs, draw, key, files)
            if op == "edit":  # the whole values (as JSON) stay in reach below the screen, as without one
                adv = "".join(draw(f) for f in self._advanced_off_screen(rt, op, rec))
                if adv:
                    out += f'<details class="advanced"><summary>All values, as JSON</summary>{adv}</details>'
            return out
        plain = "".join(draw(f) for f in self._named_first(rt) if not f.get("advanced"))
        adv = "".join(draw(f) for f in self._editable(rt) if f.get("advanced"))
        if adv:
            plain += (f'<details class="advanced"><summary>All values, as JSON</summary><p class="muted">Only for what '
                      f'the fields above do not cover (a second phone, an old address).</p>{adv}</details>')
        return plain + files

    def _space_inputs(self, me, rt, seed, skip, more: str, refused: bool) -> str:
        """The form that makes a space, where it takes a name and one pick: what has to be said, and the rest under "More", which is open
        on a form that was refused."""
        seed = {"resourceType": rt.id, **(seed or {})}
        picked = {f["path"] for k, f in specifications.fields_of(rt).items() if k in specifications.REPLACED} if specifications.split(self.hub) else set()
        fields = [f for f in self._named_first(rt) if f["name"] not in skip and f["path"] not in picked]   # (the two come with the pick)
        first = "".join(self._form_input(rt, f, seed, me) for f in fields if f.get("required"))
        rest = "".join(self._form_input(rt, f, seed, me) for f in fields if not f.get("required")) + more
        return first + (f'<details class="advanced space-more"{" open" if refused else ""}><summary>More</summary>{rest}</details>' if rest else "")

    def _named_first(self, rt) -> list[dict]:
        """The fields of a form no screen arranges: what the record is called, then where it is kept, then the rest in the type's
        order (a type under another says its own fields first, so what it is called would come after them)."""
        base = schema.bases().get(rt.base or "")
        named = set(re.findall(r"\{(\w+)", rt.title or (base.title if base is not None else "") or ""))
        records = written_for.LINK if rt.id in specifications.KINDS else None   # a specification's comes right after its name
        return sorted(self._editable(rt), key=lambda f: 0 if f["name"] in named else 1 if f["name"] == records else 2 if self._is_location(rt, f) else 3)

    def _form_input(self, rt, f, rec, me) -> str:
        """``_input`` for a field of the form of the type ``rt``. Where a record's owner and its parent are one place
        (``_one_place``: a tree of folders, a task under a task) it is one choice, its Location (the owner field: a space, a folder
        or a record in it, each by its path); the parent field says the same thing again and is not asked, the record's owner
        and parent following each other (``Hub.owner_follows_parent``)."""
        if rt.parent and f["path"] == rt.field(rt.parent)["path"] != (rt.owner or {}).get("path") and self._one_place(rt, rec):
            return ""
        if (rec or {}).get("id") and self._is_moved_field(rt, f):
            return ""   # a record already made is moved, not edited: dragging it, "Move to…" or ``Hub.place`` (no new version)
        if (rec or {}).get("id") and specifications.settled(self.hub, rt, f, rec):
            return ""   # nor is who may do what in a space there is
        if rt.owner and f["path"] == rt.owner["path"] and not (rec or {}).get("resourceType"):
            f = {**f, "makes": rt.id}   # a form that has no record yet: the type its place is for, which not every space takes
        if self._is_location(rt, f):
            f = {**f, "_place": True}
        elif f["type"] == "reference" and f["path"] not in ((rt.owner or {}).get("path"), rt.parent):
            f = {**f, "_plain": True}   # a link to a folder or template, not where this record is kept: a plain reference
        return self.space_pick(me, rt, f, rec) or self.specification_input(rt, f, rec, me) or self._input(f, rec, me, rt)

    @staticmethod
    def _as_json(f, val) -> bool:
        return f["type"] in ("object", "json") or (f["type"] == "list" and isinstance(val, list)
                                                   and any(isinstance(x, (dict, list)) for x in val))

    def _coerce(self, f, raw):
        """A form value as the field's type; None clears it."""
        if f["type"] == "reference":
            vals = raw if isinstance(raw, list) else [raw]
            if all(t == "*" for t in f["target"]) and (f["path"].endswith(".*") or f.get("list")):  # typed, several
                vals = [x for v in vals if v for x in re.split(r"[,\s]+", str(v)) if x]
            vals = list(dict.fromkeys(self._resolve_ref(f, v) for v in vals if v))
            if f["path"].endswith(".*") or f.get("list"):
                return vals
            return vals[-1] if vals else None
        if f.get("list") and f["type"] not in ("list", "table", "object", "json"):
            # a list of members, choices or values: every one sent (ticked, picked, or a line each), not the last
            sent = [x.strip() for v in (raw if isinstance(raw, list) else [raw]) if v not in (None, "")
                    for x in str(v).splitlines() if x.strip()]
            one = {**f, "list": False}
            return list(dict.fromkeys(v for v in (self._coerce(one, x) for x in sent) if v not in (None, "")))
        if f["type"] == "list" and f.get("people"):  # every one picked, or a line each
            sent = [x.strip() for v in (raw if isinstance(raw, list) else [raw]) for x in str(v or "").splitlines()]
            return list(dict.fromkeys(x for x in sent if x)) or None
        raw = raw[-1] if isinstance(raw, list) else raw  # a checked box sends "false" then "true"
        if raw in (None, ""):
            return None
        if f["type"] == "number":
            try:
                n = float(raw)
            except ValueError:
                raise Invalid(f"{f['label']}: {raw!r} is not a number") from None
            return int(n) if n.is_integer() else n
        if f["type"] == "decimal":
            try:
                return decimals.to_decimal(raw, f["scale"])
            except ValueError as exc:
                raise Invalid(f"{f['label']}: {exc}") from None
        if f["type"] == "boolean":
            return raw == "true"
        text = str(raw).strip()
        if f["type"] in ("object", "json") or (f["type"] == "list" and text.startswith("[")):
            try:
                val = json.loads(text)
            except ValueError as exc:
                raise Invalid(f"{f['label']}: this is not valid JSON ({exc.msg}, line {exc.lineno})") from None
            if f["type"] == "list" and not isinstance(val, list):
                raise Invalid(f"{f['label']}: a list, in [ ]")
            if f["type"] == "object" and not isinstance(val, dict):
                raise Invalid(f"{f['label']}: an object, in {{ }}")
            return val
        if f["type"] == "list":
            return [x.strip() for x in text.splitlines() if x.strip()]
        return raw

    def _from_form(self, rt, form: dict, *, partial: bool, before: dict | None = None, op: str | None = None,
                   only: list[str] | None = None, lenient: bool = False) -> dict:
        """The values a form sent, for the fields it showed: the screen for ``op``, or ``only`` these names.
        ``lenient``: a value that is not of its field's type is left out, not refused (to show a refused form again)."""
        def coerce(f, raw):
            try:
                return True, self._coerce(f, raw)
            except Invalid:
                if not lenient:
                    raise
                return False, None
        data = {}
        fields = self._editable(rt, moves=only is not None)  # ``only``: a move's screen, which gives what it decides
        screen = self.hub.screen_for(rt, op, before or self._sent_for(rt, form)) if only is None and op is not None else None
        if screen is not None:
            only = screen.fields
            if op == "edit":
                only += [f["name"] for f in self._advanced_off_screen(rt, op, before)]
        if only is not None:
            fields = [f for f in fields if f["name"] in only]
        if before is not None and before.get("id"):   # where a record is kept is changed by a move, not by a save
            fields = [f for f in fields if not self._is_moved_field(rt, f)]
        before = self._for_form(before, self.reader())   # what the form showed
        # whole values first, then the plain values inside them, so a field for name.0.family edits the name
        fields = [f for f in fields if not NESTED.fullmatch(f["path"])] + [f for f in fields if NESTED.fullmatch(f["path"])]
        for f in fields:
            key = f["path"].removesuffix(".*")
            if NESTED.fullmatch(f["path"]):
                if key not in form:
                    continue
                ok, val = coerce(f, form.get(key, []))
                if not ok:
                    continue
                top = key.split(".", 1)[0]
                current = {top: data[top]} if top in data else (before or {})
                where = schema.locate(current, key, f.get("with"))
                old = schema.first(before or {}, schema.locate(before or {}, key, f.get("with")))
                if f["type"] == "reference":  # one inside a list or object (participant.0.actor): sent as Type/id
                    if val == schema.ref_of(old):
                        continue
                    if isinstance(old, dict) and val:  # kept in the shape the record holds it in, display dropped
                        val = {**{k: v for k, v in old.items() if k != "display"}, "reference": val}
                if f["type"] == "datetime" and isinstance(old, str) and isinstance(val, str) and old.startswith(val):
                    continue  # the input shows minutes; an unchanged value keeps its seconds and zone
                if val == old or (val in (None, "") and old in (None, "")):
                    continue
                rest = where.split(".", 1)[1]
                data[top] = schema.set_in(current.get(top), rest.split("."), val, f.get("with"))
                continue
            if key not in form and not (f["type"] == "reference" and f["path"].endswith(".*") and partial):
                continue
            if f["type"] == "table":
                try:
                    val = self._rows_from_form(f, form, (before or {}).get(key))
                except Invalid:
                    if not lenient:
                        raise
                    continue
                if before is not None and self._same_rows(val, before.get(key)):
                    continue
                data[key] = val or None
                continue
            ok, val = coerce(f, form.get(key, []))
            if not ok:
                continue
            if before is not None:
                old = before.get(key)
                if f["type"] == "datetime" and isinstance(old, str) and isinstance(val, str) and old.startswith(val):
                    continue  # the input shows minutes; an unchanged value keeps its seconds and zone
                if f["type"] == "reference" and old is not None:  # the form sends Type/id; the record holds {reference}
                    old = [schema.ref_of(x) for x in old] if isinstance(old, list) else schema.ref_of(old)
                if val == old or (val in (None, []) and old in (None, "", [], {})):
                    continue  # unchanged: leave it as it is
            data[key] = val
        if not partial:
            data = {k: v for k, v in data.items() if v is not None}
        return data

    # ------------------------------------------------------------------------------------------ lists
    def page_record_types(self, req):
        me, hub = req["me"], self.hub
        rows: list[str] = []
        novas = {*hub.fixed_types()} - {SETUP_TYPE}   # they are on Setup's own page, which is listed
        rts = {t: rt for t, rt in hub.record_types().items() if t not in novas}
        under: dict[str | None, list[str]] = {}  # each type under the nearest of the hub's types above it
        for t, rt in rts.items():
            up = next((a for a in rt.ancestors if a in rts and a not in schema.bases()), None)
            under.setdefault(up, []).append(t)

        def walk(t: str, depth: int) -> None:
            rt = rts[t]
            if not self._may_read(me, t) or rt.part_of:  # a part is reached through its owner (and so are its kinds)
                return
            n = hub.count_records(me, t)  # what its list shows (its kinds' records too), by the same reach
            kinds = ' <span class="muted">(each is one of the types under it)</span>' if rt.abstract else ""
            rows.append(f'<tr><td>{"&emsp;" * depth}{"↳ " if depth else ""}<a href="/records/{e(t)}">{e(rt.plural)}</a>'
                        f'{kinds}</td><td>{e(rt.summary)}</td><td>{n}</td></tr>')
            for c in sorted(under.get(t, []), key=lambda c: (rts[c].order, c)):
                walk(c, depth + 1)
        for t in sorted(under.get(None, []), key=lambda t: (rts[t].order, t)):
            walk(t, 0)
        body = ('<div class="tablewrap"><table><tr><th>Records</th><th>What they are</th>'
                '<th>Count</th></tr>' + "".join(rows) + "</table></div>") if rows else (
            "<p class='muted'>You may not read any record types.</p>")
        from .server import SHOWN
        q = req["query"].get("q", "").strip()  # the top bar's search, where the organization names no subject to search
        if q:
            found = hub.find_listed(me, q)  # a key opens its record: ENG-12
            if found:
                raise self._redirect(self._key_href(found))
            hits = hub.search_records(me, None, text=q, limit=SHOWN + 1)
            hub.note_list(me, hits[:SHOWN], how="search", what="records", text=q)
            lines = "".join(f'<li>{self.record_link(f"{r["resourceType"]}/{r["id"]}")}'
                            f' <span class="muted">{e(getattr(hub.record_type(r["resourceType"]), "label", ""))}</span></li>'
                            for r in hits[:SHOWN])
            body = (f'<h2>Matching &ldquo;{e(q)}&rdquo;</h2>'
                    + (f"<ul>{lines}</ul>" if lines else "<p class='muted'>Nothing matches. Check the spelling, or search by "
                       "another detail.</p>")
                    + (f"<p class='muted'>The {SHOWN} most recently changed are shown.</p>" if len(hits) > SHOWN else "")
                    + body)
        return self.layout(req, "Records", body)

    def page_records(self, req, rtype, refused=None):
        """The list of a type's records. ``refused``: why what was just sent from this page was not taken."""
        me, hub = req["me"], self.hub
        if rtype == SETUP_TYPE and hub.setup_type() is not None:  # there is one
            raise self._redirect(f"/records/{SETUP_REF}")
        if hub.definition_types().get(rtype) == setup_flow.KIND:  # one here too: how what is in Setup comes into force
            raise self._redirect(setup_flow_pages.PAGE)
        rt = hub.record_type(rtype)
        people = is_member_type(rt)
        if hub.accounts_only(rtype):  # members with no records of their own: the team
            raise self._redirect("/team")
        if people and (kind := req["query"].get("f.kind")) in hub.member_kind_types():   # each kind has a list of its own
            raise self._redirect(self._list_href(hub.member_kind_types()[kind], {k: v for k, v in req["query"].items() if k != "f.kind"}))
        if not rt:
            raise Invalid(f"there is no record type {rtype}")
        if not hub.may_read(me, rtype):
            raise Denied(f"{me['name']} may not read {schema.mid_sentence(rt.plural)}")
        q = req["query"].get("q", "").lower()
        from .server import SHOWN
        linked = req["query"].get("linked", "")
        if "add" in req["query"]:  # the filter form: a filter added to the address, which then says it plainly
            carry = {k: v for k, v in req["query"].items() if k not in ("add", "value") and not k.startswith("value.")}
            added = req["query"]["add"]  # what was typed, else what was picked from the field's own list
            said = (req["query"].get("value", "").strip() or req["query"].get(f"value.{added}", "").strip()) if added else ""
            if said:
                carry[f"f.{added}"] = said
            raise self._redirect(self._list_href(rtype, carry))
        lst = listing.parse(hub, me, rt, req["query"])
        if lst.active and not hasattr(hub.records, "reindex"):  # a store that cannot filter in its database
            lst = listing.Listing(problems=["This organization keeps its records elsewhere, so a list cannot be filtered "
                                            "or sorted here."])
        place, kept = self._listed_in(me, rt, req["query"].get("in"))   # ?in=<space>: what is kept there, at any depth (a line of the left panel)
        # what is in Setup is read by its name, and has more beside it than its records (``setup_lists.py``)
        in_setup, beside = hub.found_in_setup(f"{rtype}/"), None if linked or place else self.beside(me, rtype, refused)
        by_name = in_setup and rtype not in hub.types_in_no_space() and hasattr(hub.records, "reindex")   # (the rest keep their order)
        named_first = listing.parse(hub, me, rt, {"sort": "name"}).order if by_name else None
        listed = {"match": {"$and": [lst.match, kept]} if lst.match and kept else kept or lst.match, "order": lst.order or named_first}
        outline = None   # a space type's list is its spaces as a folded tree, unless searched, filtered or asked as a list
        navdata = None   # a tree type's page is its record page's layout: the navigator, and the content pane empty
        if not (q or lst.active or linked or place or req["query"].get("as") == "list"):
            navdata = hub.navigator(me, rtype, req["query"].get("at") or None)   # ?at=Type/id: the tree open to that record
            if not navdata:
                outline = hub.outline(me, rtype)
        # a booked thing (a visit): in time order, and Today, the day's in the order they come
        timed = bool(rt.date and "start" in (rt.base_map or {}))
        today = timed and req["query"].get("when") == "today"
        if outline is not None or navdata:
            recs, more = [], False
        elif linked:  # every one linked to a record ("Show all" under its links): the record's page shows 50
            recs, more = self._linked_records(me, rtype, rt, linked), False
        elif today:
            day = hub.engine.now().date().isoformat()
            recs = [r for r in keep.framed_all(hub, me, hub.search_records(me, rtype, limit=None, text=q or None, **listed))
                    if schema.record_date(rt, r)[:10] == day]
            if not lst.order:
                recs.sort(key=lambda r: schema.record_date(rt, r))
            more = False
        else:
            # a search of a tree of kinds (a space's pages) takes in every kind of page the member may read, as the tree does
            tree = schema.tree_base(rt) if q and not lst.active else None
            recs = keep.framed_all(hub, me, hub.search_records(me, tree.id if tree else rtype, limit=SHOWN + 1,
                                                               text=q or None, **listed))  # without what they may not read
            more, recs = len(recs) > SHOWN, hub.without_patterns(recs[:SHOWN])  # what a pattern package holds is its own: not listed
            if timed and not lst.order:
                recs.sort(key=lambda r: schema.record_date(rt, r), reverse=True)
        hub.note_list(me, recs, how="search" if q else "list", what=f"records:{rtype}", text=q or None)
        if navdata:
            return self._tree_page(req, rt, navdata)
        if outline is not None:
            return self._outline_page(req, rt, outline)
        if not (recs or q or lst.active or linked or place or req["query"].get("as") == "list") and (first := hub.spaces_first(me, rtype)):
            return self.layout(req, rt.plural, f'<div class="tree-empty">{empty_tree(self, me, first)}</div>', crumbs=[("/records", "Records"), (None, rt.plural)])
        # Nova writes the records of these: one is made in its definition's editor, or on the Team's form
        novas = rtype in hub.fixed_types() or in_setup and rtype in hub.types_of_who_works_here()
        may_create = not novas and self._may_create(me, rtype) and not self.is_subject_type(rtype) and not rt.part_of
        made_here = self.setup_new(me, rtype, "btn primary") if novas else ""
        if rtype == hub.view_type() and not place:   # begun in its editor; who makes none for the organization is asked for a space
            may_create = False
            made_here = '<a class="btn primary" href="/define/views/new">New view</a>' if hub.view_change_refusal(me, None, "create") is None or hub.spaces_to_edit(me) else ""
        said_q = req["query"].get("q", "").strip()  # what was searched for: an empty result then says nothing matches it
        table = self.list_table(me, rt, recs, more=beside.columns if beside else ()) if recs else (
            f"<p class='muted'>No {e(self._lower(rt.plural))} "
            + (f"match '{e(said_q)}'. Check the spelling, or search by another word." if said_q else
               "match. Clear a filter to see more." if lst.chips else
               "yet. Use Create to add the first." if may_create else
               f"yet. Use {re.sub('<[^>]+>', '', made_here)} to add the first." if made_here else "yet.") + "</p>")
        if req["query"].get("parent"):  # the old way to add under a record: its create form now has its own page
            raise self._redirect(f"/records/{rtype}/new?parent={urllib.parse.quote(req['query']['parent'])}")
        there = f"?{schema.OWNER_FIELD}={urllib.parse.quote(place['resourceType'] + '/' + place['id'])}" if place and self._owned_in(rt, place) else ""
        create = f'<a class="btn primary" href="/records/{e(rtype)}/new{e(there)}" data-modal>Create</a>' if may_create else made_here
        if rt.part_of:
            ol = self._owner_label(rt)
            table = (f'<div class="flash info"><p>Each {e(self._lower(rt.label))} is part of {e(a_an(ol))}: open one '
                     f'from its {e(ol)}, and add one there.</p></div>' + table)
        search = (f'<form class="inline"><input name="q" value="{e(q)}" placeholder="Search {e(self._lower(rt.plural))}" aria-label="Search {e(self._lower(rt.plural))}">'
                  + (f'<input type="hidden" name="when" value="today">' if today else "")
                  + (f'<input type="hidden" name="in" value="{e(req["query"]["in"])}">' if place else "")
                  + "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in lst.query().items())
                  + f'<button class="secondary">Search</button></form>')
        if not linked:
            search += self._filter_bar(me, rtype, rt, lst, req["query"])
        if timed and not linked:  # all of them, latest first, or today's in the order they come
            qq = f"&q={urllib.parse.quote(q)}" if q else ""
            qq += "".join(f"&{urllib.parse.quote(k)}={urllib.parse.quote(v)}" for k, v in lst.query().items())
            search += (f'<nav class="filters when" aria-label="Which ones">'
                       f'<a class="btn {"secondary" if today else "selected"}" href="/records/{e(rtype)}{"?q=" + e(urllib.parse.quote(q)) if q else ""}"'
                       f'{"" if today else " aria-current=page"}>All, latest first</a>'
                       f'<a class="btn {"selected" if today else "secondary"}" href="/records/{e(rtype)}?when=today{e(qq)}"'
                       f'{" aria-current=page" if today else ""}>Today</a></nav>')
        note = (f"<p class='muted'>The {f'first {SHOWN}, by name,' if named_first and not lst.order else f'{SHOWN} most recently changed'} are shown: search to find any "
                "other.</p>" if more else "")
        if today and not recs:
            table = f"<p class='muted'>No {e(self._lower(rt.plural))} today.</p>"
        qs = f"?q={urllib.parse.quote(q)}" if q else ""
        export = (f'<a class="btn secondary" href="/records/{e(rtype)}/export{e(qs)}" data-modal>Export</a>'
                  if (recs or hub.is_policy_owner(me)) and not place else "")   # (an export is of all of them)
        if not linked and not novas:
            at = f"{place['resourceType']}/{place['id']}" if place else ""
            if self._imports_into(me, rt, at) if at else self.may_import(me, rtype):
                export += (f'<a class="btn secondary" href="/records/{e(rtype)}/import'
                           f'{"?in=" + e(urllib.parse.quote(at, safe="")) if at else ""}" data-modal>Import</a>')

        if linked:
            owner = hub.short_title(self._seen(me, linked) or {})
            title = f"{rt.plural} linked to {owner}"
            back = f'<p><a href="{e(self.record_href(linked))}">Back to {e(owner)}</a></p>'
            return self.layout(req, title, back + table, crumbs=[("/records", "Records"), (f"/records/{rtype}", rt.plural),
                                                                 (self.record_href(linked), owner), (None, "Linked")],
                               subnav=self.navigator(me, rtype))
        export += "".join(f'<a class="btn secondary" href="{e(l["href"])}">{e(l["text"])}</a>'
                          for l in self.pack_page_links(me, list_of=rtype))   # a module's own page for this kind
        named = MEMBER_KINDS.get(kind_of_type(rt), rt.plural)
        first = (self.record_href(f"{place['resourceType']}/{place['id']}"), hub.title(place)) if place else ("/team", "Team") if people else ("/records", "Records")
        if beside:   # (what is searched or filtered for is the list alone)
            alone = bool(q or lst.chips)
            search, note = ("" if alone else beside.above) + search, note + ("" if alone else beside.below)
            export += beside.actions
        return self.layout(req, named, search + table + note, crumbs=[first, (None, named)], subnav=self.navigator(me, rtype),
                           actions=export + create)

    def _listed_in(self, me, rt, at: str | None) -> tuple[dict | None, dict | None]:
        """The place a list is of (``?in=<Type/id>``), as the reader may see it, and the condition that a record is kept there, right in it or
        further down in places they may open. A place that is not there, or not for them, is told as one that never was."""
        if not at:
            return None, None
        hub = self.hub
        ref, rec = hub.resolve_record(at)
        names = hub.places_under(me, [ref]) if rec is not None and rt.owner else frozenset()
        if names is None:
            raise Invalid("That place holds more places than can be listed at once: open one further down.")
        kept = listing.kept_in(hub, me, rt, names) if names else None
        if kept is None:
            raise NotFound(f"There is no such place that {schema.mid_sentence(rt.plural)} are kept in.")
        return hub.face_of(me, rec), kept

    def list_table(self, me, rt, recs: list[dict], columns=None, more=()) -> str:
        """Records as a table: their key, name, type (when they are of several) and status, then ``columns``
        (``nova.query.Column``; the fields a list of ``rt`` shows, when none are given). A type's list and what a query finds
        are drawn here. ``rt``: the type they are listed as, or None for records of any type. ``more``: columns after those, each the
        words over it and what it says of a record, as HTML (``setup_lists.Beside``)."""
        hub = self.hub
        rtype = rt.id if rt is not None else None
        apart, novas = {*hub.types_kept_apart()}, {*hub.fixed_types()}   # a person, a definition and a module are named by their names: no key is told
        if columns is None:  # a part: which record it is part of, first; the export has the same
            columns = querymod.columns_of(hub, me, rt)
        key = lambda r: "" if (r.get("resourceType") or rtype) in apart else (r.get("meta") or {}).get("key") or ""  # noqa: E731
        keyed = any(key(r) for r in recs)  # a store that keeps keys: a Key column
        # a type with kinds under it lists theirs too: a Type column says which
        kinds = rt is None or len(hub.family(rtype)) > 1 or any(r.get("resourceType") not in (None, rtype) for r in recs)

        def own(r):  # a kind of the tree is read by its own type: its states, its fields; the states are those the record has
            said = hub.record_type(r.get("resourceType") or rtype) or rt
            return hub.as_held(said, r if r.get("resourceType") else {**r, "resourceType": rtype}) if said is not None else None

        staged = rt.stages if rt is not None else any(own(r) is not None and own(r).stages for r in recs)
        stops = self.stop_lozenges(me, recs) if staged else {}  # a stop only a record's own run keeps, as its page says it

        def status(r):
            mine = own(r) or rt
            lc = mine.stages if rt is None or mine.states_by else rt.stages
            return stops.get(f"{r.get('resourceType') or rtype}/{r['id']}") or (
                self._state_loz(schema.first(r, lc["path"]), mine) if lc else "")

        ref_of = lambda r: f"{r.get('resourceType') or rtype}/{r['id']}"  # noqa: E731
        on = self.limits_on(me, [r if r.get("resourceType") else {**r, "resourceType": rtype} for r in recs])

        def cell(c, r):
            f = c.field_of(hub, r)
            return self._value_html(f, r) if f is not None and schema.shows(own(r), f, r) else ""

        def about(r):   # what a definition or a module is for, under its name
            said = r.get("about") if (r.get("resourceType") or rtype) in novas else None
            return f'<div class="muted small">{e(schema.clip(str(said), 160))}</div>' if said else ""
        rows = "".join(
            "<tr>" + (f'<td class="key">{e(key(r))}</td>' if keyed else "")
            + f'<td><a href="{e(self.record_href(ref_of(r)))}">{e(hub.title(r))}</a>{self.definition_mark(r.get("resourceType") or rtype, r["id"])}{self.unread_label(me, ref_of(r), r)}{self.lock_beside(on, ref_of(r))}{about(r)}</td>'
            + (f"<td>{e(own(r).label if own(r) else r.get('resourceType') or '')}</td>" if kinds else "")
            + (f"<td>{status(r)}</td>" if staged else "")
            + "".join(f"<td>{cell(c, r)}</td>" for c in columns) + "".join(f"<td>{says(r)}</td>" for _, says in more)
            + "</tr>" for r in recs)
        return (f'<div class="tablewrap"><table><tr>' + ("<th>Key</th>" if keyed else "")
                + f'<th>{e(rt.label if rt is not None else "Record")}</th>'
                + ("<th>Type</th>" if kinds else "") + ("<th>Status</th>" if staged else "")
                + "".join(f"<th>{e(w)}</th>" for w in (*(c.label for c in columns), *(w for w, _ in more))) + f"</tr>{rows}</table></div>")

    def _tree_page(self, req, rt, navdata: dict) -> str:
        """A tree type's page (``/records/<Type>``): the layout of a record of the tree, so opening one only fills the content
        pane. The navigator is the record page's (``navigator``, the tree of every top, folded), the content pane holds a
        quiet line, the way to the table (``?as=list``) and, for whoever may make one, "New <type>". With nothing in the tree the pane says so, and how the first comes (``empty_tree``)."""
        me = req["me"]
        rtype = rt.id
        make = (f'<a class="btn primary" href="/records/{e(rtype)}/new" data-modal>New {e(self._lower(rt.label))}</a>'
                if self._may_create(me, rtype) and not self.is_subject_type(rtype) and not rt.part_of
                else "")
        said = (f'<p class="muted tree-pick">Pick something in the tree.</p>'
                f'<p class="muted tree-pick-folded">Open Navigator to pick one.</p>')
        if not navdata["tops"]:   # nothing in it for this reader
            make, said = "", empty_tree(self, me, [rtype])
        body = (f'<div class="tree-empty">{said}'
                f'<p class="filters"><a class="muted" href="/records/{e(rtype)}?as=list">As a list</a>{make}</p></div>')
        return self.layout(req, rt.plural, body,   # the landing is titled (a record's page carries its own title instead)
                           crumbs=[("/records", "Records"), (None, rt.plural)], subnav=self.navigator(me, rtype, req["query"].get("at") or None, data=navdata))

    def _outline_page(self, req, rt, nodes: list[dict]) -> str:
        """A space type's page: its spaces as a folded tree (``outline.py``), each opening to what it holds. The button
        at the top makes a space, in the type's own words (New space), for whoever may (with no space yet it is
        in the page, under what one is for: ``empty_tree``). ``?at=Type/id`` opens the tree to a record and marks it."""
        me = req["me"]
        at = req["query"].get("at") or None
        make = (f'<a class="btn primary" href="/records/{e(rt.id)}/new" data-modal>New {e(self._lower(rt.label))}</a>'
                if nodes and self._may_create(me, rt.id) else "")
        as_list = (f'<a class="btn secondary" href="/records/{e(rt.id)}?as=list">As a list</a>')
        return self.layout(req, rt.plural, outline_html(self, me, nodes, rt.id, current=at),
                           crumbs=[("/records", "Records"), (None, rt.plural)], actions=as_list + make)

    # ---------------------------------------------------------------- a list's filters and sort, and saved filters
    @staticmethod
    def _list_href(rtype: str, query: dict) -> str:
        return f"/records/{rtype}" + (f"?{listing.encode(query)}" if query else "")

    def _filter_bar(self, me, rtype: str, rt, lst, query: dict) -> str:
        """The list's filters as chips (each clears alone, the rest staying in the address), what was left out and
        why, the form that adds a filter or a sort, and the one that keeps them under a name."""
        hub = self.hub
        # the address as it is used: what was left out is no longer in it, and the filters and sort are the list's own
        rest = {**{k: v for k, v in query.items() if k not in ("add", "value") and not k.startswith("value.")
                   and not listing.is_filter_key(k)},
                **lst.query()}
        out = []
        if lst.problems:
            out.append('<div class="flash warning" role="status"><ul>' + "".join(f"<li>{e(p)}</li>" for p in lst.problems)
                       + "</ul></div>")
        chips = []
        for c in lst.chips:
            gone = {k: v for k, v in rest.items() if k != c.key}
            chips.append(f'<a class="chip on{" bad" if c.unresolved else ""}" href="{e(self._list_href(rtype, gone))}" '
                         f'title="Clear this filter" '
                         f'aria-label="Clear the filter {e(c.field["label"])}: {e(c.words)}'
                         f'{" (no record found)" if c.unresolved else ""}">'
                         f'{e(c.field["label"])}: {e(c.words)} <span aria-hidden="true">×</span></a>')
        if lst.sort:
            f, desc = lst.sort
            gone = {k: v for k, v in rest.items() if k != "sort"}
            chips.append(f'<a class="chip on" href="{e(self._list_href(rtype, gone))}" title="Clear the sort" '
                         f'aria-label="Clear the sort by {e(f["label"])}">Sorted by {e(f["label"])}'
                         f'{" (high to low)" if desc else ""} <span aria-hidden="true">×</span></a>')
        if place := query.get("in"):   # (one the reader may open: the list is of what it holds)
            words = hub.title(hub.face_of(me, hub.resolve_record(place)[1]))
            chips.insert(0, f'<a class="chip on" href="{e(self._list_href(rtype, {k: v for k, v in rest.items() if k != "in"}))}" title="List them wherever they are kept" '
                            f'aria-label="In {e(words)}: list them wherever they are kept">In {e(words)} <span aria-hidden="true">×</span></a>')
        if chips:
            out.append('<nav class="filters" aria-label="Filters on this list">' + "".join(chips) + "</nav>")
        fields = listing.filterable(hub, me, rt)
        sorts = listing.sortable(hub, me, rt)
        if fields or sorts:
            hidden = "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in rest.items() if k != "sort")
            again = next((c for c in lst.chips if c.unresolved), None)  # a value that found nothing: the form has it to correct
            pick = "".join(f'<option value="{e(f["name"])}"{" selected" if again and again.field["name"] == f["name"] else ""}>'
                           f'{e(f["label"])}</option>' for f in fields)
            how = ("".join(f'<option value="{e(f["name"])}"{" selected" if lst.sort and lst.sort[0] is f and not lst.sort[1] else ""}>'
                           f'{e(f["label"])}, low to high</option>'
                           f'<option value="-{e(f["name"])}"{" selected" if lst.sort and lst.sort[0] is f and lst.sort[1] else ""}>'
                           f'{e(f["label"])}, high to low</option>' for f in sorts))
            picks = "".join(self._filter_pick(me, rt, f) for f in fields)  # a reference's records, a choice's options
            out.append(
                f'<details class="addfilter"{" open" if lst.problems else ""}><summary>Filter and sort</summary>'
                f'<form method="get" action="/records/{e(rtype)}" class="filters">{hidden}'
                + (f'<label>Filter by <select name="add" data-filter-field><option value="">(none)</option>{pick}</select></label>'
                   f'<label data-filter-text>is <input name="value" placeholder="open,review  !done  2026-01-01..  me  none  '
                   f'a name, key or code" aria-label="Value to filter by"'
                   f'{f" value={chr(34)}{e(again.text)}{chr(34)}" if again else ""}></label>{picks}' if fields else "")
                + (f'<label>Sort by <select name="sort"><option value="">(newest first)</option>{how}</select></label>'
                   if sorts else "")
                + '<button class="secondary">Apply</button></form></details>')
        if not any(k in rest for k in ("linked", "when", "at", "in")):  # what a query can say too
            asked = query_help.from_list(hub, me, rt, lst, str(rest.get("q") or ""))
            out.append(f'<p class="muted small"><a href="{e(self._query_href(asked))}">Open as a query</a></p>')
        if lst.active:
            out.append(
                f'<form method="post" action="/me/filters" class="filters"><input type="hidden" name="type" value="{e(rtype)}">'
                f'<input type="hidden" name="query" value="{e(listing.encode({**({"in": query["in"]} if query.get("in") else {}), **lst.query()}))}">'
                f'<label>Save this list as <input name="name" maxlength="{listing.MAX_NAME}" required '
                f'aria-label="Name of the saved filter"></label><button class="secondary">Save filter</button></form>')
        # those saved on this list of all there are; one saved in a space is under that space in the left panel
        mine = "".join(f'<a class="chip" href="{e(s["href"])}">{e(s["name"])}</a>' for s in listing.links(hub, me, rtype) if s["in"].partition("/")[0] not in hub.space_types())
        if mine:
            out.append(f'<nav class="filters" aria-label="Your saved filters of this list"><span class="lbl">Saved</span>{mine}</nav>')
        if listing.saved(hub, me["id"]):
            out.append('<p class="muted"><a href="/me/filters">Your saved filters</a></p>')
        return "".join(out)

    def _filter_pick(self, me, rt, f: dict) -> str:
        """The list a filter's value is picked from, for a field that has one: a reference's records (a name, and its
        key), a choice's or a state's options. Hidden until the filter's field is chosen (a box to type in stays for
        several values, ``!`` and the rest); none for a field with no list, or too many records to show."""
        from .. import views as viewmod
        opts: list[tuple[str, str]] = []
        rt = state_keys.viewed(self.hub, rt.id) if f["type"] == "choice" and not f.get("choices") and not rt.lifecycle else rt
        if f["type"] == "reference":
            options, many = self._ref_options(f, [], me)
            if many or not options or len(options) > 100:
                return ""
            for v, lbl in options:
                key = self.hub.key_of(v)
                opts.append((v, f"{lbl} ({key})" if key and key not in lbl else lbl))
        elif f["type"] == "choice" and (f.get("choices") or rt.lifecycle):
            state = bool(rt.lifecycle) and f["path"] == rt.lifecycle.get("path")
            words = state_keys.of(self.hub, me, rt).words() if state else {}
            opts = [(str(c), words.get(c) or rt.state_label(c) if state else self._choice_label(f, c))
                    for c in ((viewmod.list_states(self.hub, rt, me) if state else None) or f.get("choices") or [])]
            lc = rt.lifecycle or {}
            if state and lc.get("in_use") and lc.get("revising") and self.hub.may_write(me, rt.id):
                opts.append((listing.REVISING_WORDS[0], "Being revised"))  # the documents whose draft they are shown
        else:
            return ""
        name = f"value.{f['name']}"
        return (f'<label data-filter-pick="{e(f["name"])}" hidden>is <select name="{e(name)}" disabled '
                f'aria-label="{e(f["label"])} to filter by"><option value="">(choose)</option>'
                + "".join(f'<option value="{e(v)}">{e(lbl)}</option>' for v, lbl in opts) + '</select></label>')

    def page_saved_filters(self, req, error: str = "", done: str = ""):
        me, hub = req["me"], self.hub
        rows = listing.saved(hub, me["id"])
        err = f'<div class="error" role="alert">{e(error)}</div>' if error else ""
        ok = f'<div class="ok" role="status">{e(done)}</div>' if done else ""
        items = []
        for s in rows:
            rt = hub.record_type(s["type"])
            readable = rt is not None and self._may_read(me, rt.id)
            href = self._list_href(s["type"], dict(urllib.parse.parse_qsl(s["query"])))
            name = f'<a href="{e(href)}">{e(s["name"])}</a>' if readable else e(s["name"])
            what = e(rt.plural if rt else s["type"]) + ("" if readable else " (you may not read these now)")
            items.append(
                f'<li class="card"><b>{name}</b> <span class="muted">{what}</span>'
                f'<form method="post" action="/me/filters/{e(s["id"])}/rename" class="inline">'
                f'<input name="name" value="{e(s["name"])}" maxlength="{listing.MAX_NAME}" aria-label="New name">'
                f'<button class="secondary">Rename</button></form>'
                f'<form method="post" action="/me/filters/{e(s["id"])}/delete" class="inline">'
                f'<button class="secondary">Delete</button></form></li>')
        body = (f'{ok}{err}<p>Up to {listing.MAX_SAVED} lists you filtered and sorted, kept for you only: one of a '
                f'space is under that space in the left panel, any other on the list it was saved on. You have {len(rows)}. To keep one, filter a list and save it from there.</p>'
                + (f'<ul class="plain">{"".join(items)}</ul>' if items else '<p class="muted">None saved yet.</p>'))
        return self.layout(req, "Saved filters", body, crumbs=[("/records", "Records"), (None, "Saved filters")])

    def post_filter_save(self, req):
        from .server import Rendered
        f = self.form(req)
        rtype = str(f.get("type") or "")
        query = dict(urllib.parse.parse_qsl(str(f.get("query") or "")))
        try:
            self.hub.save_filter(req["me"], f.get("name", ""), rtype, query)
        except (Invalid, Denied, NotFound) as exc:
            raise Rendered(422 if isinstance(exc, Invalid) else 403, self.page_saved_filters(req, error=str(exc))) from None
        raise self._redirect(self._list_href(rtype, query))

    def post_filter_change(self, req, fid, verb):
        from .server import Rendered
        f = self.form(req)
        try:
            if verb == "rename":
                self.hub.rename_filter(req["me"], fid, f.get("name", ""))
            else:
                self.hub.delete_filter(req["me"], fid)
        except (Invalid, NotFound) as exc:
            raise Rendered(422, self.page_saved_filters(req, error=str(exc))) from None
        return self.page_saved_filters(req, done="Renamed." if verb == "rename" else "Deleted.")

    def _seen(self, me, ref: str, read=None) -> dict | None:
        """The record ``ref`` as the member may see it (``Hub.face_of``: its revision in force, where they are not shown its
        draft), or None: there is none, or they may not open it (``_told_of``: a page that names a record it reads says
        nothing of one that they may not)."""
        if me is not None and not self._told_of(me, ref):
            return None
        rec = self.hub.face_of(me, read(ref) if read else self.hub.records.read(*ref.split("/", 1)))
        return rec if rec and self.hub.reachable([rec]) else None

    def _linked_records(self, me, rtype, rt, ref) -> list[dict]:
        """Every record of ``rtype`` that points at ``ref`` and that the member may read, newest first."""
        hub = self.hub
        t, _, rid = ref.partition("/")
        if not rid or not hub.record_type(t):
            raise Invalid("say which record, as Type/id")
        if not hub.may_read(me, t):
            raise NotFound(f"there is no record {ref}")
        try:
            hub.read_record(me, ref)  # out of their reach is refused as opening it is
        except NotFound:
            raise NotFound(f"there is no record {ref}") from None
        out: dict = {}
        kin = set(hub.family(rtype))
        for x in hub.linked(me, ref):
            xt, _, xid = x["ref"].partition("/")
            if xt not in kin or xid in out:
                continue
            r = self._seen(me, f"{xt}/{xid}")
            if r:
                out[xid] = r
                hub.note_view(me, x["ref"], how=f"linked to {ref}")
        return sorted(out.values(), key=lambda r: schema.record_date(rt, r), reverse=True)

    def page_record_new(self, req, rtype, kept: dict | None = None, error: Exception | None = None):
        """A record type's create form, on its own: the Create dialog shows it over the page (``data-modal``), and
        without the script it is a page. A refusal shows it again, saying why, with what was typed kept."""
        me, hub = req["me"], self.hub
        rt = hub.record_type(rtype)
        if not rt or rtype in hub.member_types():
            raise Invalid(f"there is no record type {rtype}")
        why = schema.made_only_by_workflow(rt)
        if not (self._may_create(me, rtype) or why and hub.allowed(me, "create", ("type", rt.id))):   # (who else could is told what makes one)
            raise Denied(f"{me['name']} may not add {schema.mid_sentence(rt.plural)}")
        if rtype == permission_lines.TYPE:   # it starts as a copy of another, and is filled in on its page
            return self.page_permissions_new(req)
        lc = rt.lifecycle
        q = req["query"]
        kinds = self._kinds_here(me, rt, [t for t in hub.concrete([rtype]) if self._may_create(me, t)], q)
        if (rt.abstract or len(kinds) > 1 or kinds and rtype not in kinds) and kept is None and error is None and q.get("kind") != rtype:
            return self._kind_pick(req, rt, kinds)
        if why and not rt.abstract:  # a page never makes one: say who does
            one = a_an(self._lower(rt.label))
            raise Denied(f"{one[0].upper()}{one[1:]} is made by a workflow, not by hand: {why}")
        under = q.get("parent", "") or (kept or {}).get("_parent", "")
        picked = q.get("from") == "start" or bool((kept or {}).get("_from"))  # opened from the Create list: it has a way back
        seed = {k: v for k, v in (kept or {}).items() if k not in ("_parent", "_owner", "_files", "_from", "_in", "_limit", "_for_space")} or None
        if rt.parent and under.split("/", 1)[0] in hub.concrete(rt.field(rt.parent)["target"]):
            seed = {"resourceType": rtype, **(seed or {}), **schema.put({}, rt.parent, {"reference": under})}
        for f in rt.fields:  # a link named in the address (New visit, from a client's page): filled in
            got = q.get(f["name"]) or q.get(f["path"])
            if (f["type"] == "reference" and not f["path"].endswith(".*") and isinstance(got, str)
                    and got.split("/", 1)[0] in self.hub.concrete(f["target"]) and not (kept or {}).get(f["path"])):
                seed = schema.put({"resourceType": rtype, **(seed or {})}, f["path"], {"reference": got})
        if seed and rt.owner and rt.parent:  # a page made under a page starts owned by it (and the other way round)
            seed = hub.owner_follows_parent(rt, None, seed)
        err = f'<div class="flash error" role="alert">{self.refusal_html(error, doing="create")}</div>' if error else ""
        crumbs = [("/records", "Records"), (f"/records/{rtype}", rt.plural), (None, "Create")]
        skip, own, cancel = (), "", f"/records/{e(rtype)}"
        back = '<a class="btn subtle back" href="/start" data-modal>← Back</a>' if picked else ""  # else Cancel is the one way out
        own = '<input type="hidden" name="_from" value="start">' if picked else ""
        if rt.part_of:  # a part is added to its owner: which one, first
            of = self._owner_field(rt)
            typed = q.get(of["name"]) or q.get(of["path"]) or (kept or {}).get("_owner") or ""
            owner, problem = None, None
            if typed:
                try:
                    owner = self._resolve_ref(of, typed)
                    self.hub.read_record(me, owner)
                except (Invalid, Denied, HubError) as exc:
                    owner, problem = None, exc
            if owner is None:
                return self._owner_pick(req, rt, of, problem)
            o = self.hub.records.read(*owner.split("/", 1))
            seed = schema.put({"resourceType": rtype, **(seed or {})}, of["path"], {"reference": owner})
            skip = (of["name"],)
            href = self.record_href(owner)
            own = (f'<input type="hidden" name="{e(of["path"])}" value="{e(owner)}">'
                   f'<p class="part-of">Part of <a href="{e(href)}">{e(self.hub.short_title(o))}</a></p>')
            cancel, back = e(href), ""
            crumbs = [(href, self.hub.short_title(o)), (f"{href}#part-{rtype}", rt.plural), (None, "Add")]
        seed = self._seed_from_links(me, rt, seed, kept)
        seed, like = self._seed_like(me, rt, seed, kept, q)
        seed = self._seed_defaults(me, rt, seed, kept, q)
        seed = self.draft_seed(me, rt, seed, kept, q)
        seed = self.specification_seed(me, rt, seed, kept, q)
        seed = self.draft_over(me, rt, seed, q)
        start = f' It starts as <b>{e(schema.mid_sentence(rt.state_label(lc["initial"])))}</b>.' if lc and lc.get("initial") else ""
        start += f" It starts with the specifications of <b>{e(like)}</b>." if like else ""
        place = self._form_place(me, rt, seed, kept)
        own += f'<input type="hidden" name="_in" value="{e(place)}">' if rt.owner else ""
        own += self.draft_mark(me, rtype, q, kept)
        own += self.copy_link(me) if rtype == specifications.SPACE else ""
        files = self._new_files_html(rt, me, kept, self._kept_in(rt, place))
        limit = self.limit_at_start(me, rt, (kept or {}).get("_limit"))
        enc = ' enctype="multipart/form-data"' if files else ""
        if rt.space and (specifications.SPACE in specifications.fields_of(rt) or specifications.through_permissions(specifications.fields_of(rt))) \
                and self.hub.screen_for(rt, "create", None) is None:
            inputs, limit = self._space_inputs(me, rt, seed, skip, files + limit, error is not None), ""
        else:
            inputs = self._inputs(rt, seed, me, "create", skip=skip, files=files, place=place)
        inputs = self._mark_refused(rt, inputs, error)
        verb = "Add" if rt.part_of else "Create"
        body = (f'<div data-modal-body>{err}<form method="post" action="/records/{e(rtype)}"{enc} class="card stack" '
                f'id="new">{own}<p class="muted">{e(rt.summary)}{start}</p>'
                f'{self._req_note(inputs)}{inputs}{limit}'
                f'<div class="filters"><button class="primary">{verb}</button>'
                f'<a class="btn secondary" href="{cancel}" data-modal-close>Cancel</a>{back}</div></form></div>')
        return self.layout(req, f"{verb} {a_an(self._lower(rt.label))}", body, crumbs=crumbs)

    def _seed_like(self, me, rt, seed: dict | None, kept: dict | None, q: dict) -> tuple[dict | None, str]:
        """A space made like another one (``?like=<its reference>``, from that one's menu): the form starts with the specifications that one is
        set up by, as far as each still counts, and with nothing else of it. Also what the other is called; nothing for one the reader may
        not open."""
        got = q.get("like")
        if kept is not None or not isinstance(got, str) or got.partition("/")[0] not in self.hub.space_types():
            return seed, ""
        try:
            other = self.hub.read_record(me, got)
        except (Invalid, Denied, HubError):
            return seed, ""
        took, theirs = False, self.hub.record_type(got.partition("/")[0])
        for kind, f in specifications.fields_of(rt).items():
            ref = specifications.named(theirs, other, kind)
            if ref and specifications.says(self.hub, ref) and visibility.may_field(self.hub, me, rt, f, write=True):
                seed, took = schema.put({"resourceType": rt.id, **(seed or {})}, f["path"], {"reference": ref}), True
        return seed, self.hub.title(other) if took else ""

    def like_link(self, me, rt, ref: str) -> str:
        """On a space's page: another space that works like it, for whoever may make one."""
        if not specifications.fields_of(rt) or not self._may_create(me, rt.id):
            return ""
        return f'<a href="/records/{e(rt.id)}/new?kind={e(rt.id)}&amp;like={e(urllib.parse.quote(ref, safe=""))}" data-modal>New {e(self._lower(rt.label))} like this one…</a>'

    def _seed_defaults(self, me, rt, seed: dict | None, kept: dict | None, q: dict) -> dict | None:
        """What a field says its new record's form starts with (``default``): "today", the organization's today, in a date
        field; "me", whoever is making the record when a person, in a member field; true or false in a yes-or-no field; one of its
        choices in a choice field. Not on a form shown again after a
        refusal (what was typed, or left empty, stays), not over a value the address or a link already gave, and not
        for a field the member may not write."""
        if kept is not None:
            return seed
        for name, ref in specifications.standards(self.hub, rt).items():   # a space starts with Nova's own: kept, or another is picked
            if schema.first(seed or {}, path := rt.field(name)["path"]) in (None, "") and not q.get(name) \
                    and visibility.may_field(self.hub, me, rt, rt.field(name), write=True) and specifications.says(self.hub, ref["reference"]):
                seed = schema.put({"resourceType": rt.id, **(seed or {})}, path, ref)
        for f in rt.fields:
            want = f.get("form_default")
            path = f["path"]
            if (want is None or not SIMPLE.fullmatch(path) or schema.first(seed or {}, path) not in (None, "")
                    or q.get(f["name"]) or not visibility.may_field(self.hub, me, rt, f, write=True)):
                continue
            if want == "today":
                val = self.hub.engine.now().date().isoformat()
                if f["type"] == "datetime":
                    val = self.hub.engine.now().isoformat(timespec="minutes")
            elif want == "me" and me.get("kind") == "person":
                val = me["id"]
            elif isinstance(want, bool) and f["type"] == "boolean":
                val = want
            elif isinstance(want, str) and f["type"] == "choice" and want in f["choices"]:
                val = want
            else:
                continue
            seed = schema.put({"resourceType": rt.id, **(seed or {})}, path, val)
        return seed

    def _seed_from_links(self, me, rt, seed: dict | None, kept: dict | None) -> dict | None:
        """What a new record's links already say, filled in: a link left empty (the note's client) takes what a record
        it already links to (its visit) holds in the field of the same name, when that is a record the field takes.
        Only what the member may read; nothing typed is replaced."""
        # its author (a link with rel = "author" to the organization's members): whoever is writing it, when a person
        members = self.hub.member_types()
        for f in rt.fields:
            if (f["type"] != "reference" or f.get("rel") != "author" or me.get("kind") != "person"
                    or (kept or {}).get(f["path"])):
                continue
            kinds = [t for t in self.hub.concrete(f["target"]) if t in members]
            path = f["path"].removesuffix(".*")
            if not kinds or (seed and schema.first(seed, path)) or not SIMPLE.fullmatch(path):
                continue
            mine = {"reference": self.hub.member_ref_of(me) if set(kinds) & set(self.hub.types_of_members()) else f"{kinds[0]}/{me['id']}"}
            seed = schema.put({"resourceType": rt.id, **(seed or {})}, path,
                              [mine] if f["path"].endswith(".*") else mine)
        if not seed:
            return seed
        refs = [f for f in rt.fields if f["type"] == "reference" and not f["path"].endswith(".*")]
        linked = [schema.ref_of(schema.first(seed, f["path"])) or "" for f in refs]  # held plainly or as {reference}
        for f in refs:
            if schema.first(seed, f["path"]) or (kept or {}).get(f["path"]):
                continue
            for ref in linked:
                if "/" not in ref:
                    continue
                try:
                    other = self.hub.read_record(me, ref)
                except HubError:
                    continue
                got = schema.ref_of(schema.first(other, f["path"]))
                if isinstance(got, str) and got.split("/", 1)[0] in self.hub.concrete(f["target"]):
                    seed = schema.put(seed, f["path"], {"reference": got})
                    break
        return seed

    def _kinds_here(self, me, rt, kinds: list[str], q: dict) -> list[str]:
        """Of ``kinds``, those the reader may make in the place the address names, where it takes them; all of them where it names none, or
        one they may not open (which the form then says nothing of)."""
        path = rt.owner and rt.owner["path"]
        at = next((got for f in rt.fields if f["path"] == path and (got := q.get(f["name"]) or q.get(path))), None)
        if not isinstance(at, str) or not self._form_place(me, rt, None, {"_in": at}):
            return kinds
        places = self.hub.places(me)
        return [t for t in kinds if (k := self.hub.record_type(t)).owner and self._may_create(me, t, self._kept_in(k, at)) and not places.problem(k, at)]

    def _kind_pick(self, req, rt, kinds: list[str]) -> str:
        """Creating a record of a type with kinds under it: which kind first, each opening its own form in the same
        dialog (what the address named, a parent or a link, goes with it). An abstract type's records are each one
        of its kinds."""
        hub, q = self.hub, req["query"]

        def li(t):
            k = hub.record_type(t)
            qs = urllib.parse.urlencode({**{a: b for a, b in q.items() if isinstance(b, str)}, "kind": t})
            return (f'<li><a href="/records/{e(t)}/new?{e(qs)}" data-modal><b>{e(k.label)}</b>{mark(hub.origin("type", t))}'
                    f'<span class="muted">{e(k.summary)}</span></a></li>')
        verb = "Add" if rt.part_of else "Create"
        body = (f'<div data-modal-body><p class="muted">Which type of {e(self._lower(rt.label))}?</p>'
                + (f'<ul class="pick" id="kinds">{"".join(li(t) for t in kinds)}</ul>' if kinds else
                   f"<p class='muted'>There is no type of {e(self._lower(rt.label))} you may add.</p>")
                + f'<div class="filters"><a class="btn secondary" href="/records/{e(rt.id)}" data-modal-close>Cancel'
                  f'</a></div></div>')
        return self.layout(req, f"{verb} {a_an(self._lower(rt.label))}", body,
                           crumbs=[("/records", "Records"), (f"/records/{rt.id}", rt.plural), (None, verb)])

    def _owner_pick(self, req, rt, of, problem=None) -> str:
        """Adding a part with no owner named: which one, found as a reference picker finds it, then the form."""
        me, ol = req["me"], self._owner_label(rt)
        ctl = self._input({**of, "label": f"Which {ol}?", "help": "", "required": True}, None, me)
        err = f'<div class="flash error" role="alert"><p>{e(str(problem))}</p></div>' if problem else ""
        body = (f'<div data-modal-body>{err}<form method="get" action="/records/{e(rt.id)}/new" class="card stack" '
                f'id="owner-pick"><p class="muted">Each {e(self._lower(rt.label))} is part of {e(a_an(ol))}. '
                f'Choose the {e(ol)} first; the form opens next.</p>{ctl}<div class="filters">'
                f'<button class="primary">Next</button><a class="btn secondary" href="/records/{e(rt.id)}" '
                f'data-modal-close>Cancel</a></div>'
                f'</form></div>')
        return self.layout(req, f"Add {a_an(self._lower(rt.label))}", body,
                           crumbs=[("/records", "Records"), (f"/records/{rt.id}", rt.plural), (None, "Add")])

    def _start_types(self, me):
        """What the member may add by hand from Start, one ``(id, type, whether it is a shortcut)`` at a time: the organization's
        shortcuts first, then every other type in the organization's order that the person has a list of
        (``SidebarTypes``: not a drawing, which is made for its picture). Not a type only a workflow makes (``made_by``), a part, a
        subject, an abstract type or a member type: ``Hub.may_create``."""
        hub, short = self.hub, self.shortcuts(me)
        for t in short:
            rt = hub.record_type(t)  # read once
            if rt is not None and not rt.part_of and self._may_create(me, t):
                yield t, rt, True
        members, side = hub.member_types(), SidebarTypes(self, me)
        for t, rt in sorted(hub.record_types().items(), key=lambda kv: (kv[1].order, kv[0])):
            if t not in short and t not in members and not rt.abstract and not self.is_subject_type(t) and not rt.part_of \
                    and self._may_create(me, t) and side.listed(t):
                yield t, rt, False

    def _can_create_any(self, me) -> bool:
        """Whether there is any type the member may add by hand from Start (``_start_types``), stopping at the first."""
        return next(self._start_types(me), None) is not None

    def _create_pick(self, me) -> str:
        """What the member may add, the organization's shortcuts first; each opens its create screen in the dialog."""
        found = list(self._start_types(me))

        def li(t, rt):
            return (f'<li><a href="/records/{e(t)}/new?from=start" data-modal><b>{e(rt.label)}</b>{mark(self.hub.origin("type", t))}'
                    f'<span class="muted">{e(rt.summary)}</span></a></li>')
        short, rest = ([(t, rt) for t, rt, first in found if first is one] for one in (True, False))
        return ((f'<ul class="pick">{"".join(li(t, rt) for t, rt in short)}</ul>' if short else "")
                + (f'<details{" open" if not short else ""}><summary>Everything else</summary><ul class="pick">'
                   f'{"".join(li(t, rt) for t, rt in rest)}</ul></details>' if rest else ""))

    def page_create(self, req):
        """Create: the same choice as Start work (a record type, then its create screen in the same dialog)."""
        return self.page_start(req)

    def _may_write(self, me, rtype) -> bool:
        try:
            return bool(self.hub.may_write(me, rtype))
        except (Denied, Invalid):
            return False

    def _may_create(self, me, rtype, at=None) -> bool:
        """Whether a page offers this member New (Create, Add) for the type: ``Hub.may_create``. ``at``: under this record."""
        try:
            return self.hub.may_create(me, rtype, at)
        except (Denied, Invalid):
            return False

    def shortcuts(self, me) -> list[str]:
        """The record types the organization works in most, as the pack and the modules installed name them
        (``shortcuts`` in pack.json or module.json): what Start offers first. Only those the member may read."""
        out = []
        for t in self._shortcut_entries():
            rt = None if t.startswith("start:") else self.hub.record_type(t)  # read once: it may change between reads
            if rt is not None and not rt.part_of and self._may_read(me, t):
                out.append(t)
        return out

    def quick_starts(self, me) -> list:
        """Workflows the pack or a module puts on the top bar (``shortcuts = ["start:<workflow>"]``), that this
        member may start: each a button that opens its start form."""
        out = []
        for t in self._shortcut_entries():
            if t.startswith("start:"):
                try:
                    wf = self.hub.workflow(t[6:])[0]
                except HubError:
                    continue
                if self.hub.can(me, "starter", f"workflow:{wf.id}"):
                    out.append(wf)
        return out

    def _shortcut_entries(self) -> list[str]:
        out: list[str] = []
        local = (self.hub.db.get_setting("organization_local", {}) or {}).get("shortcuts")
        for p in (self.hub.pack.all_parts() if self.hub.pack else []):
            # the organization's own shortcuts as its policy owners last set them, else as its pack says; modules add theirs
            own = local if (local is not None and p is self.hub.pack) else p.organization.get("shortcuts", [])
            for t in own or []:
                if isinstance(t, str) and t not in out:
                    out.append(t)
        return out

    def _merge_edit(self, me, ref: str, form: dict, changes: dict, before: dict, base) -> tuple[dict, dict]:
        """An edit saved from an older version of the record than it is now: what only the other person changed
        stays theirs, what only this person changed is saved, what both changed (to different values) must be chosen
        (``_pick_<field>``: ``theirs`` or ``mine``). Returns the changes to save and what was found: ``conflicts``
        (the fields to choose), ``theirs`` (fields only they changed), ``who``, ``at``, ``said`` and ``now``."""
        now = str((before.get("meta") or {}).get("versionId", ""))
        if not base or str(base) == now:
            return changes, {}
        rows = self.hub.record_history(me, ref)
        old = next((r["data"] for r in rows if str(r["version"]) == str(base)), None)
        if old is None:
            return changes, {}  # the version it started from is unknown: the hub refuses it, as it always has
        before, old = (visibility.told(self.hub, me, r) for r in (before, old))   # as the forms showed them
        empty = lambda v: v in (None, "", [], {})
        same = lambda a, b: a == b or (empty(a) and empty(b))
        skip = ("resourceType", "id", "meta")
        out, theirs, conflicts = {}, [], []
        # a choice is of the card the person was shown: if the record was saved again since, what they chose may not be
        # what they would choose now, so the choices are not honoured and the card is shown again
        picked = any(form.get(f"_pick_{k}") in ("theirs", "mine") for k in changes)
        shown = str(form.get("_version") or "") == now
        for k, v in changes.items():
            theirs_moved = not same(before.get(k), old.get(k))
            mine_moved = not same(v, old.get(k))
            if not theirs_moved or same(before.get(k), v):
                out[k] = v
            elif not mine_moved:
                theirs.append(k)
            elif shown and form.get(f"_pick_{k}") == "theirs":
                theirs.append(k)
            elif shown and form.get(f"_pick_{k}") == "mine":
                out[k] = v
            else:
                conflicts.append(k)
        last = rows[0] if rows else {}
        who = (self.hub.member(last["actor"]) or {}).get("name") if last.get("actor") and self.hub.db.members.exists(
            {"_id": last["actor"]}) else None
        who = who or "Someone"
        rt = self.hub.record_type(ref.split("/", 1)[0])
        label = lambda k: next((x["label"] for x in rt.fields if x["path"].split(".")[0] == k), k)
        said = (f"{who} changed {', '.join(label(k).lower() for k in conflicts)} while you were editing it. "
                f"Choose, for each, whose to keep, then save." if conflicts else "")
        if conflicts and picked and not shown:
            said += " It was saved again since you were shown the choices, so they are asked again."
        return out, {"conflicts": conflicts, "theirs": theirs, "who": who, "at": last.get("at"), "said": said,
                     "now": now, "stale": picked and not shown}

    def _conflict_html(self, rt, rec: dict, shown: dict, kept: dict) -> str:
        """The edit form's card for a record changed by someone else meanwhile: each field both changed, their value
        beside this person's, to choose between, with who and when. Nothing is chosen until the person chooses. Before it, for a
        Location in another space, what moving it there does (``_ask``)."""
        keys = (kept or {}).get("conflicts") or []
        ask = (kept or {}).get("_ask")
        hidden = (f'<div class="flash warning" role="alert"><h3>{e(ask["title"])}</h3>{self._move_asked(ask)}<p>Save moves it. Until then nothing '
                  f'is saved.</p></div>' if ask else "")
        for name in ("_base", "_cancel"):
            if (kept or {}).get(name):
                hidden += f'<input type="hidden" name="{name}" value="{e(str(kept[name]))}">'
        if not keys:
            return hidden
        who, when = e(kept.get("who") or "Someone"), (self._at(kept["at"]) if kept.get("at") else "")
        picks = kept.get("picks") or {}
        rows = ""
        for k in keys:
            fields = [f for f in rt.fields if f["path"].split(".")[0] == k and f.get("show", True) is not False]
            label = e(fields[0]["label"] if fields else k)
            def side(who_, value, rec_):
                cell = "".join(self._kv_row(f, rec_).replace("<th>", "<th class='vh'>") for f in fields)
                on = " checked" if picks.get(k) == value else ""
                return (f'<label class="conflict-side"><input type="radio" name="_pick_{e(k)}" value="{value}" required{on}> '
                        f'<b>{who_}</b><table class="kv">{cell}</table></label>')
            rows += (f'<fieldset class="conflict-field"><legend>{label}</legend><div class="row">'
                     f'{side(who + "’s, " + when if when else who + "’s", "theirs", rec)}{side("Yours", "mine", shown)}'
                     f'</div></fieldset>')
        return (f'{hidden}<section class="card conflict"><h3>Someone else changed this</h3>'
                f'<p>{who} saved a change{" on " + when if when else ""} while you were editing. Choose which to keep '
                f'for each field below; what you changed that they did not is kept as well.</p>{rows}</section>')

    @staticmethod
    def _plain_path(v) -> str:
        """A path or address with its control characters taken out (a line break, a tab: what a header or a link must
        never carry), as a person's Cancel goes back to it."""
        return re.sub(r"[\x00-\x1f\x7f]", "", v) if isinstance(v, str) else ""

    def _cancel_to(self, req, url: str, kept: dict | None = None) -> str:
        """Where Cancel returns to: the page the person opened the form from, on this site only; else the record."""
        from . import prefix as prefixmod
        got = self._plain_path((kept or {}).get("_cancel") or "")
        if not got:
            headers = req.get("headers") or {}
            ref = urllib.parse.urlsplit(headers.get("referer", ""))
            # this site by the Host the request came to, or by the host the gateway forwarded it for (under Tapas)
            hosts = {str(headers.get(h, "")).split(",")[0].strip().lower() for h in ("host", "x-forwarded-host")} - {""}
            same = (not ref.scheme and not ref.netloc) or (ref.scheme in ("http", "https") and ref.netloc.lower() in hosts)
            path = self._plain_path(ref.path)
            if same and path.startswith("/"):
                got = prefixmod.take_off(path, prefixmod.taken(headers)) + (
                    f"?{self._plain_path(ref.query)}" if ref.query else "")
        if (not got.startswith("/") or got.startswith("//") or "\\" in got or "edit=1" in got
                or got.split("?")[0].endswith("/edit")):
            return url
        return got

    def _typed(self, rt, form: dict, *, op: str | None = None, before: dict | None = None,
               only: list[str] | None = None) -> dict:
        """What a refused form had typed, in the record's shape (names, phones, addresses, lists), to fill the form
        again: each field read as the save reads it, those that do not read as their type left out."""
        got = self._from_form(rt, form, partial=True, before=before, op=op, only=only, lenient=True)
        if rt.space and before is None:
            got = self.then_picked(rt, form, got)
        return {**(before or {"resourceType": rt.id}), **got}

    def _kept_new(self, rt, f: dict, of, chosen: dict) -> dict:
        """What the form that makes a record had typed, to show it again."""
        kept = self._typed(rt, f, op="create")
        if isinstance(f.get("_parent"), str) and f["_parent"]:
            kept["_parent"] = f["_parent"]
        if of and isinstance(f.get(of["path"]), str):
            kept["_owner"] = f[of["path"]]
        if f.get("_from") == "start":
            kept["_from"] = "start"
        if isinstance(f.get("_in"), str):
            kept["_in"] = f["_in"]
        if f.get("_for_space"):
            kept["_for_space"] = "1"
        if any(isinstance(v, tuple) and v[2] for v in f.values()):
            kept["_files"] = True
        kept["_blank"], kept["_limit"] = chosen, self.limit_asked(f)
        return kept

    def _redrawn(self, req, rt, f: dict, kept: dict):
        """The form of a new specification again, for another record specification: everything typed stays, but the lines of types that
        one does not have."""
        from .server import Rendered
        records = written_for.linked(kept)
        if records in self._record_choices(req["me"]):
            types = set(written_for.types_of(self.hub, written_for.said(self.hub, records)))
            for name in ("workflows", "screens"):
                if kept.get(name):
                    kept[name] = [r for r in kept[name] if r.get("type") in types]
        return Rendered(200, self.page_record_new({**req, "query": {}}, rt.id, kept=kept))

    def post_record_create(self, req, rtype):
        me = req["me"]
        rt = self.hub.record_type(rtype)
        if not rt:
            raise Invalid(f"there is no record type {rtype}")
        sent = (req.get("headers") or {}).get("content-type", "").lower().startswith("multipart/form-data")
        f = multipart(req) if sent else self.form(req)
        of = self._owner_field(rt)
        blank = None   # (field name, blob) of a blank file made for the new record: its page opens in the editor
        chosen: dict[str, str] = {}   # what each office field's drop-down said, kept when the form is shown again
        try:
            if rtype == specifications.SPACE and f.get("_new"):   # **New** beside one of its four: that kind's form
                raise self._redirect(self.new_part(me, "", f))
            if rtype in specifications.KINDS and f.get("_redraw"):
                raise self._redrawn(req, rt, f, self._kept_new(rt, f, of, chosen))
            data = self._from_form(rt, f, partial=False, op="create")
            if of and of["path"] not in data and f.get(of["path"]):  # the owner, set before the form (not on its screen)
                data[of["path"]] = self._coerce(of, f[of["path"]])
            for fld in self._new_files(rt, me, self._sent_for(rt, f)):  # each file kept first, then named in the record at its field
                key = fld["path"].removesuffix(".*")
                got = f.get(key)
                sent = isinstance(got, tuple) and got[2]
                kind = f.get(f"_blank_{key}")
                kind = kind if isinstance(kind, str) else ""
                if kind:
                    chosen[key] = kind
                if kind and kind != ATTACH:
                    if sent:
                        raise Invalid(f"{fld['label']}: choose one, a blank file or a file attached")
                    if kind not in dict(self._blanks_for(fld)) or fld["path"].endswith(".*"):
                        raise Invalid(f"{fld['label']}: pick one of the blank files offered, or attach a completed file")
                    title = self.hub.title({"resourceType": rtype, **data})
                    att = hooks.editing(self.hub.pack)["make_blank"](self, me, rtype, kind, title if title and title != rtype else "")
                    data[key] = att
                    blank = blank or (fld["name"], att["blob"])
                elif sent:
                    att = self.hub.add_file(me, rtype, got[2], got[0], got[1])
                    data[key] = [att] if fld["path"].endswith(".*") else att
            limited = self.limit_asked(f)
            data = self.then_picked(rt, f, data) if rt.space else data
            rec = self.hub.create_record(me, rtype, data, **({"limit": sorted(limited["on"])} if limited["some"] else {}))
        except Invalid as exc:
            from .server import Rendered
            kept = self._kept_new(rt, f, of, chosen)
            raise Rendered(409 if isinstance(exc, Conflict) else 422,
                           self.page_record_new({**req, "query": {}}, rtype, kept=kept, error=exc)) from None
        if f.get("_for_space") and (back := self.draft_made(me, f"{rtype}/{rec['id']}")):   # made for a space specification: back to it
            raise self._redirect(back)
        if rtype == specifications.SPACE:
            self.draft_saved(me, "")
        if self._unseen_by_maker(me, f"{rtype}/{rec['id']}"):
            return self._made_unseen(req, rt, rec["id"])
        if blank and self.hub.may(me, "edit", f"{rtype}/{rec['id']}"):  # started from a blank file: open it in the editor
            raise self._redirect(hooks.editing(self.hub.pack)["page"](rtype, rec["id"], *blank))
        owner = self.hub.owner_of(rec)
        if owner:  # added to its owner: back to the owner, at the section it was added to
            raise self._redirect(f"{self.record_href(owner)}#part-{rtype}")
        raise self._redirect(f"/records/{rtype}/{rec['id']}")

    def _unseen_by_maker(self, me, ref: str) -> bool:
        """Whether whoever just made the record may not open it: they are told it was made, and sent to no page that refuses them."""
        return not self.hub.may(me, "view", ref)

    def _made_unseen(self, req, rt, rid: str) -> str:
        """What whoever made a record they may not open is told: that it was made, by the number or key it has."""
        rec = self.hub.records.read(rt.id, rid)
        named = schema.first(rec, rt.number["path"]) if rt.number else None
        named = named or (rec.get("meta") or {}).get("key") or rec["id"]
        body = (f'<div data-modal-body data-modal-stay><div class="flash info" role="status"><p>{e(rt.label)} <b>{e(str(named))}</b> was '
                f'created. You may not open it.</p></div><div class="filters"><a class="btn primary" '
                f'href="/records{f"/{e(rt.id)}" if self._may_read(req["me"], rt.id) else ""}" data-modal-close>Done</a></div></div>')
        return self.layout(req, f"{rt.label} created", body, crumbs=[("/records", "Records"), (None, "Created")])

    UNDOING = ("cancelled", "obsolete", "discontinued", "entered-in-error", "withdrawn", "revoked", "retired",
               "voided", "stopped")
    SETTLED = ("released", "published", "stocked", "posted", "approved", "active", "final", "completed", "finished",
               "closed", "done", "effective", "resolved", "signed", "available")
    UNDONE = ("obsolete", "cancelled", "rejected", "entered-in-error", "discontinued", "withdrawn", "revoked", "voided",
              "retired", "stopped", "failed", "scrapped")
    UNDERWAY = ("in-progress", "investigating", "verification", "reviewing", "pending", "draft-review", "inspection")
    HELD = ("quarantined", "on-hold", "held", "blocked", "suspended", "expired", "overdue")  # wants someone's eye

    def _undoing(self, t) -> bool:
        """A move that undoes or ends a record (cancel, make obsolete, discontinue, entered in error)."""
        words = t["label"].lower()
        return t["to"] in self.UNDOING or words.startswith(("cancel", "discontinue", "make obsolete", "withdraw",
                                                            "revoke", "retire", "void", "mark entered in error"))

    # a tone the type's lifecycle declares for a state, as the page draws it
    TONE_CLASS = {"waiting": "default", "active": "inprogress", "attention": "moved", "done": "success",
                  "ended": "removed"}

    def _state_tone(self, st, rt=None) -> str:
        """How a state reads at a glance: the tone its type's lifecycle declares for it (``tones``); a type that
        declares none for it falls back to common, generic state words, and a state it does not know is grey."""
        declared = ((getattr(rt, "lifecycle", None) or {}).get("tones") or {}).get(str(st))
        if declared:
            return self.TONE_CLASS.get(declared, "default")   # (one from before the check of tones)
        s = str(st).lower()
        return ("success" if s in self.SETTLED else
                "removed" if s in self.UNDONE else
                "moved" if s in self.HELD else
                "inprogress" if "review" in s or s in self.UNDERWAY else
                "default")

    def _flag_field(self, rt) -> dict | None:
        """A type with no lifecycle whose ``flag`` is one choice (a lot's status): the field that says its state."""
        if rt is None or rt.lifecycle or not rt.flag:
            return None
        f = next((f for f in rt.fields if f["path"] == rt.flag), None)
        return f if f and f["type"] == "choice" and not f.get("list") else None

    def _flag_loz(self, rt, rec) -> str:
        """That choice as a lozenge beside the record's title, as a lifecycle's state is shown: in the choice's words
        and its tone (a held lot reads Quarantined, in the attention tone)."""
        f = self._flag_field(rt)
        v = schema.first(rec, f["path"]) if f and rec else None
        if v in (None, ""):
            return ""
        return f'<span class="loz {self._choice_tone(f, v, rt)}">{e(self._choice_label(f, v))}</span>'

    def _choice_tone(self, f, v, rt=None) -> str:
        """How a choice reads at a glance: the tone its field gives it (``tones``: a test passed is done, one failed
        wants someone's eye), else as a state of that word reads (a lot available is done; a word the hub does not
        know is quiet, never an alarm)."""
        declared = ((f or {}).get("tones") or {}).get(str(v))
        return self.TONE_CLASS[declared] if declared else self._state_tone(v, rt)

    def _state_loz(self, st, rt=None) -> str:
        """A status lozenge, in words (the lifecycle's label for it), in its state's tone. Where a kind's workflow
        names the state in words of its own, the status's own words lead (``In review · Management review``)."""
        if st is None or (isinstance(rt, schema.RecordType) and rt.only_aside and st == rt.lifecycle["initial"]):
            return ""   # none, or the first state of a record that goes through no stages: nothing to say
        tone = self._state_tone(st, rt)
        words = rt.state_label(st) if rt is not None else schema.state_words(st)
        status = rt.status_label(st) if isinstance(rt, schema.RecordType) else words
        return f'<span class="loz {tone}">{e(schema.stage_words(status, words))}</span>'

    @staticmethod
    def _a_label(rt) -> str:
        """"A controlled document" / "An SOP": the type's label with its article, at the start of a sentence (the label
        keeps an acronym's capitals and is otherwise lower case)."""
        said = a_an(schema.mid_sentence(rt.label))
        return said[:1].upper() + said[1:]

    @staticmethod
    def _state_in_text(st, rt=None) -> str:
        """A state in running text (never the lozenge, which is its own mark): its label in lower case, keeping an
        acronym as written ("in review", "in QA review"); where the kind's workflow words it differently, as the
        lozenge does ("in review · management review")."""
        if st is None:
            return ""
        words = rt.state_label(st) if rt is not None else schema.state_words(st)
        status = rt.status_label(st) if isinstance(rt, schema.RecordType) else words
        return schema.mid_sentence(schema.stage_words(status, words))

    @staticmethod
    def _group_words(rt, w, k) -> str:
        """A board column grouped by something other than a lifecycle, in words: a choice by its label where its field
        gives one, a code (in-progress) as words, and anything written (a title, AB-12 Roof repair; a name) just
        as it is."""
        if str(k) == "none":  # no value: a lane or column of the records that have none
            return "Not set"
        if k in (w.get("group_names") or {}):   # records, by their titles
            return w["group_names"][k]
        f = next((x for x in (rt.fields if rt is not None else []) if w["group_by"] in (x["path"], x["name"])), None)
        if f is not None and f["type"] == "choice" and str(k) in (f.get("labels") or {}):
            return schema.choice_words(f, k)
        return schema.state_words(k) if re.fullmatch(r"[a-z0-9][a-z0-9_-]*", str(k)) else str(k)

    @staticmethod
    def _state_words(rt, st) -> str:
        """A lifecycle state in words, as a column or a Move to… choice says it: the lifecycle's label for it where
        the type gives one, else its code with dashes and underscores as spaces, capitalised (in-progress: In progress)."""
        if st is None:
            return ""
        if rt is not None and hasattr(rt, "state_label"):
            return rt.state_label(st)
        return schema.state_words(st)

    # ------------------------------------------------------------------------------------------ parts and links
    def _status_of(self, rt, r) -> str:
        """A record's state in a list: its lifecycle state, else active or inactive when its type says which."""
        rt = self.hub.as_held(rt, r)
        if rt.lifecycle:
            return self._state_loz(schema.first(r, rt.lifecycle["path"]), rt)
        if rt.active:
            return self._state_loz("active" if schema.is_active(rt, r) else "inactive")
        return ""

    def _flag_of(self, rt, r) -> str:
        """A record's flag in a list (its type's ``flag`` path), in its words. A choice its field gives a tone reads in
        it, as beside the record's title; a result's words read as a result's (critical, high: the alarm; normal,
        low: quiet); any other choice reads as its record's page reads it (a lot available is done, a word the hub
        does not know is quiet), so a good value is never drawn as an alarm; anything else written there is something
        to look at. Not one whose path is the lifecycle's: the Status column says it already."""
        if not rt.flag or (rt.lifecycle and rt.flag == rt.lifecycle["path"]):
            return ""
        v = schema.first(r, rt.flag)
        if isinstance(v, dict):
            v = v.get("text") or (v.get("coding") or [{}])[0].get("display")
        if v in (None, ""):
            return ""
        f = rt.field(rt.flag)
        choice = f is not None and f["type"] == "choice"
        words = self._choice_label(f, v) if choice else str(v)
        if not (choice and str(v) in (f.get("tones") or {})):
            tone = schema.flag_tone(rt, v, None if choice else "abnormal")
            if tone:
                return f'<span class="flag flag-{tone}">{e(words)}</span>'
        return f'<span class="loz {self._choice_tone(f, v)}">{e(words)}</span>'

    def _day(self, v) -> str:
        """A record's date in a row: a day as it is; a time as the organization reads it (one the hub kept as an
        instant, in its zone)."""
        v = str(v or "")
        return clock.shown(v, self.hub.engine.zone()) if re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d.*", v) else v[:10]

    def _owner_field(self, rt) -> dict | None:
        return rt.field(rt.part_of["field"]) if rt.part_of else None

    def _owner_label(self, rt) -> str:
        """What owns a part, in words: "client", "visit", "client or group"."""
        names = []
        for t in self.hub.concrete(rt.part_of["target"]):
            ot = self.hub.record_type(t)
            names.append(self._lower(ot.label if ot else t))
        return " or ".join(names)

    def _held_record(self, rt, r: dict, stops: dict, *, peek: bool = True, more: str = "") -> str:
        """A record as a row of a list: its title (it opens it; with ``peek``, it is read here too) with its flag and ``more``, when it
        is dated, and its state: the one its own work keeps it at, as its page says it (``stops``: ``stop_lozenges``)."""
        ref = f"{rt.id}/{r['id']}"
        if (visibility.withheld(r) or {}).get("whole"):  # a stub: what it is, never what it says
            return self.held_row(f'<a href="{e(self.record_href(ref))}">{e(self.hub.title(r))}</a>', "",
                                 '<span class="loz moved">Withheld</span>', cls="withheld")
        name = self.hub.title(r, seen=True)
        state, flag = stops.get(ref) or self._status_of(rt, r), self.held_flag(rt, r, name)
        if not state:  # a type with no states says its flag there
            state, flag = self._flag_of(rt, r), ""
        look = (f'<details class="peek"><summary><span class="visually-hidden">Read this {e(self._lower(rt.label))} here'
                f'</span></summary>{self.record_words_html(r)}</details>') if peek else ""
        return self.held_row(f'{self.key_tag_of(r, name, seen=True)}<a href="{e(self.record_href(ref))}">'
                             f'{keep_dates(self.held_name(rt, r, name, state))}</a>{flag}{self.unread_label(self.reader(), ref, r)}{more}{look}', self._when_of(rt, r), state)

    def _part_rows(self, me, rt, recs, on: dict, within: str) -> str:
        """Records of one type as the rows of a list. ``on``, ``within``: which limits hold for them, and the record they are listed on
        (``lock_beside``)."""
        stops = self.stop_lozenges(me, recs) if rt.lifecycle else {}
        return self.held_rows([self._held_record(rt, r, stops, more=self.lock_beside(on, f"{rt.id}/{r['id']}", within)) for r in recs],
                              (rt.label, "Date", "Status"))

    def back_sections(self, me, ref: str, offered=frozenset()) -> tuple[str, set[str], list[dict]]:
        """The records that name this one in a reference field that says how the link reads from here (its ``back``:
        "Planned from here"), one section for each such heading. Each record with its key, its title and its state,
        and, where records sit under it in its tree, on how many of them the work is finished (``Hub.finished``; one put
        aside is not counted at all). A record whose tree parent is listed too
        is counted under it, not listed again. Only what the member may read and reach (``Hub.linked``). Returns the
        html, every record shown or counted there, and what the page's "Add" offers of these (``record_held.to_add``): not what is
        added under the record already (``offered``), by the field that keeps it there."""
        hub, groups = self.hub, {}
        for x in hub.linked(me, ref):
            t = x["ref"].split("/", 1)[0]
            link = hub.record_type(t).link(x["rel"]) if hub.record_type(t) else None
            if link and link.get("back") and x["ref"] != ref:
                refs = groups.setdefault(link["back"], [])
                if x["ref"] not in refs:
                    refs.append(x["ref"])
        adds = [to_add(self._lower(hub.record_type(t).label), f"/records/{t}/new?{fname}={urllib.parse.quote(ref)}", self._lower(words))
                for words, kinds in self._back_adders(me, ref).items() for t, fname in kinds
                if not (t in offered and self._keeps(hub.record_type(t), fname))]
        out, listed = [], set()
        for n, (words, refs) in enumerate(groups.items()):
            rows, seen = [], {r: rec for r in refs for rec in [self._seen(me, r)] if rec}
            listed |= set(seen)
            stops = self.stop_lozenges(me, list(seen.values()))  # an outcome its work wrote down, as its page says it
            on = self.limits_on(me, [ref, *seen.values()])
            for r, rec in seen.items():
                rt = hub.as_held(hub.record_type(r.split("/", 1)[0]), rec)
                up = schema.ref_of(schema.first(rec, rt.field(rt.parent)["path"])) if rt.parent else None
                if up in seen:
                    continue  # counted under the record it sits under
                st = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
                kids = [(k, hub.record_type(k["resourceType"])) for k in hub.children(me, r)]
                counted = [k for k, krt in kids if krt is not None and krt.lifecycle and not hub.is_gone(k, krt)
                           and (own := hub.type_for(krt, k)).counts(own.state_of(k))]
                done = len(hub.finished(counted))
                progress = (f' <span class="back-progress"><progress max="{len(counted)}" value="{done}" '
                            f'aria-hidden="true"></progress> {done} of {len(counted)} done</span>' if counted else "")
                loz = stops.get(r) or (self._state_loz(st, rt) if st else "")
                rows.append(self.held_row(self._family_link(r, rec) + self.lock_beside(on, r, ref) + progress, self._when_of(rt, rec), loz))
            if rows:
                out.append(self.held_list(words, len(rows), self.held_rows(rows, ("Record", "Date", "Status")), anchor=f"back-{n}", cls="back-links"))
        return "".join(out), listed, adds

    @staticmethod
    def _keeps(rt, fname: str) -> bool:
        """Whether a field of a type says where its records are kept: its owner, or its parent in a tree."""
        f = rt.field(fname) or {}
        return bool(f and (rt.owner and f["name"] == rt.owner["field"] or f["path"] == rt.parent))

    def _when_of(self, rt, rec: dict) -> str:
        """When a record is dated, for its row in a list ("" for a type that gives no date)."""
        return e(self._day(schema.record_date(rt, rec))) if rt is not None and rt.date else ""

    def _owner_open(self, rec: dict | None) -> bool:
        """Whether a record takes new records made from it (a New on its page): it is there, not ended (``open_to_add``)
        and not locked (``lifecycle.locked``)."""
        rt = self.hub.record_type((rec or {}).get("resourceType") or "")
        if not rec or not rt:
            return False
        lc = rt.lifecycle
        return self.open_to_add(rt, rec) and not (lc and schema.first(rec, lc["path"]) in lc.get("locked", []))

    def _back_adders(self, me, ref: str) -> dict[str, list[tuple[str, str]]]:
        """The kinds of record a "+ New" on the page of ``ref`` makes, by the words their link reads back from here
        (``back``): each with the single reference field of it that is filled in with ``ref``. Nothing for a record
        that is ended or locked, nor for a kind the member may not create or a field only a workflow fills in."""
        hub = self.hub
        rtype = ref.split("/", 1)[0]
        out: dict[str, list[tuple[str, str]]] = {}
        here = hub.records.read(*ref.split("/", 1))
        if not self._owner_open(here):
            return out
        for t, rt in hub.record_types().items():
            if rt.abstract or t in hub.member_types() or rt.part_of or not self._may_create(me, t):
                continue
            for f in rt.fields:
                if (f["type"] == "reference" and f.get("back") and not f["path"].endswith(".*") and not f.get("list")
                        and schema.written_by(rt, f) == "anyone" and any(hub.is_a(rtype, x) for x in f["target"])
                        and not (rt.owner and f["name"] == rt.owner["field"] and not self.offered_in(rt, here))):
                    out.setdefault(f["back"], []).append((t, f["name"]))
        return out

    def owner_sections(self, me, ref: str, drawn: tuple = (), container: bool = False, beneath=frozenset(), offered=frozenset()) -> Held:
        """A record's parts, one list for each part type that has any (by ``order``), newest first. Then the records that
        link to it, grouped by type. ``drawn``: the types the navigator's tree already draws (a tree of spaces): what they
        own is under this record there, with a "+" to add, so it is not listed a second time. ``beneath``: what the section of what
        is under this record has already (``under_section``), and ``offered`` the types it adds there. A type with none is not drawn:
        what may be added is for the page's "Add" (``Held.adds``)."""
        hub = self.hub
        rtype = ref.split("/", 1)[0]
        q = urllib.parse.quote(ref)
        parts, hidden = hub.parts(me, ref)
        owned = hub.records.read(*ref.split("/", 1))
        takes = owned is None or self._owner_open(owned)  # an ended or locked owner takes no new part
        out, rail, adds, linked, shown = [], [], [], set(), set()
        # a client's results run to hundreds: the 50 most recent, and every one on a list of its own
        more = lambda t, n: (f'<p class="muted">The 50 most recent of {n}. <a href="/records/{e(t)}?linked='  # noqa: E731
                             f'{e(urllib.parse.quote(ref, safe=""))}">Show all {n}</a></p>' if n > 50 else "")
        on = self.limits_on(me, [owned, *(r for recs in parts.values() for r in recs)] if parts else [])
        for t, recs in parts.items():
            rt = hub.record_type(t)
            f = self._owner_field(rt)
            if takes and self._may_create(me, t, owned or ref) and (owned is None or self.offered_in(rt, owned)):
                adds.append(to_add(self._lower(rt.label), f'/records/{t}/new?{f["name"]}={q}'))
            if not recs:
                continue
            recs = sorted(recs, key=lambda r: schema.record_date(rt, r), reverse=True)  # by when, latest first
            shown.update(f'{t}/{r["id"]}' for r in recs[:50])
            out.append(self.held_list(rt.plural, len(recs), self._part_rows(me, rt, recs[:50], on, ref) + more(t, len(recs)), anchor=f"part-{t}"))
            rail.append((f"part-{t}", rt.plural, len(recs)))
        groups: dict[str, dict] = {}
        tree = hub.tree_types(rtype)  # the types of its tree: their parent links are its tree's, shown above and below
        tree_rel = lambda r: r.field(r.parent)["rel"] or r.parent
        # the records the page's header names (a link that reads back, ``record_work``'s "Batch BATCH-1"): said there once
        orig = hub.record_type(rtype)
        named = {to for f in (orig.references if orig and owned else []) if f.get("back")
                 for to in [schema.ref_of(schema.first(owned, f["path"]))]
                 if to and "/" in to and to != ref and self._may_read(me, to.split("/")[0]) and self._seen(me, to)}
        for x in hub.linked(me, ref):
            t, _, rid = x["ref"].partition("/")
            rt = hub.record_type(t)
            if x["ref"] == ref or x["ref"] in named:
                continue  # a record is never offered as a link to itself; nor again what the header names
            if (not rt or (rt.part_of and x["rel"] == (rt.field(rt.part_of["field"]) or {}).get("rel"))
                    or t in hub.member_types() or rt.abstract
                    or (t == rtype and rt.parent and len(tree) == 1)  # a tree of one type: all its links are its tree's
                    or (rt.parent and t in tree and x["rel"] == tree_rel(rt))
                    or ((t in drawn or container or x["ref"] in beneath) and rt.owner and x["rel"] == (rt.field(rt.owner["field"]) or {}).get("rel"))
                    or (rt.link(x["rel"]) or {}).get("back")):
                continue  # parts are under their own owner; a tree's children are under it already; a link that
                # reads back from here is in its own section (``back_sections``)
            g = groups.setdefault(t, {"rels": set(), "recs": {}})
            g["rels"].add(x["rel"])
            if rid not in g["recs"]:
                r = self._seen(me, f"{t}/{rid}")
                if r:
                    g["recs"][rid] = r
                    if not (visibility.withheld(r) or {}).get("whole"):
                        hub.note_view(me, x["ref"], how=f"linked to {ref}")
        links, own = [], []
        on = self.limits_on(me, [owned, *(r for g in groups.values() for r in g["recs"].values())] if groups else [])
        subject = self.is_subject_type(rtype)
        for t in sorted(groups, key=lambda t: (hub.record_type(t).order, t)):
            rt, g = hub.record_type(t), groups[t]
            # on a subject's chart, what is about them (their results, their prescriptions: linked by the field that
            # names them as its subject) is a section of the chart, like a part; anything else is "Linked here"
            about = subject and any(f["type"] == "reference" and not f["path"].endswith(".*")
                                    and f.get("rel") in g["rels"] and rtype in hub.concrete(f["target"])
                                    for f in rt.fields)
            recs = sorted(g["recs"].values(), key=lambda r: schema.record_date(rt, r), reverse=True)
            shown.update(f'{t}/{r["id"]}' for r in recs[:50])
            if not about:
                linked.update(f'{t}/{r["id"]}' for r in recs[:50])
            # the field a new one names this record in: a single reference, of a rel seen, that may point here
            # (not a list, nor what only a workflow fills in: a list of records a workflow wrote is no field to start one by)
            via = [f for f in rt.fields if f["type"] == "reference" and f["rel"] in g["rels"]
                   and rtype in hub.concrete(f["target"])]
            fld = next((f for f in via if not f["path"].endswith(".*") and not f.get("list")
                        and schema.written_by(rt, f) == "anyone"), None)
            how = (f' <span class="muted via">{e(self._lower(via[0]["label"]))}</span>'
                   if len(via) == 1 and not about else "")  # why it is linked, in the field's own words
            sits = rt.owner and fld and fld["name"] == rt.owner["field"]   # a new one would be kept in it
            if (takes and fld and self._may_create(me, t) and not (sits and owned and not self.offered_in(rt, owned))
                    and not (t in offered and self._keeps(rt, fld["name"]))):
                adds.append(to_add(self._lower(rt.label), f'/records/{t}/new?{fld["name"]}={q}', self._lower(fld["label"])))
            if self._told_as_using(ref, t):
                continue   # the spaces a specification's page names already
            (own if about else links).append(
                self.held_list(rt.plural, len(recs), self._part_rows(me, rt, recs[:50], on, ref) + more(t, len(recs)), anchor=f"link-{t}",
                               beside=how, level=2 if about else 3))
            rail.append((f"link-{t}", rt.plural, len(recs), about))  # about them: listed with the chart's own
        out += own
        if links:
            out.append('<h2 class="links-head" id="links">Linked here</h2>' + "".join(links))
        kept = [x["from_ref"] for x in hub.db.links.find({"to_ref": ref}, fields=["from_ref"])
                if hub.record_type(x["from_ref"].split("/")[0]) and not self._may_read(me, x["from_ref"].split("/")[0])]
        gone = hub.gone_among(kept)
        hidden += len(visibility.kept_quiet(self.reach_of(me), [x for x in kept if x not in gone]))
        return Held("".join(out), rail, hidden, adds, linked, shown)

    def owner_rail(self, title: str, rail: list[tuple[str, str, int]], extra: list | tuple = (), label: str = "record") -> str:
        """The owner page's second column: its part sections, then its link groups, with counts (anchors)."""
        if not rail:
            return ""
        a = lambda anchor, words, n: (f'<li><a href="#{e(anchor)}">{e(words)}'
                                      + (f'<span class="count">{n}</span>' if n is not None else "") + '</a></li>')
        mine = lambda x: x[0].startswith("part-") or (len(x) > 3 and x[3])
        own = [x for x in rail if mine(x)]
        linked = [x for x in rail if x[0].startswith("link-") and not mine(x)]
        return (f'<nav class="subnav owner-rail" aria-label="Sections of {e(title)}">'
                + (f'<div class="sec">On this {e(self._lower(label))}</div><ul>{"".join(a(*x[:3]) for x in own)}</ul>' if own else "")
                + (f'<div class="sec">Linked here</div><ul>{"".join(a(*x[:3]) for x in linked)}</ul>' if linked else "")
                + (f'<div class="sec">Work</div><ul>{"".join(a(*x) for x in extra)}</ul>' if extra else "")
                + "</nav>")

    def part_rail(self, me, oref: str, rtype: str, rail: list, label: str) -> str:
        """A part's second column: its owner's sections (the client's file: Contacts, Visits, Results...), each a
        link back to it, with this part's own kind marked; then this part's own sections, if it has some."""
        hub = self.hub
        if not self._may_read(me, oref.split("/", 1)[0]):
            return ""
        owner = self._seen(me, oref)
        if not owner:
            return ""
        href = self.record_href(oref)
        parts, _ = hub.parts(me, oref)
        otitle = hub.short_title(owner)
        a = lambda link, words, n, on=False: (f'<li><a href="{e(link)}"' + (' aria-current="page"' if on else "")
                                              + f'>{e(words)}<span class="count">{n}</span></a></li>')
        mine = [x for x in rail if x[0].startswith("part-") or (len(x) > 3 and x[3])]
        return (f'<nav class="subnav owner-rail" aria-label="Sections of {e(otitle)}">'
                f'<div class="sec">{e(otitle)}</div><ul>'
                + "".join(a(f"{href}#part-{t}", hub.record_type(t).plural, len(recs), t == rtype)
                          for t, recs in parts.items() if recs) + "</ul>"
                + (f'<div class="sec">On this {e(self._lower(label))}</div><ul>'
                   + "".join(a(f"#{x[0]}", x[1], x[2]) for x in mine) + "</ul>" if mine else "")
                + "</nav>")

    def alerting(self, me, ref: str) -> list[tuple]:
        """Active records of ``alert`` types that are parts of (or link to) this record, by type: ``[(type, [record])]``."""
        hub = self.hub
        rtype = ref.split("/", 1)[0]
        found = []
        for rt in hub.part_types(rtype):
            if not rt.alert or not self._may_read(me, rt.id):
                continue
            f = self._owner_field(rt)
            for x in hub.db.links.find({"to_ref": ref, "rel": f["rel"], "from_ref": {"$regex": f"^{re.escape(rt.id)}/"}}):
                r = self._seen(me, x["from_ref"])
                if r and schema.is_active(rt, r) and not hub.is_gone(r):
                    found.append((rt, r))
        by: dict = {}
        for rt, r in found:
            by.setdefault(rt.id, (rt, []))[1].append(r)
        return list(by.values())

    def alerts(self, me, ref: str) -> str:
        """Those as one banner, over a subject's file."""
        by = self.alerting(me, ref)
        return '<div class="alert-banner" role="note">' + "; ".join(
            f'{e(rt.plural)}: ' + ", ".join(f'<a href="{e(self.record_href(f"{rt.id}/{r["id"]}"))}">{e(self.hub.title(r))}</a>'
                                           for r in recs) for rt, recs in by) + "</div>" if by else ""

    @staticmethod
    def left_waiting_states(rt) -> set:
        """States a record is left in when the work on it stopped short (its lifecycle's ``abandoned`` targets) and
        that only a signature moves on (a result the client was not told of): nobody's work holds it, so it is urgent."""
        lc = rt.lifecycle or {}
        left = set((lc.get("abandoned") or {}).values())
        signed = {st for s in (rt.signatures or []) for st in (s.get("states") or [])}
        return left & signed

    def urgent_records(self, me, ref: str) -> list[tuple]:
        """Records linking to this one (its parts, its results) in a state that stopped work left waiting on a
        signature: (type, record, state words) for each one this member may read."""
        hub = self.hub
        out, seen = [], set()
        for rt in hub.record_types().values():
            lc = rt.lifecycle or {}
            states = self.left_waiting_states(rt)
            if rt.abstract or not states or not lc.get("field") or not self._may_read(me, rt.id):
                continue
            for x in hub.db.links.find({"to_ref": ref, "from_ref": {"$regex": f"^{re.escape(rt.id)}/"}}):
                if x["from_ref"] in seen:
                    continue
                seen.add(x["from_ref"])
                r = self._seen(me, x["from_ref"])
                if r and r.get(lc["field"]) in states and not hub.is_gone(r):
                    out.append((rt, r, rt.state_label(r.get(lc["field"]))))
        return out

    def subject_banner(self, me, ref: str, *, heading: bool = False) -> str:
        """The subject's banner: their name (a link to their page), headline facts, and alerts. ``heading``: at the top of their own page, where
        what limits their record is said beside the name (``limit_word``), so that nobody writes there without knowing who reads it."""
        hub = self.hub
        p = self._seen(me, ref)
        if not p:
            return ""
        facts = "".join(f'<div><dt>{e(self.fact_label(k))}</dt><dd>{self._fact_html(v)}</dd></div>'
                        for k, v in hub.facts(p).items() if v not in (None, ""))
        name = (f'<h1 class="name">{e(hub.short_title(p))}</h1>{self.limit_word(me, hub.record_type_for_reading(p["resourceType"]), ref)}' if heading else
                f'<p class="name"><a href="{e(self.record_href(ref))}">{e(hub.short_title(p))}</a></p>')
        return (f'<div class="subject-banner">{name}<dl class="facts">{facts}</dl></div>' + self.alerts(me, ref)
                + self.withheld_banner(me, ref))

    def _subjects_of(self, rt, rec) -> list[tuple[str, str]]:
        """The subjects a record links to by its own single reference fields: (field label, ref). The one it is
        about (``rel = "subject"``) comes first."""
        out = []
        for f in sorted(rt.fields, key=lambda f: f.get("rel") != "subject"):
            if (f["type"] != "reference" or f["path"].endswith(".*")
                    or not any(self.is_subject_type(t) for t in self.hub.concrete(f["target"]))):
                continue
            r = schema.ref_of(schema.first(rec, f["path"]))
            if r and self.is_subject_type(r.split("/", 1)[0]) and r not in [x for _, x in out]:
                out.append((f["label"], r))
        return out

    def location_crumbs(self, me, rt, ref) -> list:
        """The crumbs above a record that sits in a tree, by where it is kept: Records, then its space and the folders
        down to it (the way up reaches a space: it is the second crumb for every record in it, with no list of the
        record's own type between); a record in no space has its type's list instead."""
        hub = self.hub
        ups = hub.ancestors(me, ref)
        above = [(self.record_href(f"{a['resourceType']}/{a['id']}"), hub.labelled(a, short=True)) for a in ups]
        in_space = bool(ups) and any(hub.is_a(ups[0]["resourceType"], sp) for sp in hub.space_types())
        return [("/records", "Records"), *(() if in_space else ((f"/records/{rt.id}", rt.plural),)), *above]

    def owner_crumbs(self, me, rt, rec) -> list | None:
        """A part's breadcrumb: its owner (and the owner's own owner, for a part of a part), then the section."""
        owner = self.hub.owner_of(rec)
        if not owner or not self._may_read(me, owner.split("/", 1)[0]):
            return None
        o = self._seen(me, owner)
        if not o:
            return None
        ort = self.hub.record_type(owner.split("/", 1)[0])
        up = (self.owner_crumbs(me, ort, o) or []) if ort and ort.part_of else []
        up = up[:-1] if up else []
        href = self.record_href(owner)
        return [*up, (href, self.hub.labelled(o, short=True)), (f"{href}#part-{rt.id}", rt.plural), (None, self.hub.short_title(rec))]

    # ------------------------------------------------------------------------------------------ restrictions
    def withheld_banner(self, me, subject: str) -> str:
        """Above every page of a file a restriction limits: that something is withheld at the subject's request
        (and the emergency form, for a role that may override), that an emergency access is in force (and that
        it is reviewed), or that the reader is one the restriction still allows."""
        info = self.hub.withheld(me, subject)
        if not info:
            return ""
        word = (self.subject_cfg(subject) or {"label": "subject"})["label"].lower()
        over = info.get("override")
        if over:
            until = clock.shown(over["until"], self.hub.engine.zone())[11:16]  # organization time, as the hub shows times
            return (f'<div class="flash warning restriction" role="status" id="override-banner">'
                    f'<h2>Emergency access: you are seeing information this {e(word)} asked to have withheld</h2>'
                    f'<p>Until {e(until)}. Your reason: “{e(over["reason"])}”. This access is on the track, and '
                    f'the privacy officer reviews it. Use only what the emergency needs.</p></div>')
        if info["allowed"]:
            return (f'<div class="flash info restriction" role="status"><p>This {e(word)} limited who sees part of their '
                    f'file. Their directive still allows you; everyone else sees '
                    f'“{e(info["note"].lower())}”.</p></div>')
        return (f'<div class="flash warning restriction" role="status" id="withheld-banner"><h2>{e(info["note"])}</h2>'
                f'<p>Part of this file is not shown to you: the {e(word)} limited who sees it. What is withheld is '
                f'listed as <span class="loz moved">Withheld</span>, and nothing of it is given to an agent.'
                f'</p>{self.override_form(me, subject, info)}</div>')

    def override_form(self, me, ref: str, info: dict, *, open_: bool = False) -> str:
        """Break the glass: a role that may override opens what is withheld, giving a reason the privacy officer
        reviews. Anyone else is told who to ask."""
        if not info.get("may_override"):
            return "<p class='muted'>If you need it, ask the privacy officer.</p>"
        t, _, rid = ref.partition("/")
        mins = int(self.hub.restrictions.window.total_seconds() // 60)
        idp = f"override-{next(_IDS)}"  # the banner and the panel may both be on one page: each its own ids
        return (f'<details class="break-glass"{" open" if open_ else ""}><summary>Open it in an emergency…</summary>'
                f'<form method="post" action="/records/{e(t)}/{e(rid)}/override" class="stack break-glass-form">'
                f'<label for="{idp}-reason">Why you need it now <span class="req" aria-hidden="true">*</span>'
                f'</label><textarea id="{idp}-reason" name="reason" required minlength="8" rows="3" '
                f'aria-describedby="{idp}-help"></textarea>'
                f'<p class="muted" id="{idp}-help">You will see the whole file for {mins} minutes. Your name, the '
                f'time and this reason go on the track, and the privacy officer is asked to review it.</p>'
                f'<div class="filters"><button class="danger">Open the withheld information</button></div>'
                f'</form></details>')

    def withheld_panel(self, me, rec: dict, ref: str) -> str:
        """A record a restriction withholds from the member, in place of its fields."""
        gone = visibility.withheld(rec) or {}
        subject = gone.get("subject") or self.hub.restrictions.subject_of(rec) or ref
        info = self.hub.withheld(me, subject) or {"note": gone.get("note", "")}
        if gone.get("whole"):
            return (f'<section class="card withheld-panel" aria-labelledby="withheld-h"><h3 id="withheld-h">'
                    f'{e(gone["note"])}</h3><p>What this record says is not shown to you. Its existence is shown so '
                    f'the file is never mistaken for complete.</p>{self.override_form(me, subject, info, open_=True)}'
                    f'</section>')
        return (f'<div class="flash info" role="status"><p>{e(gone["note"])}: '
                f'{e(", ".join(gone.get("fields") or []))}.</p></div>')

    def post_repin(self, req, rtype, rid):
        """"Use version M": a pinned reference moved on to the version of its record now (``hub.repin``)."""
        form = self.form(req)
        ref = f"{rtype}/{rid}"
        self.hub.repin(req["me"], ref, str(form.get("field") or ""), str(form.get("target") or "") or None)
        raise self._redirect(self.record_href(ref))

    def page_kind(self, req, rtype, rid, error: Exception | None = None, chosen: str = "", typed: dict | None = None):
        """The Change type dialog: the other kinds of the record's family, and the required fields each adds that the
        record has no value for (``Hub.kinds_for_change``)."""
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        rec = hub.read_record(me, ref)
        kinds = hub.kinds_for_change(me, ref)
        url = f"/records/{e(rtype)}/{e(rid)}"
        err = f'<div class="flash error" role="alert">{self.refusal_html(error, doing="change the type")}</div>' if error else ""
        why = hub.kind_change_refusal(me, hub.record_type(rtype), ref, hub.records.read(rtype, rid) or rec)
        if why is not None or not kinds:  # said in words, with no form to fill in
            said = str(why) if why is not None else f"{hub.short_title(rec)} has no other type to change to."
            body = f'<div data-modal-body><p>{e(said)}</p><p><a class="btn secondary" href="{url}" data-modal-close>Close</a></p></div>'
            return self.layout(req, "Change type", body, crumbs=[*self.location_crumbs(me, hub.record_type(rtype), ref),
                                                                  (url, hub.short_title(rec)), (None, "Change type")])
        opts = "".join(f'<option value="{e(k["id"])}"{" selected" if k["id"] == chosen else ""}>{e(k["label"])}'
                       + (f' (needs {e(", ".join(k["needs"]))})' if k["needs"] else "") + "</option>" for k in kinds)
        seen, inputs = set(), ""
        for k in kinds:
            kt = hub.record_type(k["id"])
            for path in k["needs"]:
                f = kt.field(path)
                if f and path not in seen:
                    seen.add(path)
                    inputs += (f'<label>{e(f["label"])}<input name="{e(path)}" value="{e((typed or {}).get(path, ""))}">'
                               f'</label>')
        ver = e(str((rec.get("meta") or {}).get("versionId", "")))
        key = hub.key_of(ref)
        lines = []
        for k in kinds:  # what each type does to the key: the old one always opens the record
            code = (hub.record_type(k["id"]).key or "") if k["id"] else ""
            if key and code and key.rsplit("-", 1)[0] == code:
                lines.append(f'<li>{e(k["label"])}: it keeps its key, {e(key)}.</li>')
            else:
                lines.append(f'<li>{e(k["label"])}: it gets a new key' + (f' ({e(code)}-…)' if code else "")
                             + (f'. The old key, {e(key)}, still opens it' if key else "") + ".</li>")
        body = (f'<div data-modal-body>{err}<p>{e(hub.short_title(rec))} keeps its comments, followers, history and links. '
                f'Fields the new type has no place for are kept on the record\'s history.</p>'
                f'<ul class="plain">{"".join(lines)}</ul>'
                f'<form method="post" action="{url}/kind" class="card stack"><input type="hidden" name="_version" '
                f'value="{ver}"><label>Change to<select name="to">{opts}</select></label>{inputs}'
                f'<label>Why (optional)<input name="comment"></label><div class="filters">'
                f'<button class="primary">Change type</button>'
                f'<a class="btn secondary" href="{url}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, "Change type", body, crumbs=[*self.location_crumbs(me, hub.record_type(rtype), ref),
                                                             (url, hub.short_title(rec)), (None, "Change type")])

    def post_kind(self, req, rtype, rid):
        from .server import Rendered
        me, hub = req["me"], self.hub
        f = self.form(req)
        to = f.get("to") or ""
        try:
            new = hub.record_type(to)
            if not new:
                raise Invalid(f"there is no record type {to}")
            rec = hub.read_record(me, f"{rtype}/{rid}")
            if f.get("_version") and f["_version"] != str((rec.get("meta") or {}).get("versionId", "")):
                raise Conflict("this record changed while you were looking at it: open it again, then change its type")
            data = {}
            for fld in new.fields:
                if fld["path"] in f and "." not in fld["path"]:
                    got = self._coerce(fld, f[fld["path"]])
                    if got is not None:
                        data[fld["path"]] = got
            made = hub.change_kind(me, f"{rtype}/{rid}", to, data, comment=f.get("comment") or None)
        except (Invalid, Denied, Conflict) as exc:
            raise Rendered(422, self.page_kind(req, rtype, rid, error=exc, chosen=to, typed=f)) from None
        raise self._redirect(f"/records/{made['resourceType']}/{made['id']}")

    def post_follow(self, req, rtype, rid, verb):
        """Follow a record, or stop: a person who may read it is told when someone else moves, comments on or changes it
        (``nova/following.py``). Back to the record."""
        me, ref = req["me"], f"{rtype}/{rid}"
        (self.hub.following.follow if verb == "follow" else self.hub.following.unfollow)(me, ref)
        raise self._redirect(self.safe_back(self.form(req).get("_back")) or self.record_href(ref))

    def _screens_row(self, me, rt, rec: dict) -> str:
        """The record's screens by name, for whoever may change them, and which of them its space chose; nothing for a record that has none
        but those built from its fields."""
        hub = self.hub
        got = hub.screens_of(rt, stored := hub.records.read(rt.id, rec["id"]) or rec) if hub.is_policy_owner(me) else {}
        if not got:
            return ""
        def said(name, sc):
            (sid, by_space), title = hub.shared_screen_of(rt, name, stored), e(sc.title or name)
            named = f'<a href="/define/screens/{e(sid)}">{title}</a>' if sid else \
                f'<a href="/define/types/{e(rt.id)}/screens/{e(sc.id)}">{title}</a>' if sc.id in rt.screens else title
            return f"<li>{e(name)}: {named}{' <span class=muted>(chosen by its space)</span>' if by_space else ''}</li>"
        return f"<tr><th>Screens</th><td><ul class='plain'>{''.join(said(n, sc) for n, sc in got.items())}</ul></td></tr>"

    def _signs_in_words(self, rt, g: dict) -> str:
        """Who signs one signature of a type, and when, as a person reads it: "A document controller signs “I approve
        this” while it is in review", never the role's id or the status's code."""
        who = " or ".join(schema.a_an(schema.mid_sentence((self.hub.db.roles.get(r) or {}).get("name") or r))
                          for r in g["roles"]) if g["roles"] else self.hub.policy_owners_words() if g.get("power") else "Anyone"
        when = (" while it is " + " or ".join(schema.mid_sentence(rt.state_label(x)) for x in g["states"])) if g["states"] else ""
        return f"{who[:1].upper()}{who[1:]} signs “{g['meaning']}”{when}"

    def _draft_name(self, me, rt, rec: dict, ref: str, st) -> str:
        """What a revision being written is called beside the one in force: "Revision 2 (draft, not in force)"."""
        word, number = self.hub.version_words(me, ref)
        return f"{word.capitalize()} {number} ({schema.mid_sentence(rt.state_label(st))}, not in force)"

    def _holds_work_on(self, me, ref: str) -> bool:
        """Whether the member has work to do on the record now: an open step is theirs (named or claimed by them, or one
        they may take), so they are shown what a draft changes as those who write it are (``Hub.holds_work_on``)."""
        return self.hub.holds_work_on(me, ref)

    def _draft_changes(self, rt, rec: dict, used: dict, unseen, values=()) -> str:
        """The fields the draft changes from the revision in force, as table rows: the old value, then the new. A
        change whose new value is the one a row above already shows (``values`` of those rows) is not said
        again: the revision's own summary and the reason it was opened often read the same."""
        lc, rows, told = rt.lifecycle, "", self.drawn_here(rt)   # (what a change of a specification does is a section of the page)
        for f in rt.fields:
            if (f["name"] in ("change_summary", "returned_because", "keeper") or f in unseen or f in told or f["type"] == "attachment"
                    or f.get("show", True) is False or f.get("by") == "workflow" or f["path"] == lc["path"]):
                continue
            had, has = self._has_value(f, used), self._has_value(f, rec)
            was = schema.get(used, schema.locate(used, f["path"], f.get("with")))
            now = schema.get(rec, schema.locate(rec, f["path"], f.get("with")))
            if (not had and not has) or was == now or (has and now in values):
                continue
            old = self._value_html(f, used) if had else '<span class="muted">nothing</span>'
            new = self._value_html(f, rec) if has else '<span class="muted">nothing</span>'
            rows += (f'<tr class="draft-change"><th>{e(f["label"])}</th><td><span class="muted">Was</span> {old}'
                     f'<br><span class="muted">Now</span> {new}</td></tr>')
        return rows

    def _draft_beside(self, me, rt, rec: dict, ref: str, st, unseen, name: str, writes: bool,
                      used: dict | None = None, changes: bool = False, main: tuple | None = None) -> str:
        """The revision being written, beside the one in force (a released document's draft): what is changing and who
        keeps it, and its own file for the people who write it: they work on that file. A reader is given the file of the
        revision in force above (``Hub.read_file``). ``changes`` (they write it, or have work on it, as the approver
        at its review has): the fields the draft changes from ``used`` (the revision in force), old value then new."""
        hub, lc = self.hub, rt.lifecycle
        shown = [f for f in rt.fields if f["name"] in ("change_summary", "returned_because", "keeper")
                 and f not in unseen and self._has_value(f, rec)]
        rows = "".join(self._kv_row(f, rec) for f in shown)
        values = [schema.get(rec, schema.locate(rec, f["path"], f.get("with"))) for f in shown]  # what is said above: once
        rows += self._draft_changes(rt, rec, used, unseen, values) if changes and used else ""
        note = ("" if writes else f'<p class="muted">Until it is {e(lc["in_use"])}, everyone works from the '
                                  f'{e(lc["in_use"])} revision above.</p>')
        file = self.files_html(me, rt, rec, ref, unseen, main=main) if writes else ""
        said = f'<p class="muted">Saved {self._at((rec.get("meta") or {}).get("lastUpdated", ""))}.</p>'
        return (f'<section class="card draft-beside" aria-label="{e(name)}"><h3>{e(name)}</h3>{said}{note}'
                + (f'<table class="kv">{rows}</table>' if rows else "") + file + '</section>')

    def _holds_others(self, rt) -> bool:
        """Whether a record of this type is there for what it holds: a space, Setup, a folder, a template or a package. That is its content."""
        return rt.id in self.hub.space_types() or is_setup_type(rt) or bool(rt.package) or self.hub.is_a(rt.id, "Folder")

    def _linked_file(self, rt, f) -> bool:
        """Whether a file is a link among the record's details, with no frame at the top of its page and no box while there is none: one
        only its workflow writes, on a record that is there for what it holds. A document's own file is its content, and is framed."""
        return f["type"] == "attachment" and schema.written_by(rt, f) == "workflow" and self._holds_others(rt)

    # the ways into a file, best first: what its button at the top of the page says, and what a link beside the file says
    WAYS = {"edit": ("Edit document", "Edit document"), "comment": ("Comment in the document", "Comment in the document"),
            "read": ("Read full screen", "Full screen")}

    def file_ways(self, rec: dict, a: dict, part: str = "") -> dict[str, str]:
        """The ways into a file of a record this reader has, on a page of its own: what its viewer gives (``"ways"`` in
        nova/hooks.py: "edit", "comment", "read"), each an address of Nova's; a PDF is read at its own address."""
        name, ctype = str(a.get("name") or a.get("title") or "file"), str(a.get("contentType") or "").split(";", 1)[0].strip().lower()
        found = hooks.viewer_for(self.hub.pack, name, ctype, part)
        got = (hooks.ask(found[0], "ways", {}, self, rec, a, kind=dict) if found else {"read": self._file_href(rec, a)} if ctype == "application/pdf" else {})
        return {k: got[k] for k in self.WAYS if isinstance(got.get(k), str) and re.match(r"/(?!/)", got[k])}

    @staticmethod
    def _file_href(rec: dict, a: dict) -> str:
        return f"/records/{urllib.parse.quote(str(rec.get('resourceType', '')))}/{urllib.parse.quote(rec['id'])}/files/{a['blob']}"

    def _ways_html(self, ways: dict[str, str], but: str = "") -> str:
        """The ways into a file, as links beside it (``but``: the one at the top of the page, said there)."""
        return "".join(f' <a href="{e(at)}">{self.WAYS[k][1]}</a>' for k, at in ways.items() if k != but)

    def main_file(self, rt, recs: list[dict], unseen=()) -> tuple[str, str, str] | None:
        """The one way into a record's file its page offers at its top: (the file, the way, its address), or None. Of its files,
        in the order they are shown (``recs``: a draft before the revision in force), the first the reader may edit, else
        comment in, else read full screen."""
        held = [(a["blob"], self.file_ways(rec, a)) for rec in recs for _, a in self._files_of(rt, rec, unseen)]
        return next(((blob, k, ways[k]) for k in self.WAYS for blob, ways in held if k in ways), None)

    def file_piece(self, rec: dict, field: str) -> str:
        """The file a field of a record holds, shown as a record's page shows it (``VIEWERS``): the piece of page for whatever
        names the field, on any type. Nothing where the field holds no file. The caller read ``rec`` as the reader may."""
        rt = self.hub.record_type(rec["resourceType"])
        return "".join(self._file_slot(rec, a) + self._unread_html(rec, a) for f, a in self._files_of(rt, rec) if f["name"] == field)

    def _files_of(self, rt, rec: dict, unseen=(), linked: bool = False):
        """(field, attachment) for each file a record holds, in the order its page shows them (but for one Details links: ``_linked_file``)."""
        for f in rt.fields:
            if f["type"] != "attachment" or f.get("show", True) is False or f in unseen or not linked and self._linked_file(rt, f):
                continue
            for v in schema.get(rec, schema.locate(rec, f["path"], f.get("with"))):
                for a in (v if isinstance(v, list) else [v]):
                    if isinstance(a, dict) and re.fullmatch(r"[0-9a-f]{64}", str(a.get("blob") or "")):
                        yield f, a

    IMAGES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
    def files_html(self, me, rt, rec: dict, ref: str, unseen=(), *, waiting: str | None = None,
                   attach_below: str = "", main: tuple | None = None, said: str = "", placed=()) -> str:
        """The record's files, shown in its page (but for one Details links: ``_linked_file``): a PDF in a frame (the file's own address, which serves a PDF inline),
        an image as an image, an office file in its viewer's frame (``VIEWERS`` in nova/hooks.py: the one the person may edit when they may
        edit it, else a read only one; where there is a viewer and it can show the file, else a box with its name, its size and
        a link to download it, with the viewer's ``without`` words), any other file as such a box. Each file once, with the ways
        into it but the one at the top of the page (``main``: ``main_file``); ``said`` (why it is not edited) beside the first
        one's name. Nothing for a
        record that holds none, unless ``waiting`` is given (a sentence on who it waits for, "" for none: the record
        page gives none, as its workflow strip says who it waits for once): then a box in place of its main file (the
        first of its attachment fields) says it is not here yet, and where the person attaches it (``attach_below``: the
        name of the page's first tab, which has the Attach form, the only place a file is attached from), or that its workflow
        makes it: the Attach form there, if any, is for another of its files. ``placed``: the fields whose file the screen
        shows in a place of its own (a viewer widget), not here."""
        out = [self._file_slot(rec, a, main[1] if main and main[0] == a["blob"] else "", "" if n else said) + self._unread_html(rec, a)
               for n, (_, a) in enumerate((f, a) for f, a in self._files_of(rt, rec, unseen) if f["name"] not in placed)]
        field = next((f for f in rt.fields if f["type"] == "attachment" and f.get("show", True) is not False and f not in unseen
                      and not self._linked_file(rt, f)), None)
        if not out and waiting is not None and field is not None and field["name"] not in placed:
            out.append(self._file_wait(me, rt, rec, field, waiting, attach_below))
        return f'<section class="rec-files" aria-label="Its file">{"".join(out)}</section>' if out else ""

    def _file_wait(self, me, rt, rec: dict, field: dict, waiting: str, attach_below: str) -> str:
        """The box in place of a file that is not here yet (``files_html``)."""
        who = (f'<p>{waiting}</p>' if waiting else
               '<p class="muted">Its workflow makes it.</p>' if not field.get("attach", True) or schema.written_by(rt, field) == "workflow" else
               f'<p class="muted">Whoever may edit it attaches the file with Attach, on the {e(attach_below)} tab below.</p>'
               if attach_below and field in self.hub.attachable(rt) and self._may_write_rec(me, rt, rec)
               else '<p class="muted">Nobody has attached it yet.</p>')
        return (f'<figure class="rec-file rec-file-box rec-file-wait"><p><b>{e(field["label"])}</b></p>'
                f'<p class="muted">It is not here yet.</p>{who}</figure>')

    def _viewer_widget(self, me, rt, widget: dict, rec: dict, unseen=(), *, attach_below: str = "") -> str:
        """A viewer widget of a record's page (``{"widget": "<connector>.viewer", "of": "file"}``, #771): the file the field
        holds, shown by that part's viewer, which asks of the record who may open, edit and comment, as it does everywhere.
        While the part isn't there, the file's name and a download. Nothing of a field the reader may not read (``unseen``)."""
        f = rt.field(widget["of"])
        if f is None or f["type"] != "attachment" or f.get("show", True) is False or f in unseen:
            return ""
        part = schema.viewer_part(widget["widget"])
        held = [a for g, a in self._files_of(rt, rec, unseen, linked=True) if g["name"] == f["name"]]
        out = [self._file_slot(rec, a, part=part) + self._unread_html(rec, a) for a in held] \
            or [self._file_wait(me, rt, rec, f, "", attach_below)]
        title = f'<h3 class="det-title">{e(widget["title"])}</h3>' if widget["title"] else ""
        return f'<section class="rec-files scr-viewer" aria-label="{e(widget["title"] or f["label"])}">{title}{"".join(out)}</section>'

    def _may_write_rec(self, me, rt, rec: dict) -> bool:
        """Whether the member may change this record now (the permission, and the state it is in: a locked one is
        not edited)."""
        lc = rt.lifecycle
        return bool(self.hub.may(me, "edit", rec, reach=self.reach_of(me))) and not (lc and schema.first(rec, lc["path"]) in lc.get("locked", []))

    def _unread_html(self, rec: dict, a: dict) -> str:
        """Under a file whose words could not be read when they were last asked for: that, when, and Try again."""
        note = self.hub.unread(a)
        if not note:
            return ""
        at = (f"/records/{urllib.parse.quote(str(rec.get('resourceType', '')))}/{urllib.parse.quote(rec['id'])}"
              f"/files/{a['blob']}/read")
        why = " because the document converter was busy" if note.get("why") == "busy" else ""
        return (f'<form method="post" action="{e(at)}" class="rec-file-unread"><p class="muted">Its words could not be read{why}, so '
                f"search and agents don't see them. Last tried {e(clock.shown(note['at'], self.hub.engine.zone()))}.</p>"
                f'<button class="btn secondary small">Try again</button></form>')

    def _file_slot(self, rec: dict, a: dict, top: str = "", said: str = "", part: str = "") -> str:
        """One file of the record, shown (``files_html``). ``top``: the way into it that is the button at the top of the page. ``said``:
        a sentence beside its name. ``part``: a viewer widget's, which shows it with that part's viewer, and while the part is not
        here as a name to download."""
        name = str(a.get("name") or a.get("title") or "file")
        ctype = str(a.get("contentType") or "").split(";", 1)[0].strip().lower()
        href = self._file_href(rec, a)
        size = a.get("size")
        kb = f' <span class="muted">{max(1, round(size / 1024))} KB</span>' if isinstance(size, int) else ""
        if part and part not in hooks.viewer_parts(self.hub.pack):
            return (f'<figure class="rec-file rec-file-box"><p class="rec-file-head"><span><b>{e(name)}</b>{kb}</span>'
                    f'{said and f"<span>{said}</span>"}<span class="rec-file-ways"> <a href="{e(href)}" download>Download</a>'
                    f'</span></p></figure>')
        found = hooks.viewer_for(self.hub.pack, name, ctype, part)  # what shows this kind of file in a frame: a module's viewer
        viewer = found[0] if found and found[1] in (found[0].get("shown") or found[0]["extensions"]) else None
        note = hooks.ask(found[0], "buttons", "", self, rec, a, kind=str) if found else ""
        head = (f'<p class="rec-file-head"><span><b>{e(name)}</b>{kb}</span>{note}{said and f"<span>{said}</span>"}<span class="rec-file-ways">'
                f'{self._ways_html(self.file_ways(rec, a, part), top)} <a href="{e(href)}" download>Download</a></span>')
        if ctype == "application/pdf":
            return (f'<figure class="rec-file">{head}</p><iframe class="doc-frame" src="{e(href)}" title="{e(name)}" '
                    f'loading="lazy"></iframe></figure>')
        if ctype in self.IMAGES:
            return f'<figure class="rec-file">{head}</p><img class="doc-image" src="{e(href)}" alt="{e(name)}"></figure>'
        if viewer:
            src = hooks.ask(viewer, "embed", None, self, rec, a, kind=str)
            if src is None:  # the viewer failed: the file is there to download
                return f'<figure class="rec-file rec-file-box">{head}</p></figure>'
            if src:
                n = next(_IDS)
                # the frame takes focus only on a click, or on Enter on "Work in the document" (the page's script holds it
                # inert until then); a link before it and one after it skip it, all of them seen only when the keyboard is on them
                refused = hooks.ask(viewer, "refused", "", self, rec, a, kind=str)
                return (f'<figure class="rec-file" data-doc>{head}</p>{refused}'
                        f'<p class="doc-skip"><a href="#doc-end-{n}">Skip the document</a> '
                        f'<button type="button" class="btn secondary" data-doc-work hidden>Work in the document</button></p>'
                        f'<div class="doc-wrap"><iframe class="doc-frame doc-office" src="{e(src)}" '
                        f'title="{e(name)}" loading="lazy" allow="clipboard-read; clipboard-write; fullscreen"></iframe>'
                        f'</div><p class="doc-skip"><a href="#tabs">Skip the document</a></p><span id="doc-end-{n}"></span></figure>')
            return (f'<figure class="rec-file rec-file-box">{head}</p><p class="muted">'
                    f'{e(viewer.get("without") or "Download the file to read it.")}</p></figure>')
        if found:  # a kind its viewer does not frame here (an old .ppt, .doc or .xls): only the ways to open it on its own page
            return f'<figure class="rec-file rec-file-box">{head}</p>{hooks.ask(found[0], "refused", "", self, rec, a, kind=str)}</figure>'
        return f'<figure class="rec-file rec-file-box">{head}</p></figure>'

    def post_override(self, req, rtype, rid):
        """Break the glass (``hub.break_glass``), then back to the record, now open, under the banner."""
        reason = str(self.form(req).get("reason") or "")
        got = self.hub.break_glass(req["me"], f"{rtype}/{rid}", reason)
        raise self._redirect(self.record_href(f"{rtype}/{rid}") if not self.is_subject_type(rtype)
                             else self.record_href(got["subject"]))

    # ------------------------------------------------------------------------------------------ one record
    def page_record_activity(self, req, rtype, rid):
        """The work section's block alone (``RecordWork._activity_html``), for the page's script to fetch while
        something its latest move set going is still open: read as the page is (the same check, and a view on the
        track as opening it is, once per visit), with an ETag of its content and 304 when it has not changed. A
        record with no such block answers an empty ``#activity``, which stops the script."""
        import hashlib
        from .server import Rendered
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        if not rt or hub.accounts_only(rtype):
            raise Invalid(f"there is no record type {rtype}")
        hub.read_record(me, ref)  # refuses as the page does
        url = e(self.record_href(ref)) if rt.part_of else f"/records/{e(rtype)}/{e(rid)}"
        body = self._activity_html(me, ref, url) or '<div id="activity"></div>'
        tag = '"' + hashlib.sha256(body.encode()).hexdigest()[:32] + '"'
        asked = (req["headers"].get("if-none-match") or "").strip()
        if asked and tag in [t.strip().removeprefix("W/") for t in asked.split(",")]:
            raise Rendered(304, "", headers={"ETag": tag})  # a 304 names the version it confirms
        return ({"Content-Type": "text/html; charset=utf-8", "ETag": tag}, body.encode())  # the script sends it back

    def files_stamp(self, me, ref: str) -> str:
        """What changes when a file of the record does: a hash of its attachment values as the member reads them. A save
        from the office editor that changed the file makes a version naming other bytes; one that changed nothing does
        not, so the stamp stays."""
        import hashlib
        rec = self.hub.read_record(me, ref)
        rt = self.hub.record_type(ref.split("/", 1)[0]) or self.hub.record_type_for_reading(ref.split("/", 1)[0])
        held = [(f["name"], schema.get(rec, schema.locate(rec, f["path"], f.get("with"))))
                for f in (rt.fields if rt else []) if f["type"] == "attachment"]
        said = json.dumps([me["id"], ref, held], sort_keys=True, default=str)
        return '"' + hashlib.sha256(said.encode()).hexdigest()[:32] + '"'

    def page_record_files_stamp(self, req, rtype, rid):
        """``files_stamp`` as an ETag, 304 when it is the one asked with: the page of a record that frames an office file
        asks while it is open, and redraws its parts when the stamp moves (``redrawOnSave``)."""
        from .server import Rendered
        tag = self.files_stamp(req["me"], f"{rtype}/{rid}")
        asked = (req["headers"].get("if-none-match") or "").strip()
        if asked and tag in [t.strip().removeprefix("W/") for t in asked.split(",")]:
            raise Rendered(304, "", headers={"ETag": tag})
        return ({"Content-Type": "text/plain; charset=utf-8", "ETag": tag, "Cache-Control": "no-store"}, b"")

    # ------------------------------------------------------------------------------------------ revisions
    @staticmethod
    def _revision_word(rt) -> str:
        """What a type calls its revisions: the label of the field that numbers them ("Revision")."""
        f = next((x for x in rt.fields if x["path"] == rt.version), None)
        return f["label"] if f else "Revision"

    @staticmethod
    def _revision_name(word: str, number) -> str:
        """"Revision 2"; the word alone for one with no number."""
        return word if number in (None, "") else f"{word} {number}"

    def _revisions_table(self, rt, ref: str, url: str, revs: list[dict], viewing: int | None = None) -> str:
        """The record's revisions as a table, newest first (``revs``: ``Hub.revisions``). ``url``: the record's page, which
        is the draft where there is one the reader is shown, else the revision in force; an earlier one has a page of its
        own. ``viewing``: the revision whose page this is (None: the record's page)."""
        word, (rtype, rid) = self._revision_word(rt), ref.split("/", 1)
        drafted = revs[0]["state"] == "draft"
        rows = []
        for x in revs:
            name = self._revision_name(word, x["number"])
            if x["state"] == "draft":
                st = rt.state_label(schema.first(x["data"], rt.lifecycle["path"]))
                href, said, tone, when = url, f"{st}, not in force", "moved", "<span class='muted'>Not released</span>"
            else:
                on_page = x["state"] == "in_force" and not drafted
                href = url if on_page else f"/records/{urllib.parse.quote(rtype)}/{urllib.parse.quote(rid)}/revisions/{x['version']}"
                said, tone = ("In force", "success") if x["state"] == "in_force" else ("Superseded", "default")
                when = self._at(x["at"])
            here = viewing is not None and viewing == x["version"]
            link = f'<a href="{e(href)}"{" aria-current=page" if here else ""}>{e(name)}</a>'
            rows.append(f'<tr><td>{f"<b>{link}</b>" if here else link}</td><td><span class="loz {tone}">{e(said)}</span></td>'
                        f'<td class="muted">{when}</td></tr>')
        return (f'<div class="tablewrap"><table class="rows revisions"><thead><tr><th>{e(word)}</th><th>State</th>'
                f'<th>Released</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>')

    def page_revision(self, req, rtype, rid, version):
        """One released revision of a record, to read: its fields and text as they were, its file (an office file in the
        office viewer, read only), and what has changed since, up to the revision in force. Nothing on it edits."""
        me, hub = req["me"], self.hub
        ref, version = f"{rtype}/{rid}", int(version)
        rt = hub.record_type(rtype) or hub.record_type_for_reading(rtype)
        if not rt:
            raise NotFound("That revision is not there.")
        revs = hub.revisions(me, ref)
        got = next((x for x in revs if x["version"] == version and x["state"] != "draft"), None)
        if not got:
            raise NotFound("That revision is not there.")
        data = got["data"]
        rt = hub.type_for(rt, data)
        hub.note_view(me, ref, how="history")
        unseen = visibility.hidden_fields(hub, me, rt, where=ref)
        word, url = self._revision_word(rt), f"/records/{urllib.parse.quote(rtype)}/{urllib.parse.quote(rid)}"
        name = self._revision_name(word, got["number"])
        force = next((x for x in revs if x["state"] == "in_force"), None)
        superseded = got["state"] == "superseded"
        said = "superseded: it is no longer in force" if superseded else "in force"
        onward = ""
        if superseded and force:
            href = url if revs[0]["state"] != "draft" else f"{url}/revisions/{force['version']}"
            onward = f' <a href="{e(href)}">Go to {e(self._revision_name(word.lower(), force["number"]))}, in force</a>'
        banner = (f'<div class="flash rev-banner" role="status"><b>{e(name)}</b> is {said}. Released {self._at(got["at"])}. '
                  f'You are reading it; it cannot be changed.{onward}</div>')
        prose = [f for f in rt.fields if f["type"] == "markdown" and f.get("show", True) is not False and f not in unseen]
        text = self._prose_html(prose, data)
        files = self._revision_files(rt, rtype, rid, data, unseen, version)
        lc = rt.lifecycle
        rows = "".join(self._kv_row(f, data) for f in rt.fields
                       if f not in unseen and f not in prose and f["type"] != "attachment" and f["path"] != lc["path"]
                       and f.get("show", True) is not False and not f.get("advanced") and self._has_value(f, data))
        details = f'<h2>Details</h2><table class="kv">{rows}</table>' if rows else ""
        changes = ""
        if superseded and force:
            diff = self._draft_changes(rt, force["data"], data, unseen)
            if diff:
                changes = (f'<h2>Changed since, up to {e(self._revision_name(word.lower(), force["number"]))}</h2>'
                           f'<table class="kv">{diff}</table>')
        body = (banner + f'<div class="rec-page">{text}{files}</div>' + details + changes
                + f'<h2>{e(word)}s</h2>' + self._revisions_table(rt, ref, url, revs, viewing=version))
        title = hub.short_title(data, seen=True)
        return self.layout(req, title, body,
                           crumbs=[*self.location_crumbs(me, rt, ref), (url, title), (None, name)],
                           subnav=self.navigator(me, rtype, ref))

    def _revision_files(self, rt, rtype: str, rid: str, data: dict, unseen, version: int) -> str:
        """The files a released revision held, each to download, and shown read only: a PDF or picture as it is, an
        office file in the office viewer's read-only session of that revision (never the record's editor)."""
        out = []
        for f in rt.fields:
            if f["type"] != "attachment" or f.get("show", True) is False or f in unseen:
                continue
            for v in schema.get(data, schema.locate(data, f["path"], f.get("with"))):
                for a in (v if isinstance(v, list) else [v]):
                    if not (isinstance(a, dict) and re.fullmatch(r"[0-9a-f]{64}", str(a.get("blob") or ""))):
                        continue
                    base = f"/records/{urllib.parse.quote(rtype)}/{urllib.parse.quote(rid)}"
                    href = f"{base}/files/{a['blob']}"
                    name = str(a.get("name") or a.get("title") or "file")
                    ctype = str(a.get("contentType") or "").split(";", 1)[0].strip().lower()
                    found = hooks.viewer_for(self.hub.pack, name, ctype)
                    viewer = frame = ""
                    if found:
                        got = hooks.ask(found[0], "revision", None, self, base, f["name"], a, version, kind=tuple)
                        viewer, frame = got if got and len(got) == 2 else ("", "")
                        if found[1] not in (found[0].get("shown") or found[0]["extensions"]):
                            frame = ""  # not framed here: only the link that opens it
                    opens = f' <a class="btn secondary" href="{e(viewer)}">Open read only</a>' if viewer else ""
                    head = (f'<figure class="rec-file"><p class="rec-file-head"><b>{e(name)}</b> '
                            f'<a href="{e(href)}" download>Download</a>{opens}</p>')
                    if ctype == "application/pdf":
                        out.append(f'{head}<iframe class="doc-frame" src="{e(href)}" title="{e(name)}" loading="lazy"></iframe></figure>')
                    elif ctype in self.IMAGES:
                        out.append(f'{head}<img class="doc-image" src="{e(href)}" alt="{e(name)}"></figure>')
                    elif frame:
                        out.append(f'{head}<div class="doc-wrap"><iframe class="doc-frame doc-office" src="{e(frame)}" '
                                   f'title="{e(name)}" loading="lazy" allow="clipboard-read; clipboard-write; fullscreen">'
                                   f'</iframe></div></figure>')
                    else:
                        out.append(f"{head}</figure>")
        return f'<section class="rec-files" aria-label="Its file">{"".join(out)}</section>' if out else ""

    def clock_here(self, me, ref: str) -> str:
        """For a space's page: what starts there by the clock and when it next does, each with "Start it now" for who may start it there.
        Empty where nothing does, or nothing whose work the reader may see there."""
        from .server import schedule_text
        rows = []
        for wf, when in space_starts.here(self.hub, me, ref):
            said = f"{e(wf.title)}: {e(schedule_text(wf.schedule))}" + (f", next {e(f'{when:%A %Y-%m-%d} at {when:%H:%M}')}" if when else "")
            if self.hub.start_offered(me, wf) and space_starts.may_start_in(self.hub, me, wf, ref):
                q = urllib.parse.urlencode({"workflow": wf.id, "space": ref})
                said += f' <a href="/start?{e(q)}" data-modal>Start it now</a>'
            rows.append(f"<li>{said}</li>")
        return ('<section class="rec-clock" aria-label="Starts by the clock"><h3>Starts by the clock here</h3>'
                f'<ul class="plain">{"".join(rows)}</ul></section>') if rows else ""

    def _clock_said(self, rt, rec: dict) -> str:
        """On a specification that names a workflow the clock starts in each space that uses it: that it will start where this is followed."""
        from .server import schedule_text
        if rt.id != specifications.WORKFLOWS:
            return ""
        return "".join(f'<div class="flash info"><p><b>{e(wf.title)}</b> starts {e(schedule_text(wf.schedule))} in each space that uses it: '
                       f'it will start in every space that follows this.</p></div>' for wf in space_starts.brings(self.hub, rec))

    def page_record(self, req, rtype, rid, kept: dict | None = None, error: Exception | None = None, member: dict | None = None):
        """``member``: of a person's page (``people_pages.py``), what it has of their account."""
        me, hub = req["me"], self.hub
        someone = rtype in hub.member_types()
        if someone and is_member_type(hub.record_type(rtype)):
            who = hub.member(rid)
        elif someone:   # named by another of the organization's types of member, or no records of them are kept
            from .server import Redirect
            raise Redirect(self.member_href(rid))
        ref = f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        retired = rt is None and hub.record_type_for_reading(rtype) is not None  # its module was removed: read, never written
        if retired:
            rt = hub.record_type_for_reading(rtype)
        if not rt:
            raise NotFound("This record is not there.")   # a type nothing has: a missing page, said without the address
        if len(hub.family(rtype)) > 1 and hub.records.read(rtype, rid) is None:  # named by a type above its own
            got = hub.resolve_ref(ref)
            if got and got != ref:
                raise self._redirect(self.record_href(got))
        try:
            stored = hub.read_record(me, ref, stored=True)
        except NotFound:   # missing, or out of their reach (told alike): said by its type, never as the address
            raise NotFound(f"That {schema.mid_sentence(rt.label)} is not there.") from None
        says = self.definition_said(req, ref) or self.module_said(req, ref)   # of the record of a definition or a module: what it says, and what may be done with it
        rec = keep.framed_for(hub, me, stored)  # an agent reads a kept-outside page's text framed; the draft is drawn beside the revision in force
        rt = hub.type_for(rt, rec)  # the moves of the workflow this record follows
        lc = rt.lifecycle
        st = schema.first(rec, lc["path"]) if lc else None
        # whoever is not shown the draft of a record being revised is told no value of it, however the page is asked for
        force = hub.in_use_version(me, ref) if lc and lc.get("in_use") and st in lc.get("revising", ()) and not hub.sees_draft(me, ref) else None
        told = {**force["data"], "meta": {**(rec.get("meta") or {}), "rows_left_out": schema.rows_left_out(force["data"])}} if force else rec
        deleted = hub.deleted_mark(rec) is not None   # deleted: read, never written, until it is restored
        may_write = False if retired or deleted else hub.may_change_members(me, ref) if someone else \
            bool(hub.may(me, "edit", rec, reach=self.reach_of(me)))
        # a draft only some people edit (its lifecycle's ``edit_by``): to the others no Edit, no live editing, no file or
        # link to add, and a line that they can comment
        barred = hub.edit_by_refusal(me, rt, ref, hub.records.read(rtype, rid) or rec) if may_write else None
        may_write = may_write and not barred
        gone_whole = bool((visibility.withheld(rec) or {}).get("whole"))
        # a record in the tree of a space: its children are under it in the left panel, each row with a "+" to add
        drawn = () if retired else hub.in_the_panel(me, rtype, ref)
        navdata = None if retired or drawn else hub.navigator(me, rtype, ref)   # the column beside any other tree (drawn below), read once
        of_views = {f"view-{v.id}": v for v in hub.record_views(me, rtype)
                    # the tab a type's default makes for what it owns repeats the tree for the types the column draws
                    if not (drawn and v.generated and v.widgets and all(w.get("type") in drawn for w in v.widgets))
                    } if not gone_whole else {}
        of_views = {**({} if gone_whole or deleted else self.space_view_tabs(me, ref)), **of_views}   # a space's own views come first
        lead = next((t for t, v in of_views.items() if v.lead), None)  # a view that leads: it is the page's content
        # the tabs of its view screen, those with something this person may read: the first is Details, the others beside it
        view = hub.screen_for(rt, "view", rec)
        unseen = visibility.hidden_fields(hub, me, rt, where=ref)  # a field of a class they may not read: no row at all
        on_screen = [] if gone_whole or req["query"].get("edit") else \
            screensmod.page_tabs(view, {f["name"] for f in [*unseen, *(f for f in rt.fields if f["type"] == "attachment"   # (a file is its content, above)
                                                                        and not self._linked_file(rt, f))]},
                                 {f["name"] for f in unseen})
        # a record being revised shows the version in force: its values, status and file are the face everyone reads; the
        # draft is beside it (``_draft_beside``). Editing it is of the draft itself.
        used = hub.in_use_version(me, ref) if lc and lc.get("in_use") and rt.layout != "page" \
            and not req["query"].get("edit") else None
        face = {**used["data"], "meta": {**(rec.get("meta") or {}), "rows_left_out": schema.rows_left_out(used["data"])}} if used else told
        locked = bool(lc and st in lc.get("locked", []))
        held = hub.package_lock(rec, rt)   # the package that locks it, while it holds what is below it (its record's own lock aside)
        lock_said = held is not None and (may_write or hub.package_told(held, me))   # said in its place: else only what any record says
        by_hand = [f["name"] for f in rt.fields if schema.filled_in_by_hand(rt, f) and visibility.may_field(hub, me, rt, f, write=True, where=ref)] \
            if may_write and not locked and held is None and not (lc and rt.is_final(st)) else []
        on_screen = [*on_screen[:1], *screensmod.saying(rt, on_screen[1:], face, by_hand)]
        tab = req["query"].get("tab") or "details"
        if tab == lead or tab not in ("details", "revisions", "signatures", "links", "history", "work", *of_views, *(t["id"] for t in on_screen[1:])):
            tab = "details"  # the lead view is above the tabs already

        # the details: its fields, as a table (the Details tab, at the bottom of the page)
        prose = [f for f in rt.fields if f["type"] == "markdown" and f.get("show", True) is not False
                 and f not in unseen]
        apart = {n for t in on_screen[1:] for n in schema.tab_names(t)}   # what a tab of its own shows is read there
        if rt.layout != "page":
            prose = [f for f in prose if f["name"] not in apart]
        empty: list = []  # read, a field with nothing in it is not a row; a required one is named once, below

        def same_place(f):  # the parent's row, when the owner's row beside it names that very record: said once, as Location
            of = rt.owner and rt.field(rt.owner["field"])
            if not (of and rt.parent == f["path"] and of is not f):
                return False
            held = lambda g: next((schema.ref_of(v) for v in schema.get(face, g["path"]) if schema.ref_of(v)), None)
            return held(f) is not None and held(f) == held(of)

        specs = [] if req["query"].get("edit") else [*specifications.fields_of(rt).values(), *self.drawn_here(rt)]   # said under "How it works", and "What it says"
        above = set() if someone else self.said_above(me, rt, face)   # (a person's card is whole)

        def row(f, twice=False):   # ``twice``: also what the header says already
            if f in prose or f in specs or f in unseen or (not req["query"].get("edit") and not schema.shows(rt, f, face)):
                return ""
            if f["type"] == "attachment" and not req["query"].get("edit") and not self._linked_file(rt, f):
                return ""  # its file is the content: listed once, there
            if not req["query"].get("edit") and same_place(f):
                return ""
            if not self._has_value(f, face) and not req["query"].get("edit"):
                if f.get("empty"):  # left empty on purpose: what that means, as the form said it
                    return f"<tr><th>{e(f['label'])}</th><td class='muted'>{e(f['empty'])}</td></tr>"
                if f.get("required") and schema.filled_in_by_hand(rt, f):  # an optional field left empty is left out
                    empty.append(f["label"])
                return ""
            if f["path"] in above and not twice and not req["query"].get("edit"):
                return ""  # the header says it; "All values" has it
            return self.wide_row(self._kv_row(f, face))
        # a page shown again after a refusal starts no frame: asked before its screen draws a picture
        again = req["_again"] = bool(error or kept or (req.get("_work") or {}).get("error"))
        listed: list = []   # the lists, boards and numbers drawn on the tab read
        # a file the screen shows in a viewer widget is there and not at the top of the page
        placed = set() if view is None or gone_whole or req["query"].get("edit") else schema.viewed(view.tabs)

        def block(widget, on_first=False):   # a Details widget: its fields, those the header says too; else other records
            if not screen_widgets.stands(hub, me, widget, rt, face):
                return ""
            if widget["widget"] == "details":
                return self._details_block(rt, widget, face, lambda f: f in specs or f in unseen or not schema.shows(rt, f, face)
                                           or (f["type"] == "attachment" and not self._linked_file(rt, f)), empty)
            if req["query"].get("edit") or gone_whole or on_first and tab not in ("details", "revisions"):
                return ""   # (worked out where it is read)
            if "of" in widget:
                attachable = may_write and not locked and held is None and not someone
                return self._viewer_widget(me, rt, widget, face, unseen,
                                           attach_below=(on_screen[0]["label"] if on_screen else "Details") if attachable else "")
            drawn = self._listing_block(req, me, rt, widget, ref, view.id)
            if widget["widget"] != "picture":   # (a picture says itself that some records may not be shown)
                listed.append(drawn)
            return drawn
        if view is not None:  # its view screen, in its order: the first tab (the others are tabs of the page: ``_screen_tab``), else all of it
            on = on_screen[:1] or view.tabs
            groups = [(t["label"], laid_rows(t, [rt.field(n) for n in t["fields"]], row, lambda w: block(w, True))) for t in on]
            fields = "".join((f"<tr><th colspan=2 scope=colgroup class='group'>{e(label)}</th></tr>"
                              if label and rows and len(on) > 1 else "") + rows for label, rows in groups)
            # a file the page links, and what a copy was made from, are not lost where no tab of its screen has a place for them: last here
            fields += "".join(row(f) for f in rt.fields if (self._linked_file(rt, f) or f["name"] == schema.COPIED_FROM) and f["name"] not in view.fields)
            plain = [rt.field(n) for n in dict.fromkeys(n for t in on for n in schema.tab_names(t))]
            fields += self._kept_words(listed)
        else:
            plain = [f for f in rt.fields if f.get("show", True) is not False and not f.get("advanced")
                     and not (f["type"] == "list" and any(g["path"] == f["path"] + ".*" for g in rt.fields))]
            fields = "".join(row(f) for f in plain if not (lc and f["path"] == lc["path"])
                             and not (f is self._flag_field(rt) and self._has_value(f, rec)))  # beside the title
        # all values: these, with what the header says and the tab leaves out (a text, a file or a table stands whole on the page
        # already), then the raw ones: a raw field another field already shows in words (its parts) is left out, as is an empty one
        # (a list is not covered: a field on its first entry leaves the others unshown)
        covered = lambda f: (not any(isinstance(v, list) for v in schema.get(told, f["path"]))
                             and any(g is not f and g["path"].startswith(f["path"] + ".") for g in rt.fields))
        all_rows = "".join(self._kv_row(f, face) for f in plain if f not in prose and f not in unseen and schema.shows(rt, f, face) and not same_place(f)
                           and f["type"] not in ("attachment", "table") and self._has_value(f, face))
        all_rows += "".join(self._kv_row(f, told, re.sub(r'\s*\(as JSON\)$', '', f['label']))
                           for f in rt.fields if f.get("advanced") and f.get("show", True) is not False
                           and f not in unseen and not covered(f) and self._has_value(f, told))
        if empty and not (lc and (st in lc.get("locked", []) or rt.is_final(st))):  # a record nobody fills now
            fields += (f"<tr><th>Not filled in</th><td class='muted'>{e(', '.join(dict.fromkeys(empty)))}</td></tr>")
        gone = visibility.withheld(rec)
        if gone and gone.get("whole"):
            fields, prose, all_rows = "", [], ""
        if someone:   # a person: their card is the first thing on the page, not a tab at its end
            member = member or self.member_parts(req, who)
            card, fields = self.member_card(fields, member["info"]), ""
        details = self.details_html(rt, rec, fields, self.people_rows(me, rt, rec, ref), all_rows, setup=self._screens_row(me, rt, rec))
        locked = bool(lc and st in lc.get("locked", []))
        # a part's actions are addressed under its owner, like its page
        url = e(self.record_href(ref)) if rt.part_of else f"/records/{e(rtype)}/{e(rid)}"
        ver = e(str((rec.get("meta") or {}).get("versionId", "")))
        editable = may_write and not locked and held is None and bool(self._editable(rt)) and not (gone and gone.get("whole"))
        # one place for a record: it is read, and an Edit button turns it into its form where it stood (?edit=1)
        editing = tab == "details" and editable and bool(req["query"].get("edit"))
        typed = (kept or {}).get("_typed") if editing else None  # a refused edit: what was typed, not what is saved
        shown = typed or rec
        refused = (f'<div class="flash error" role="alert">{self.refusal_html(error, doing="save")}</div>'
                   if error and (editing or tab == "links") and not (kept or {}).get("_ask") else "")  # a refused edit, or a refused unlink
        is_page = rt.layout == "page"
        change_kind = (editable and not editing and not rt.abstract and bool(hub.kinds_for_change(me, ref))
                       and not isinstance(hub.kind_change_refusal(me, rt, ref, hub.records.read(rtype, rid) or rec), Denied))
        edit_btn = ""  # the header's one action row (``header_actions``)
        rail: list = []
        notes: list[str] = []  # what it is, as it stands: under the workflow strip, where it is read first
        not_edited = ""  # why its state keeps it from being edited
        graphs = self._graph_panels(me, rt, rec, ref) if rt.graphs and not (gone and gone.get("whole")) else ""
        final = locked and schema.sealed(rt, st)
        if final and not editing:
            notes.append(f'<div class="flash info"><p>{e(self._a_label(rt))} that is '
                         f'<b>{e(schema.mid_sentence(rt.status_label(st)))}</b> is '
                         + 'final: nothing changes it.</p></div>')
        elif locked and not editing and not lock_said and not (permission_lines.is_standard(rec) and not permission_lines.written(hub)):  # what really changes it: a move that reopens it, not one that only moves it on
            how = schema.reopened_words(rt, st)
            not_edited = f'{e(self._a_label(rt))} that is <b>{e(schema.mid_sentence(rt.status_label(st)))}</b> is not edited. {e(how)}'  # the status's words
        stopped = hub.modules_not_running()
        owning = hub._owner_of("type", rtype) if stopped else None
        if owning in stopped:  # the module this kind of record comes from does not run: its work and actions are stopped
            notes.append(f'<div class="flash error" role="alert"><p>This {e(self._lower(rt.label))} comes from the '
                         f'<b>{e(owning.replace("-", " "))}</b> module, which is not running ({e(stopped[owning]["why"])}). '
                         f'You can read it, but its work and actions have stopped.'
                         + (f' <a href="/modules/{e(owning)}">Put it right</a>.' if hub.is_policy_owner(me) else "")
                         + '</p></div>')
        if not editing and not gone_whole and (unread := self.unread_note(me, face, ref)):
            notes.insert(0, unread)   # before all else of what it says: nobody has read it
        if (gone_note := self.deleted_note(me, rt, rec, ref)) and not editing:
            notes.insert(0, gone_note)
        elif not editing and not retired and may_write and (offered := self.offered_note(ref)):
            notes.append(offered)
        if not editing and not gone_note and (about := self.view_note(me, rt, rec)):
            notes.insert(0, about)
        if retired:
            notes.append(f'<div class="flash info"><p>This {e(self._lower(rt.label))} belongs to a module that was removed: '
                         f'it stays here to read, with its history and signatures, and can no longer be changed. A policy '
                         f'owner can install the module again.</p></div>')
        said = hub.package_words(me, ref, hub.records.read(rtype, rid) or rec, rt) if not editing else None  # the package it is in, or what it holds
        # one banner, in the words of the package's lock: what it offers, it would refuse (and to a writer, why there is no Edit). It is said
        # of a record its own state locks too: the move that reopens the record waits until the package is changed
        if lock_said and not final and not editing:
            said = hub.package_lock_words(held, me)
        if said:
            notes.append(f'<div class="flash info"><p>{e(said)}</p></div>')
        out_of_use = hub.obsolete_words(me, rt, rec) if lc and not editing else None  # out of use: since when, and by what
        if out_of_use:
            replaced = (f' by <a href="{e(self.record_href(out_of_use["by"]))}">{e(out_of_use["by_title"])}</a>'
                        if out_of_use.get("by") else "")
            notes.append(f'<div class="flash warning obsolete-note"><p><b>{e(out_of_use["label"])}{e(out_of_use["on"])}</b>{replaced}.'
                         f' Do not follow it. Its files are marked OBSOLETE when they are downloaded or printed.</p></div><div class="obsolete-mark" aria-hidden="true">OBSOLETE</div>')
        read_only = "" if may_write or locked or editing or deleted or someone or says or ref == SETUP_REF else (   # (nobody writes Setup itself: things are made in it)
            f"<p class='muted'>{e(barred)}.</p>" if barred else "<p class='muted'>You may read this record but not change it.</p>")
        attach = ""
        files = [f for f in self.hub.attachable(rt) if visibility.may_field(hub, me, rt, f, write=True, where=ref)   # a file they can write
                 and not hub.change_by_refusal(me, rt, f, stored)]
        if may_write and not locked and held is None and files and not editing and not someone:
            pick = ("".join(f'<option value="{e(f["name"])}">{e(f["label"])}</option>' for f in files))
            attach = (f'<form method="post" action="/records/{e(rtype)}/{e(rid)}/attach" '
                      f'enctype="multipart/form-data" class="card stack">'
                      f'<input type="hidden" name="_version" value="{ver}">'
                      + (f'<label>Attach as <select name="field">{pick}</select></label>' if len(files) > 1 else
                         f'<input type="hidden" name="field" value="{e(files[0]["name"])}">')
                      + f'<label>{e(files[0]["label"] if len(files) == 1 else "File")} (up to {self.hub.MAX_FILE // (1024 * 1024)} MB) '
                        f'<input type="file" name="file" required data-max-bytes="{self.hub.MAX_FILE}"></label>'
                        f'<button>Attach</button></form>')
            attach += hooks.ask(hooks.editing(self.hub.pack), "new_html", "", self, rt, rec, files, kind=str)  # a blank office file

        # what belongs to it: what is part of it, what is under it, what points at it, what it started
        belongs: list[str] = []
        adds: list[dict] = []           # what the header's "Add" offers (``record_held.to_add``)
        also: list[str] = []            # and what is added at the end of the list of what is under it
        listed_here: set[str] = set()   # the records "Linked here" lists: the lines saying what it was made for leave them out
        shown_here: set[str] = set()    # every record a list of the page shows, with its state
        read = self._page_reader()  # one read of each record for the whole page: its contents and its Linked panel share it
        beneath: set[str] = set()   # the records the section of what is under it lists, or holds folded: the Linked tab leaves them out
        container = self._holds_others(rt)
        if not editing:
            by_hand, link_adds = self.hand_links_html(me, rt, ref, url, may_write and not locked and held is None and not someone)
            belongs.insert(0, by_hand)
            if rt.is_a("Group"):   # a group's page says who is in it
                belongs.insert(1, self.group_section(me, rec))
            if someone:
                notes.insert(0, member["told"])
                belongs.insert(0, card + self.member_section(member, me, who))
            if says and says.body:   # a definition's record, or a module's: what it says is its content
                belongs.insert(0, f'<section class="definition-says" id="definition" aria-label="What it says">{says.body}</section>')
            walk = hub.under(me, ref)
            under = Beneath(self.setup_contents(me), set(walk.refs), set(), self.setup_adds(me), set(), []) if ref == SETUP_REF else self.under_section(
                req, me, rt, rec, ref, walk, contents=container, drawn=drawn, read=read)
            belongs.append(under.html)   # what is under it: for a space, a folder, a template or a package, its content
            belongs.append(self.listed_section(req, me, ref))   # and what a space lists beside that
            beneath, adds, offered = under.said, [*under.adds], set(under.kinds)
            if container or drawn:   # what the tree beside it offers on its row, first; each kind once
                kinds = list(dict.fromkeys(t for s in hub.space_types() for t in hub.outline_kinds(s)))
                on_row = {href.split("/")[2]: to_add(words.removeprefix("New "), href) for words, href in adder(self, me, kinds)({"ref": ref, "rec": rec})}
                adds = [*on_row.values(), *(x for x in adds if x["href"].split("/")[2] not in on_row)]
                offered |= set(on_row)
            sections, rail, hidden, part_adds, listed_here, held_here = (
                self.owner_sections(me, ref, drawn, container=container, beneath=beneath, offered=offered) if not is_page
                else Held("", [], 0, [], set(), set()))
            backs, listed, back_adds = self.back_sections(me, ref, offered=offered)
            adds = [*part_adds, *adds, *back_adds, *link_adds]
            listed_here |= beneath
            shown_here |= under.shown | held_here | listed
            also = [self._lower(hub.record_type(t).label) for t in under.typed]
            belongs.append(backs)
            belongs.append(self.specification_section(me, rt, ref, told, draft=used is not None and told is rec))
            belongs.append(self.started_from(me, ref, rt, skip=listed))  # what was made from it (a visit's referrals, orders)
            belongs.append(sections)
            if hidden or walk.hidden:
                belongs.append('<p class="muted">Some records are kept from you and are not shown.</p>')

        beside = self._draft_name(me, rt, rec, ref, st) if used and not editing else ""
        parts = self.record_work_parts(req, ref, rt, rec, st, url, editing=editing,
                                       in_force=lc["in_use"] if used and not editing else None, beside=beside)
        work, alerts = parts["open"], parts["alerts"]
        sigs = hub.signatures(me, ref)
        title = hub.short_title(face, seen=True)
        owner = hub.owner_of(rec)
        line, said = self.record_line(me, rt, face, ref, beside=parts["head"])
        states = [*self.state_words_of(rt, st), *(self.state_words_of(rt, lc["in_use"]) if used else []), *parts["states"]]
        heading = unsaid(title, [*states, *said])  # the strip says the state, the line under the title these facts
        frame = lambda title, actions="": self.record_frame(me, rt, rec, ref, title=title, line=line, actions=actions,  # noqa: E731
                                                            warnings=self.warnings_html(me, rt, rec, ref))
        nav = "" if drawn else self.navigator(me, rtype, ref, data=navdata)
        if not nav and not drawn and owner and not editing:  # a part is read inside its owner: the owner's sections beside it
            nav = self.part_rail(me, owner, rtype, rail, rt.label)
        if not nav and not drawn and not editing and len(rail) >= 3:  # a few sections need no column
            nav = self.owner_rail(title, rail, label=rt.label)

        if editing and not is_page:  # the form, where the page stood
            skip = hub.member_fields_kept(me, ref, rt, rec) if someone else (rt.part_of["field"],) if rt.part_of else ()
            shown = self.draft_over(me, rt, shown, req["query"])
            inputs = self._mark_refused(rt, self._inputs(rt, shown, me, "edit", skip=skip), error)
            cancel = self._cancel_to(req, url, kept)
            body = (f'{refused}{self.reached_by_editing(me, rt, ref)}<form method="post" action="{url}/edit" class="card stack editing" id="edit" data-leave-guard>'
                    f'<input type="hidden" name="_version" value="{ver}">'
                    f'<input type="hidden" name="_cancel" value="{e(cancel)}">'
                    f'{self._conflict_html(rt, rec, shown, kept or {})}{self._req_note(inputs)}{inputs}'
                    f'<div class="filters"><button class="primary">Save</button>'
                    f'<a class="btn secondary" href="{e(cancel)}">Cancel</a></div></form>')
            words = f"Editing {(not someone and hub.key_of(ref)) or title}"
            return self.layout(req, words, body, subnav=nav, frame=frame(words))
        lp = self.live_parts(req, rt, rec, ref, st, "details", may_write, locked or held is not None) if is_page and not editing else {}
        body_rec = lp.get("rec", rec)  # a page being revised: the version in use, for who only reads
        if is_page and editing:
            cancel = self._cancel_to(req, url, kept)
            body = refused + self._page_body(req, rt, shown, graphs, prose, st, url, ver, edit_btn, cancel=cancel,
                                             extra=f'<input type="hidden" name="_cancel" value="{e(cancel)}">'
                                             + self._conflict_html(rt, rec, shown, kept or {}))
            words = f"Editing {hub.key_of(ref) or hub.short_title(rec)}"
            return self.layout(req, words, body, subnav=nav, frame=frame(words))

        # the workflow strip, with the moves a person may make on it
        strip = self.workflow_strip(me, ref, rt, rec, st, url, parts) if rt.stages else ""
        # who writes or works on a revision is given its file first, then the one in force (``Hub.sees_draft``)
        drafted = bool(used) and (may_write or self._holds_work_on(me, ref))
        main = self.main_file(rt, [rec, face] if drafted and not editing else [face], unseen)
        holds_file = bool(main) or any(True for _ in self._files_of(rt, face, unseen))
        at_top = any(f["name"] not in placed for f, _ in self._files_of(rt, face, unseen))
        if not_edited and (is_page or not at_top or used and drafted):  # said beside its file, where the file is what the page shows
            notes.insert(1 if gone_note else 0, f'<div class="flash info"><p>{not_edited}</p></div>')
            not_edited = ""
        if main and main[1] == "read" and (editable or lp.get("edit")):  # there is more to do here than read it: that is beside the file
            main = None
        edit_btn = self.header_actions(me, rt, ref, rec, url, parts, editable=editable, change_kind=change_kind,
                                       aside=parts["set_aside"], edit_live=lp.get("edit"), add=self.add_control(adds, also=also, said=self.type_origin_of),
                                       sign=not sigs and not retired and self.may_sign(me, rt, rec, ref, st),
                                       file=main, holds_file=holds_file)
        if someone:
            edit_btn = member["settings"] + edit_btn
        if says:
            edit_btn = says.actions + edit_btn
        loose = ""  # work they may start and cancel, where no strip carries it
        if not rt.stages and parts["starts"]:
            loose = f'<div class="rw-starts" role="group" aria-label="Start work on it">{parts["starts"]}</div>'
        withheld = self.withheld_panel(me, rec, ref) if gone else ""

        # content: its text and contents, its file, its lead view, then what belongs to it (the comments go below the tabs)
        from .. import markup
        content: list[str] = []
        if is_page:
            text = f'<article class="page-body"{lp.get("article", "")}>' + self._prose_html(prose, body_rec) + "</article>"
            content.append(text)
        else:
            heads = [h for f in prose for v in schema.get(face, f["path"]) if isinstance(v, str)
                     for h in markup.headings(v)]
            if len(heads) >= 3:  # a long text: its contents, inline above it
                content.append("<details class='rec-toc'><summary>On this page</summary><ul class='plain toc'>" + "".join(
                    f'<li class="l{lvl}"><a href="#{e(anchor)}">{e(words)}</a></li>' for lvl, words, anchor in heads)
                    + "</ul></details>")
            content.append(self._prose_html(prose, face))
        content.append(graphs)
        if not editing and not gone_whole and not retired:
            content.append(self._clock_said(rt, rec))
        # a picture of data (``again``, above: a page shown again after a refusal has its data alone, and starts no frame)
        pictured = rt.is_a(pictures.PICTURE) and not gone_whole and not retired
        req["_pictured"] = pictured or bool(req.get("_pictured"))   # (a picture on its screen, or on a view on one of its tabs)
        if pictured:
            content.append(self.picture_html(me, rt, face, ref, live=not again))
        # a record with no file yet gets a box saying so (a page's text is its content); who it waits for is said once,
        # in the strip (or beside the title where there is none), never again in the box
        waiting = None if is_page else ""
        if used and not editing and drafted:  # writing or working on the revision: its file leads, the one in force is folded under it
            content.append(self._draft_beside(me, rt, rec, ref, st, unseen, beside, drafted, used["data"], drafted, main=main))
            in_force_file = self.files_html(me, rt, face, ref, unseen, main=main, placed=placed)
            if in_force_file:
                content.append(f'<details class="in-force-file"><summary>The {e(lc["in_use"])} revision, in force now'
                               f'</summary>{in_force_file}</details>')
        else:
            content.append(self.files_html(me, rt, face, ref, unseen, waiting=waiting,
                                           attach_below=(on_screen[0]["label"] if on_screen else "Details") if attach else "", main=main, said=not_edited,
                                           placed=placed))
            if used and not editing:  # the revision being written, beside the one in force
                content.append(self._draft_beside(me, rt, rec, ref, st, unseen, beside, drafted, used["data"], drafted, main=main))
        if lead:
            content.append(f'<section class="rec-lead" aria-label="{e(of_views[lead].title)}">'
                           f'{self.view_of_html(req, me, of_views[lead], ref, keep={"tab": lead})}</section>')
        content += belongs
        made_for = self.family_panel(me, ref, skip=listed_here)
        beside = [] if gone_whole or someone else self._beside_cards(req, me, ref, rt, told, view, unseen)
        cards = self._side_panels(req, me, ref, rt, told) + beside + ([f'<section class="side-block">{made_for}</section>'] if made_for else [])
        cards = f'<div class="rec-cards">{"".join(cards)}</div>' if cards else ""
        waiting_now = self.waiting_now(me, ref, shown_here)
        # a page framing an office file redraws its cards, tabs and file heads when a save changes the file
        # (``redrawOnSave``): the cards' place is there even while it holds none
        watch = not editing and (bool(placed) or any("doc-office" in c for c in content))   # (placed: in a tab, built below)
        content.append(f'<div data-redraw-cards>{cards}</div>' if watch else cards)
        # the comments: below the tabs (Details first), never between the content and them; a page's are with its live
        # text's other parts (``live_parts``), a record's one section: the record's and each of its documents'
        comments = lp.get("after", "") if is_page else self.comments_section(req, me, rt, rec, ref)
        content = "".join(c for c in content if c)

        # the tabs, at the bottom: Details, Revisions (of a record that has released one), Signatures, Linked, History,
        # Work and the module's other views
        # (a view Nova makes up for what the record owns is no tab: those records are a list of the page, or in the tree beside it)
        views_tabs = [(t, v.title, 0, not v.generated or bool(v.space)) for t, v in of_views.items() if t != lead]   # (a space's own three)
        # a follower's notice of a change, or a person's notice that they were mentioned (its run hangs on the
        # record), is that person's own, in their Your work: not work about the record, so not listed among its
        # work, whoever reads the tab
        runs = hub.engine.runs(mentions=ref, member=me, work=True)
        if tab == "links":   # the panel (rows, states, unlink forms) is built only when it is open; a closed tab has its count
            links_html, n_links = self._links(me, rt, told, ref, read, beneath)
        else:
            links_html, n_links = "", self._links_count(me, rt, told, ref, beneath)
        n_versions = int(str((rec.get("meta") or {}).get("versionId") or 0) or 0)
        # a count on each tab that lists things: what is in it before it is opened
        revs = hub.revisions(me, ref)
        if not any(x["state"] != "draft" for x in revs):
            revs = []
        starts = self.start_buttons(me, rtype, ref, walks=False)  # the work walking it is beside its moves
        first = on_screen[0]["label"] if on_screen else "Details"
        # one with nothing in it is left out, unless its address was asked for (as a refused unlink does)
        tabs = [(t, name, n) for t, name, n, on in [
            ("details", first, 0, True), *((t["id"], t["label"], 0, True) for t in on_screen[1:]),
            ("revisions", f"{self._revision_word(rt)}s", len(revs), bool(revs)),
            ("signatures", "Signatures", len(sigs), bool(sigs)), ("links", "Linked", n_links, bool(n_links)),
            ("history", "History", n_versions, True), ("work", "Work", len(runs), bool(runs or starts or parts["ends"])), *views_tabs]
            if on or t == tab and (revs or t != "revisions")]
        tab_name = next((name for t, name, _ in tabs if t == tab), None)
        if tab_name is None:
            tab, tab_name = "details", first
        nav_tabs = ('<nav class="tabs" id="tabs" aria-label="Sections">' + "".join(
            f'<a href="?tab={e(t)}#tabs"{" aria-current=page" if t == tab else ""}>{e(name)}{f" {n}" if n else ""}</a>' for t, name, n in tabs)
            + ("" if gone_whole or deleted or editing else self.space_new_view(me, ref)) + "</nav>")
        if tab == "details":
            panel = details + read_only + attach + parts["scratch"]  # an agent's scratchpad last: long, and folded
        elif tab in {t["id"] for t in on_screen}:
            panel = self._screen_tab(rt, next(t for t in on_screen if t["id"] == tab), face, lambda f: row(f, twice=True), empty, block=block, filled=not locked and not rt.is_final(st))
            panel += f'<p class="muted small">{KEPT_SAID}</p>' if listed else ""
        elif tab == "revisions":
            panel = self._revisions_table(rt, ref, html.unescape(url), revs)
        elif tab in of_views:  # a view's tab is the view
            panel = self.space_view_html(req, me, of_views[tab]) if of_views[tab].space else self.view_of_html(req, me, of_views[tab], ref, keep={"tab": tab})
        elif tab == "signatures":
            panel = self._signatures_panel(me, rt, rec, ref, st, None if typed else kept, error)
        elif tab == "links":
            panel = links_html
        elif tab == "history":
            panel = parts["recap"] + self._history_panel(me, rt, ref, req["query"])
        else:
            panel = self.work_rows(req, me, ref, runs) if runs else "<p class='muted'>No work about this record yet. Moving it along, or starting work on it, shows up here.</p>"
            if starts:
                panel += f"<div class='starts' role='group' aria-label='Start work'>{starts}</div>"
            if parts["ends"]:
                panel += f"<div class='rw-ends'>{parts['ends']}</div>"
        tabbed = (f'{nav_tabs}<h2 class="visually-hidden">{e(tab_name)}</h2>'
                  f'<div class="rec-tab" id="tab-{e(tab)}">{panel}</div>')

        # the page: header, strip, what waits now on what it holds, content, tabs, comments: one column, no side
        if is_page:
            bar = self._page_bar(rt, body_rec, st, prose, False, url, "")
            head_ = alerts + bar + "".join(notes) + strip + loose + lp.get("banner", "")
        else:
            head_ = alerts + strip + loose + "".join(notes)
        # a refusal, alerts, the strip with its moves, what waits now, the content, the step to do under it, the tabs, the comments
        watching = (f' data-files-watch="/records/{e(rtype)}/{e(rid)}/files-stamp" '
                    f'data-files-stamp="{e(self.files_stamp(me, ref))}"') if watch else ""
        body = (refused + head_ + withheld + waiting_now + f'<div class="rec-page" id="content"{watching}>{content}</div>' + work + tabbed
                + comments + ("" if again else self.picture_scripts(req)))
        heading = unsaid(hub.short_title(rec), [*states, *said]) if is_page else heading
        page = self.layout(req, heading, body, subnav=nav, frame=frame(heading, edit_btn), scripts=says.scripts if says else ())
        return page if again else self.pictured(req, page)

    @staticmethod
    def _outward(link) -> str:
        """A link to a page outside Nova a module's panel gives (``{"href", "text"}``), opened in a new tab; only an
        http or https address with a host is drawn, as a link and never as a bare string."""
        href = str((link or {}).get("href") or "") if isinstance(link, dict) else ""
        parts = urllib.parse.urlsplit(href)
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
            return ""
        return (f'<a class="sp-out" href="{e(href)}" target="_blank" rel="noopener noreferrer">'
                f'{e(str(link.get("text") or href))}<span aria-hidden="true"> ↗</span>'
                f'<span class="visually-hidden"> (opens in a new tab)</span></a>')

    def _tags(self, tags) -> str:
        return "".join(f'<span class="loz {self.TONE_CLASS.get(str(t.get("tone") or ""), "default")}">'
                       f'{e(str(t.get("text") or ""))}</span> ' for t in tags or [] if isinstance(t, dict) and t.get("text"))

    def _connector_found(self, cid: str) -> str:
        """For an installed connector that edits files: whether it found its server, where, and what is missing if not."""
        for key, spec in hooks.editors(self.hub.pack):
            if hooks.part_of(key) != cid or not spec.get("found"):
                continue
            if got := hooks.ask(spec, "found", None, self.hub, kind=tuple):
                return (f'<div class="flash {"info" if got[0] else "warning"}" role="status" id="found"><p><b>'
                        f'{"Server found." if got[0] else "No server found."}</b> {e(got[1])}</p></div>')
        return ""

    def _connector_shows(self, req, pid: str, got: dict) -> str:
        """What an installed connector's panel shows from the service it reaches: ``frame`` (``{"src", "title"}``) and ``image``
        (``{"src", "alt"}``), each only at an address the connector declares (``connectors.sources``, of what is in force).
        The page's policy is widened by those, and only where one is drawn (``pictured``). Nothing for any other panel, and
        nothing on a page shown again after a refusal, which has no policy."""
        c = next((m for m in self.hub.pack.modules if m.id == pid.partition(".")[0] and m.kind == "connector"), None)
        if c is None or req.get("_again"):
            return ""
        allowed = connectors.sources(c, connectors.settings(self.hub.pack, c.id))
        out = []
        for key, tag in (("frame", "iframe"), ("image", "img")):
            x = got.get(key)
            src = str(x.get("src") or "") if isinstance(x, dict) else ""
            if connectors.origin_of(src) not in allowed:
                continue
            req.setdefault("_reaches", set()).update(allowed)
            out.append(f'<iframe class="sp-frame" src="{e(src)}" title="{e(str(x.get("title") or got["title"]))}" loading="lazy" '
                       f'sandbox="allow-scripts allow-same-origin allow-forms allow-popups" '
                       f'style="width:100%;height:16rem;border:0"></iframe>' if tag == "iframe" else
                       f'<img class="sp-image" src="{e(src)}" alt="{e(str(x.get("alt") or ""))}" style="max-width:100%">')
        return "".join(out)

    def _side_panels(self, req, me, ref: str, rt, rec) -> list[str]:
        """The side panels the organization's modules give a record's page (``PANELS``, nova/pack.py), each a side-block
        section, for a record whose type is the panel's ``of`` or under it. ``show(hub, member, ref, record)`` reads as
        the member may and returns None (no panel) or what it says, all of it plain text that is escaped here::

            {"title", "tags": [{"text", "tone"}], "lines": [text], "link": {"href", "text"}, "links": [{"href", "text"}],
             "page": "<module>.<name>",
             "rows": [{"ref", "text", "tags", "detail", "link"}], "copy": [{"label", "text"}], "note": text | [text]}

        ``page`` names a page of the module's own (``PAGES``): a link to it is drawn for a person who may use it;
        ``frame`` and ``image`` are a connector's only (``_connector_shows``);
        ``tags`` are lozenges (``tone`` as a state's: waiting, active, attention, done, ended); a row's ``ref`` makes
        its text a link to that record's page, and it is left out for a reader who may not open the record; ``link`` (and each of ``links``) is a page outside Nova, opened in a new tab; ``copy`` is a
        button that puts its text on the clipboard, with the text shown beside it. A panel whose code fails is left
        out, and the page still opens."""
        out, panels = [], sorted((getattr(self.hub.pack, "panels", None) or {}).items())
        rec = visibility.told(self.hub, me, rec, self.reach_of(me)) if any(rt.is_a(spec["of"]) for _, spec in panels) else rec
        for pid, spec in panels:
            if not rt.is_a(spec["of"]):
                continue
            try:
                got = spec["show"](self.hub, me, ref, rec)
            except Exception:  # noqa: BLE001 - a module's panel never stops the page opening
                log.exception("the side panel %s failed on %s", pid, ref)
                continue
            if not isinstance(got, dict) or not got.get("title"):
                continue
            html_ = [f'<h2>{e(str(got["title"]))}</h2>']
            if got.get("tags"):
                html_.append(f'<p class="sp-tags">{self._tags(got["tags"])}</p>')
            if got.get("link"):
                html_.append(f'<p>{self._outward(got["link"])}</p>')
            html_ += [f'<p>{out_}</p>' for out_ in (self._outward(x) for x in got.get("links") or []) if out_]
            html_ += [f'<p class="sp-line">{e(str(t))}</p>' for t in got.get("lines") or [] if t]
            if got.get("page"):   # a page of a module's own (PAGES) the person may use, named by its id
                html_ += [f'<p><a href="{e(l["href"])}">{e(l["text"])}</a></p>'
                          for l in self.pack_page_links(me, page=str(got["page"]))]
            rows = []
            for r in got.get("rows") or []:
                if not isinstance(r, dict) or "/" in str(r.get("ref") or "") and not self._told_of(me, str(r["ref"])):
                    continue
                text = e(str(r.get("text") or ""))
                if r.get("ref") and "/" in str(r["ref"]):
                    text = f'<a href="{e(self.record_href(str(r["ref"])))}">{text}</a>'
                detail = f'<br><span class="muted small">{e(str(r["detail"]))}</span>' if r.get("detail") else ""
                link = self._outward(r.get("link")) if r.get("link") else ""
                rows.append(f'<li>{text} {self._tags(r.get("tags"))}{detail}'
                            + (f'<br><span class="small">{link}</span>' if link else "") + "</li>")
            if rows:
                html_.append(f'<ul class="plain sp-rows">{"".join(rows)}</ul>')
            for c in got.get("copy") or []:
                if isinstance(c, dict) and c.get("text"):
                    html_.append(f'<p class="sp-copy"><button type="button" class="btn" data-copy="{e(str(c["text"]))}">'
                                 f'{e(str(c.get("label") or "Copy"))}</button> <code>{e(str(c["text"]))}</code></p>')
            notes = got.get("note") if isinstance(got.get("note"), list) else [got.get("note")]
            html_ += [f'<p class="muted small sp-note">{e(str(n))}</p>' for n in notes if n]
            html_.append(self._connector_shows(req, pid, got))
            out.append(f'<section class="side-block side-panel">{"".join(html_)}</section>')
        return out

    def _page_bar(self, rt, rec, st, prose, editing, url, edit_btn, cancel: str | None = None) -> str:
        """A type with ``layout = "page"``: the bar above its text holds what can be done: the page's sections, and
        Follow, Export and Edit; while it is edited in place, that it is being edited and Save and Cancel. What the
        page is (its fields, version, signatures) is in the Details tab, and its moves are on the workflow strip."""
        from .. import markup
        lc = rt.lifecycle
        if editing:
            meta = ['<span class="lozenge editing-flag">Editing</span>'] + ([self._state_loz(st, rt)] if lc else [])
            controls = (f'<span class="grow"></span><a class="btn secondary" href="{e(cancel or url)}">Cancel</a>'
                        f'<button class="primary">Save</button>')
        else:
            meta = []
            heads = [h for f in prose for v in schema.get(rec, f["path"]) if isinstance(v, str)
                     for h in markup.headings(v)]
            toc = ('<details class="menu-pop"><summary class="btn secondary">On this page</summary>'
                   '<ul class="plain toc">' + "".join(f'<li class="l{lvl}"><a href="#{e(a)}">{e(w)}</a></li>'
                                                      for lvl, w, a in heads) + "</ul></details>") if len(heads) >= 3 else ""
            if not toc and not edit_btn:
                return ""  # nothing to hold: the header has the actions
            controls = f'<span class="grow"></span>{toc}{edit_btn}'
        return (f'<div class="page-bar">' + (f'<div class="page-meta">{"".join(meta)}</div>' if meta else "")
                + f'<div class="page-controls">{controls}</div></div>')

    def _page_body(self, req, rt, rec, graphs, prose, st, url, ver, edit_btn, cancel: str | None = None,
                   extra: str = "") -> str:
        """A page being edited: the page itself is its editor, where it stood, with Save and Cancel in the bar."""
        me = req["me"]
        bar = self._page_bar(rt, rec, st, prose, True, url, edit_btn, cancel)
        fields = [f for f in self._editable(rt) if not self._is_moved_field(rt, f)]   # where it is kept is moved, not edited
        page_title = rt.base_field("title")
        title_f = next((f for f in fields if page_title and f["name"] == page_title["name"]), None)
        texts = [f for f in fields if f["type"] == "markdown"]
        others = [f for f in fields if f is not title_f and f not in texts]
        need = any(f.get("required") and not schema.first(rec, f["path"]) for f in others)
        return (f'<form method="post" action="{url}/edit" class="page-edit" id="edit" data-leave-guard>'
                f'<input type="hidden" name="_version" value="{ver}">{extra}{bar}{graphs}'
                + (f'<div class="page-title-field">{self._input(title_f, rec, me)}</div>' if title_f else "")
                + (f'<details class="page-details"{" open" if need else ""}><summary>Page details</summary>'
                   f'<div class="page-details-grid">{"".join(self._form_input(rt, f, rec, me) for f in others)}</div></details>'
                   if others else "")
                + f'<div class="page-text">{"".join(self._input(f, rec, me) for f in texts)}</div></form>')

    def _sits_under(self, rt, parent: dict) -> bool:
        """Whether a record of the type ``rt`` may sit under ``parent`` (a record): its parent field points at the
        parent's type or a type above it (in a tree of several kinds, one kind need not take every other)."""
        prt = self.hub.record_type(parent.get("resourceType") or "")
        f = rt.field(rt.parent) if rt is not None and rt.parent else None
        return bool(f and prt is not None and any(prt.is_a(x) for x in f["target"]))

    def open_to_add(self, rt, rec: dict, **lock) -> bool:
        """Whether a record takes new work under it or in it (``Hub.open_to_add``): the record page's own buttons and every "+" of a tree ask this."""
        return self.hub.open_to_add(rt, rec, **lock)

    def navigator(self, me, rtype: str, ref: str | None = None, data: dict | None = None) -> str:
        """The second column beside a page of a tree that no space holds (what spaces hold is in the left panel): every top page as a
        node, drawn by the one class every tree is drawn with (``outline.Tree``): the current record marked, its way open (and it, if it
        holds some), the others folded, a "+" on each row that takes something, Expand all and Collapse all, and "+ New" for what goes in
        the open record. It reads without the script (``<details>``)."""
        nav = data or self.hub.navigator(me, rtype, ref)
        if not nav:
            return ""
        hub, label, rtype = self.hub, nav["label"], nav["type"]
        nodes = nodes_of_rows(self, nav["rows"])
        adds = adder(self, me, hub.tree_types(rtype), by_owner=False)
        counted(nodes)
        here = self._node_of(nodes, ref) if ref else None   # the record that is open, if it takes something: what its own "+" offers
        inside = adds(here) if here else []
        menu = (f'<details class="menu-pop nav-new"><summary class="btn subtle" aria-label="Add">+ New</summary><ul class="nav-menu">'
                f'<li class="nav-head">In {e(hub.title(here["rec"]))}</li>' + "".join(f'<li><a href="{e(href)}" data-modal>{e(words)}</a></li>' for words, href in inside)
                + '</ul></details>') if inside else ""
        some = any(n["kids"] for n in nodes)
        bar = f'<div class="ot-bar">{CONTROLS if some else ""}{menu}</div>' if some or menu else ""
        tree = Tree(self, nodes, current=ref, adds=adds, opened=(nav["top"],) if nav["top"] else (), me=me)
        tops = "".join(tree.draw(n) for n in nodes) or '<li class="ot-empty">None yet</li>'
        return (f'<nav class="subnav" aria-label="{e(label)} and pages"><div class="treenav">'
                f'<div class="otree ot-nav ot-still" data-tree="{e("nav:" + rtype)}"{tree.attrs()}>{bar}'
                f'<ul class="ot-list ot-top" aria-label="{e(label)}">{tops}</ul></div></div></nav>')

    @staticmethod
    def _node_of(nodes: list[dict], ref: str) -> dict | None:
        """The node of a tree (``outline.Tree``'s) that is the record ``ref``, at any depth, or None."""
        for n in nodes:
            if n["ref"] == ref:
                return n
            if found := RecordPages._node_of(n["kids"], ref):
                return found
        return None

    def offered_in(self, rt, place: dict, places=None) -> bool:
        """Whether a record of the type ``rt`` is offered in ``place`` (a record that may own it, or a folder in one): the space it is in
        offers the type (``Places.not_offered``, which the server asks too), and the type's ``offered_in`` holds for the record at the
        top of the place's owners (the place itself when it has none), which is an offer only: the server does not refuse for it.
        ``places``: an index for a page that asks of many."""
        if (places or self.hub.places()).not_offered(rt, f"{place['resourceType']}/{place['id']}"):
            return False
        cond = rt.doc.get("offered_in")
        if not cond:
            return True
        top = place
        for _, owner in self.hub.owners_up(place):
            top = owner or top
        top_rt = self.hub.record_type(top.get("resourceType") or "")
        if top_rt is None:
            return False
        return schema.expr.holds(cond, schema.check_context(top_rt, top, self.hub.engine.now().date().isoformat()))

    def _owned_in(self, rt, owner: dict) -> bool:
        """Whether a record of the type ``rt`` may be owned by ``owner`` (a record): its type is, or is under, one the
        type's owner names."""
        ort = self.hub.record_type(owner.get("resourceType") or "")
        return bool(rt is not None and rt.owner and ort is not None and any(ort.is_a(x) for x in rt.owner["target"]))

    def _kind_badge(self, rtype: str, r: dict) -> str:
        """In a tree of several types, a record of another type than the tree's carries its type's name."""
        t = r.get("resourceType")
        if not t or t == rtype:
            return ""
        other = self.hub.record_type(t)
        return f' <span class="kind-badge">{e(other.label if other else t)}</span>' if other else ""

    def _tree_tip(self, r: dict, kind: bool = False, key: str = "") -> str:
        """The tooltip of a row in a tree of pages: its full title (a narrow column cuts it short) and, for a kind with
        a lifecycle, where it stands, in that kind's own words ("Topics: November 2026 (Closed)"). It says what
        the reader may see in the row already: the status only when the record gave it to them. ``kind``: and the
        record's type's name last. ``key``: and its key first (a narrow column leaves the key out of the row)."""
        rt = self.hub.record_type(r.get("resourceType") or "")
        title = (key + " " if key else "") + self.hub.title(r)
        lc = getattr(rt, "stages", None)
        st = schema.first(r, lc["path"]) if lc else None
        tail = f" ({rt.state_label(st)})" if st else ""
        return f' title="{e(title + tail + (f" · {rt.label}" if kind and rt is not None else ""))}"'

    def _signed_outcome(self, s: dict) -> str:
        """The way a signed decision went, in words: on a workflow written as states and edges, its edge's label
        ("Report and close"), never its id; else the outcome made readable."""
        run = self.hub.db.runs.get(s.get("run")) if s.get("run") else None
        try:
            wf = self.hub.workflow_of(run)[0] if run else None
        except Exception:  # noqa: BLE001 - a workflow since removed: the outcome as it was recorded
            wf = None
        step = next((x for x in (wf.steps if wf else []) if x.id == s.get("step")), None)
        return self.outcome_word(step, s["outcome"]) if step else self.human(s["outcome"])

    def _signs_now(self, me, rt, ref: str, st) -> tuple[list[dict], list[tuple[dict, str]]]:
        """The signatures of a type a member may put on a record now, by its state and their roles, and those someone who took
        part in it is kept from, each with why."""
        mine = [g for g in rt.signatures if not g.get("power") and (not g["states"] or st in g["states"])
                and (not g["roles"] or set(g["roles"]) & set(me["roles"]) or self.hub.key_for(me, g["roles"]))]
        kept_off = [(g, why) for g in mine if (why := self.hub.not_by_refusal(g.get("not_by"), me, ref))]
        return [g for g in mine if g not in [k for k, _ in kept_off]], kept_off

    def may_sign(self, me, rt, rec: dict, ref: str, st) -> bool:
        """Whether the Signatures tab has its form for a member now: a person, a record that is not deleted, and a signature its
        type leaves to them (one of a meaning of their own where it names none)."""
        rt = self.hub.signing_type(rt.id, rec)
        return me["kind"] == "person" and not self.hub.deleted_mark(rec) and (not rt.signatures or bool(self._signs_now(me, rt, ref, st)[0]))

    def _signatures_panel(self, me, rt, rec, ref, st, kept: dict | None = None, error: Exception | None = None) -> str:
        kept = kept or {}
        hub = self.hub
        sigs = hub.signatures(me, ref)
        told = {ev["seq"] for ev in visibility.Viewer(hub, me).found(hub.db.events.find({"_id": {"$in": [s["seq"] for s in sigs]}}))} if sigs else set()

        def row(s):
            # the decision signed, in its own words as the work says it ("decided <b>Approve</b>"), never a tag
            decided = (f' · decided <b>{e(self._signed_outcome(s))}</b> '
                       f'<a href="{e(self.run_href(s["run"]))}">in the work</a>' if s.get("outcome") else "")
            # what the signature covers, tied to what was signed: this version, or the one signed and what changed
            # after it ("Signed version 3, before Lines changed")
            covers = e(hub.signed_covers(me, ref, s))
            if not s["valid"]:
                covers += ' <span class="loz removed">does not verify</span>'
            at = f'<a href="/track/{s["seq"]}">#{s["seq"]}</a>' if s["seq"] in told else f'#{s["seq"]}'
            return (f'<tr><td>{self.who(s["by"])}</td><td>“{e(s["meaning"] or "")}”{decided}</td>'
                    f'<td>{e(hub.version_words(me, ref, s["version"], signed=True)[1])}</td><td>{covers}</td>'
                    f'<td class="muted">{self._at(s["at"])}</td><td>{e(s["comment"])}</td>'
                    f'<td>{at}</td></tr>')
        rows = "".join(row(s) for s in sigs)
        word = hub.version_words(me, ref)[0]   # "revision" where the type numbers its revisions, else "version"
        out = [(f"<div class='tablewrap'><table><tr><th>Who</th><th>Meaning</th><th>{word.capitalize()}</th><th>Covers</th><th>When</th>"
                "<th>Comment</th><th>Track</th></tr>" + rows + "</table></div>") if sigs else
               "<p class='muted'>No one has signed this record yet. A move that needs a signature asks for it.</p>"]
        if me["kind"] != "person":
            out.append("<p class='muted'>Only people sign records.</p>")
            return "".join(out)
        if hub.deleted_mark(rec):
            return "".join(out)
        open_work = [r for r, _ in self.open_runs(me, ref) if not r.get("resting")]  # its own, not what read it
        if open_work:
            out.append('<div class="flash warning"><p><b>There is open work on this record.</b> A review, decision or '
                       'approval is made in that work, not by signing here: a signature on the record does not '
                       'complete it.</p><ul class="plain">' + "".join(
                           f'<li><a href="{e(self.run_href(r))}">{e(self.hub.run_title(me, r))}</a></li>' for r in open_work) + "</ul></div>")
        rt = hub.signing_type(rt.id, rec)
        if rt.signatures:
            open_, kept_off = self._signs_now(me, rt, ref, st)
            off = "".join(f"<p class='muted'>You do not sign it “{e(g['meaning'])}”: {e(why)}.</p>"
                          for g, why in kept_off)
            if not open_:
                need = "; ".join(self._signs_in_words(rt, g) for g in rt.signatures)
                out.append(off or f"<p class='muted'>You cannot sign it now. It is signed: {e(need)}.</p>")
                return "".join(out)
            out.append(off)
            choice = "".join(
                f'<label class="radio"><input type="radio" class="opt-input" name="meaning" value="{e(g["meaning"])}" required'
                f'{" checked" if len(open_) == 1 or kept.get("meaning") == g["meaning"] else ""}> “{e(g["meaning"])}”'
                + (f' <small>moves it to {e(g["moves_to"])}</small>' if g.get("moves_to") else "")
                + "</label>" for g in open_)
            meaning = f'<fieldset class="choices options"><legend>What your signature means</legend>{choice}</fieldset>'
        else:
            meaning = ('<p class="muted">This type of record has no set signatures. You may sign it with a meaning '
                       'of your own; it is recorded and bound to this version, and it starts no work.</p>'
                       '<label>What your signature means *<input name="meaning" required value="'
                       + e(str(kept.get("meaning", ""))) + '"></label>')
        err = (f'<div class="error" role="alert">{self.refusal_html(error, "Not signed: ")}<p>What you typed is kept '
               f'below.</p></div>' if error is not None else "")
        out.append(f'<h2>Sign this version</h2>{err}<form method="post" action="/records/{e(rt.id)}/{e(rec["id"])}/sign" '
                   f'class="card stack"><input type="hidden" name="seen" value="{hub._record_digest(rec)}">{meaning}<label>Comment<textarea name="comment" rows="2">{e(str(kept.get("comment", "")))}</textarea></label>'
                   f'<p class="sign">Signing is your electronic signature. It covers this version of the record; if the '
                   f'record changes, the signature stays but no longer covers it.</p>{self._sign_prompt(me)}'
                   f'<button class="primary">Sign</button></form>')
        return "".join(out)

    def hand_links_html(self, me, rt, ref: str, url: str, may: bool) -> tuple[str, list[dict]]:
        """The links a person makes by hand on this record (its type's ``[[link]]``): a list for each that has any, with what it
        links to (and the state that record is in) and Unlink on each; and, for the page's "Add", a way to link while there is
        room for another."""
        have, out, adds = self.hub.hand_links(me, ref) if rt.links else {}, [], []
        for x in rt.links:
            now = have.get(x["rel"], [])
            if may and (x["many"] or not now):
                adds.append(to_add(a_an(self._link_noun(x)), f'{html.unescape(url)}/link?rel={urllib.parse.quote(x["rel"])}', self._lower(x["label"]), "Link"))
            if now:
                rows = [self.held_row(self.record_link(to), "", self._link_state(me, to)
                                      + (f' {self._unlink_form(me, f"{url}/unlink", x["rel"], ref, to, x["label"])}' if may else "")) for to in now]
                out.append(self.held_list(x["label"], len(now), self.held_rows(rows, ("Record", "Date", "Status")), cls="hand-link"))
        return f'<div class="hand-links" id="links">{"".join(out)}</div>' if out else "", adds

    def _link_state(self, me, ref: str, read=None) -> str:
        """The state the record a link points at is in, as a lozenge ("" for one with no lifecycle or out of reach)."""
        t, _, rid = ref.partition("/")
        rt = self.hub.record_type(t)
        if not rt or not rt.lifecycle or not self._may_read(me, t):
            return ""
        rec = self._seen(me, ref, read)
        if not rec:
            return ""
        rt = self.hub.as_held(rt, rec)
        return self._state_loz(schema.first(rec, rt.lifecycle["path"]), rt)

    def _unlink_form(self, me, action: str, rel: str, frm: str, to: str, label: str, back: str = "", read=None) -> str:
        """Unlink, asking first (``data-confirm``): the link of ``rel`` from ``frm`` to ``to``, posted to the page
        ``action`` of either record (``back``: where to come back to; ``read``: as ``record_link``)."""
        def name(ref):
            rec = self._seen(me, ref, read)
            return self.hub.short_title(rec) if rec else (self._lower(self.hub.record_type(ref.split("/", 1)[0]).label)
                                                          if self.hub.record_type(ref.split("/", 1)[0]) else ref)
        return (f'<form method="post" action="{e(action)}" class="inline">'
                f'<input type="hidden" name="rel" value="{e(rel)}"><input type="hidden" name="to" value="{e(to)}">'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "")
                + f'<button class="subtle small" data-confirm="Unlink {e(name(frm))} from {e(name(to))}?" '
                f'aria-label="Unlink this from {e(label.lower())}">Unlink</button></form>')

    def _link_noun(self, x) -> str:
        """What a link links to, as a noun: its one type's label, or "record" for several."""
        if x["to"] and all(t != "*" and self.hub.is_a(t, "Document") for t in x["to"]):
            return "controlled document"  # a link to a document (any kind of one): the document control's words
        kinds = self.hub.concrete(x["to"])
        rt = self.hub.record_type(kinds[0]) if len(kinds) == 1 else None
        return self._lower(rt.label) if rt else "record"

    def _link_choices(self, me, rt, ref: str, x, q: str = "") -> list[tuple[str, str]]:
        """What a link may point at, for its picker: the records of its types the member may read (those whose words
        have ``q``), less those in a state it refuses; those of the same owner only when the link says ``same_owner``
        (a referral's results are its client's)."""
        hub = self.hub
        owner = hub.owner_of(hub.records.read(*ref.split("/", 1)) or {}) if x.get("same_owner") else None
        taken = set(hub.hand_links(me, ref).get(x["rel"], []))
        out = []
        for t in hub.concrete(x["to"]):
            ort = hub.record_type(t)
            if not ort or not self._may_read(me, t):
                continue
            refused = list(x.get("refuse_states") or []) if ort.lifecycle else []
            if owner:
                refs = [r["from_ref"] for r in hub.db.links.find(
                    {"to_ref": owner, "from_ref": {"$regex": f"^{re.escape(t)}/"}}, fields=["from_ref"])]
                recs = hub.within_reach(me, hub.without_gone(r for r in (hub.records.read(*r.split("/", 1))
                                                                         for r in dict.fromkeys(refs)) if r))
                if q:
                    recs = [r for r in recs if fold(q) in fold(hub.labelled(r))]
            else:   # as any search of theirs: by the words of what they may read
                gone = {"$not": [{"$in": [f"$data.{ort.lifecycle['path']}", refused]}]} if refused else None
                recs = hub.search_records(me, t, limit=PICK, text=q or None, match=gone, kinds=False)   # refused states left out in the query
            for r in recs:
                key = f"{t}/{r['id']}"
                st = schema.first(r, ort.lifecycle["path"]) if ort.lifecycle else None
                if key != ref and key not in taken and (st is None or st not in refused):
                    out.append((key, f"{ort.label}: {hub.labelled(r)}"))
        return out[:PICK * 2]

    def page_link(self, req, rtype, rid, kept: dict | None = None, error: Exception | None = None):
        """Link this record to another, by one of the links its type allows."""
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        if not rt:
            raise Invalid(f"there is no record type {rtype}")
        rec = hub.read_record(me, ref)
        k = kept or {}
        rel = str(k.get("rel") or req["query"].get("rel") or "")
        x = next((x for x in rt.links if x["rel"] == rel), None)
        if x is None:
            raise Invalid(f"{a_an(schema.mid_sentence(rt.label))} has no link {rel!r} made by hand")
        url = e(self.record_href(ref)) if rt.part_of else f"/records/{e(rtype)}/{e(rid)}"
        err = ""
        if error is not None:
            err = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>'
        q = str(req["query"].get("q") or "").strip()
        choices = self._link_choices(me, rt, ref, x, q)
        cur = str(k.get("to") or "")
        owner = hub.owner_of(rec) if x.get("same_owner") else None
        search = (f'<form method="get" action="{url}/link" class="filters" role="search"><input type="hidden" name="rel" '
                  f'value="{e(rel)}"><label>Find <input type="search" name="q" value="{e(q)}" '
                  f'placeholder="a word of its title"></label><button class="secondary">Search</button></form>')
        if choices:
            opts = "".join(f'<option value="{e(v)}"{" selected" if v == cur else ""}>{e(lbl)}</option>'
                           for v, lbl in choices)
            pick = (f'<label>{e(x["label"])} <select name="to" required><option value=""></option>{opts}</select>'
                    + (f'<small class="muted">{e(x["help"])}</small>' if x.get("help") else "") + "</label>")
        else:
            pick = (f'<p class="muted">There is nothing to link {"matching " + e(q) if q else "yet"}: no {e(self._link_noun(x))} '
                    f'{"of the same " + e(hub._label_of(owner.split("/", 1)[0])) if owner else ""} you may read.</p>'
                    f'<label>Or its address (Type/id) <input name="to" value="{e(cur)}" required '
                    f'pattern="[A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_.\\-]+"></label>')
        noun = self._link_noun(x)
        body = (f'<div data-modal-body>{err}{search}<form method="post" action="{url}/link" class="card stack" id="link">'
                f'<p class="muted">{e(hub.short_title(rec))}</p>'
                f'<input type="hidden" name="rel" value="{e(rel)}">{pick}'
                f'<div class="filters"><button class="primary">Link</button>'
                f'<a class="btn secondary" href="{url}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, f"Link {a_an(noun)}", body,
                           crumbs=[*self.location_crumbs(me, hub.record_type(rtype), ref),
                                   (self.record_href(ref), hub.short_title(rec)), (None, f"Link {a_an(noun)}")])

    def post_link(self, req, rtype, rid, verb):
        from .server import Rendered
        me = req["me"]
        f = {k: (v[0] if isinstance(v, list) else v) for k, v in self.form(req).items()}
        ref = f"{rtype}/{rid}"
        rel, to = str(f.get("rel") or ""), str(f.get("to") or "").strip()
        try:
            (self.hub.link if verb == "link" else self.hub.unlink)(me, ref, rel, to)
        except (Denied, Invalid) as exc:
            if verb == "unlink":  # said on the page the person is on (the other end of the link, if they came from it)
                back = self.safe_back(f.get("_back")) or ""
                on = to if back.split("#")[0] == self.record_href(to) else ref
                t, _, i = on.partition("/")
                raise Rendered(403 if isinstance(exc, Denied) else 422,
                               self.page_record({**req, "query": {"tab": "links"}}, t, i, error=exc)) from None
            raise Rendered(403 if isinstance(exc, Denied) else 422,
                           self.page_link({**req, "query": {}}, rtype, rid, kept=f, error=exc)) from None
        back = self.safe_back(f.get("_back"))
        raise self._redirect(back or self.record_href(ref) + "#links")

    def _links_panel(self, me, rt, rec, ref) -> str:
        return self._links(me, rt, rec, ref)[0]

    def _page_reader(self):
        """One read memo for a request (``ref`` -> the record as stored): the Contents table and the Linked panel of
        the same page read each record once between them."""
        held: dict = {}

        def read(r):
            if r not in held:
                held[r] = self.hub.records.read(*r.split("/", 1))
            return held[r]
        return read

    def _link_sets(self, me, rt, rec, ref, beneath=frozenset()) -> tuple[list[str], dict[str, dict]]:
        """What the Linked tab is made of (``nova/link_sets.py``)."""
        return link_sets(self.hub, me, rt, rec, ref, beneath, reach=self.reach_of(me))

    def _links_count(self, me, rt, rec, ref, beneath=frozenset()) -> int:
        """How many records the Linked tab lists, as ``_links`` counts them, for a tab that is not open: no record
        is read, no state drawn and no unlink asked."""
        contains, rows = self._link_sets(me, rt, rec, ref, beneath)
        return len(contains) + sum(1 for to in rows if to not in contains and to != ref)

    def _links(self, me, rt, rec, ref, read=None, beneath=frozenset()) -> tuple[str, int]:
        """The Linked tab and how many records it lists: each record once. What this record holds (what is owned by it, or has it as its parent)
        is under "Contains"; every other record, whichever way the link points, is one row with the link's own name
        (the field that holds it, "Referred by"; or, from the other side, the link's words for it), never the same
        record under two names for one relation (the owner and the parent of a record that are one record). A held
        record that is also linked by hand, where the member may unlink it, has its Unlink on its Contains row.
        ``read``: the page's read memo (``_page_reader``)."""
        hub = self.hub
        read = read or self._page_reader()
        contains, rows = self._link_sets(me, rt, rec, ref, beneath)
        here = f"{self.record_href(ref)}#links"

        def unlinks(r):   # the hand links the member may take off, each as a form: asked of the hub only here
            return "".join(self._unlink_form(me, self.record_href(frm) + "/unlink", rel, frm, tgt, label, back=here, read=read)
                           for rel, frm, tgt, label in r["hand"] if hub.may_unlink(me, frm, read(frm)))
        out = []
        if contains:
            out.append("<h2>Contains</h2><ul class='plain'>" + "".join(
                f"<li>{self.record_link(c, read)} {self._link_state(me, c, read)}{unlinks(rows[c]) if c in rows else ''}</li>"
                for c in contains) + "</ul>")
        listed = []
        for to, r in rows.items():
            if to in contains or to == ref:
                continue   # once: under Contains, or not linked to itself
            words = list(dict.fromkeys(r["names"])) or list(dict.fromkeys(r["weak"]))[:1]
            listed.append(f"<li><span class='muted'>{e(', '.join(words))}</span> {self.record_link(to, read)} "
                          f"{self._link_state(me, to, read)}{unlinks(r)}</li>")
        if listed:
            out.append("<h2>Linked records</h2><ul class='plain'>" + "".join(listed) + "</ul>")
        return ("".join(out) or "<p class='muted'>Nothing links to or from this record yet. Use Link to connect it to another record.</p>"), len(contains) + len(listed)

    def page_move(self, req, rtype, rid):
        """A transition screen: what a move asks for (its fields, a comment, a signature) before the record moves."""
        me, hub = req["me"], self.hub
        rt = hub.record_type(rtype)
        if not rt or not rt.lifecycle:
            raise Invalid(f"{schema.a_an(rtype)} has no lifecycle")
        rec = keep.framed_for(hub, me, hub.read_record(me, f"{rtype}/{rid}", stored=True))
        to, back = req["query"].get("to", ""), self.safe_back(req["query"].get("_back"))
        t = hub.type_for(rt, rec).transition(rt.state_of(rec), to)
        if t and to in (rt.lifecycle.get("gone") or []) and not t["asks"] and not t["sign"]:   # deleting: its dialog asks why
            raise self._redirect(self.delete_href(f"{rtype}/{rid}", back))
        return self._move_page(req, rt, rec, to, back=back)

    def _move_page(self, req, rt, rec, to: str, *, form: dict | None = None, problem="", back: str = ""):
        """The screen of the move to ``to`` (``Hub.transition_screen``): the fields it asks for with what they hold
        now (what was typed, after a refusal), the required ones marked, a comment, and for a signed move the meaning
        signed with a confirmation. A move the member may not make says why, and has no form."""
        me, hub = req["me"], self.hub
        ref = f"{rt.id}/{rec['id']}"
        rt = hub.type_for(rt, rec)  # the moves of the workflow this record follows
        url = f"/records/{e(rt.id)}/{e(rec['id'])}"
        screen = hub.transition_screen(me, ref)
        m = next((x for x in screen["may"] if x["to"] == to), None)
        part = self.owner_crumbs(me, rt, rec)  # a part (a visit) sits under its owner (the client)
        crumbs = ([*part[:-1], (self.record_href(ref), hub.short_title(rec))] if part else
                  [*self.location_crumbs(me, rt, ref), (self.record_href(ref), hub.short_title(rec))])
        if screen.get("untold"):
            body = (f'<div data-modal-body><p>{e(screen["untold"])}.</p><div class="filters"><a class="btn secondary" href="{e(back or url)}" '
                    f'data-modal-close>Back</a></div></div>')
            return self.layout(req, "Move", body, crumbs=crumbs + [(None, "Move")])
        here = e(self._state_in_text(screen["state"], rt))
        if m is None:
            no = next((x for x in screen["may_not"] if x["to"] == to), None)
            if no is None:
                raise Invalid(f"{a_an(schema.mid_sentence(rt.label))} does not move to {schema.mid_sentence(rt.state_label(to))} from "
                              f"{schema.mid_sentence(rt.state_label(screen['state']))}")
            # refused: it reads "Can't release 3.0" (the move's one word and the record), then why, said once; a move
            # of several words ("Send for review") keeps the record to the line below
            said = str(problem) == no["why"]
            lead = no["label"][:1].lower() + no["label"][1:]
            heading = f"Can't {lead}" + (f" {hub.short_title(rec)}" if " " not in no["label"].strip() else "")
            why = no["why"][:1].upper() + no["why"][1:]
            told = f'<div class="flash error" role="alert"><p>{e(why)}{"" if why[-1:] in ".!?" else "."}</p></div>'
            if no.get("alone"):   # the organization's owner may make it, alone: nothing here refuses them
                name = hub.short_title(rec)
                heading = f"{no['label']}{' ' if ' ' not in no['label'].strip() else ': '}{name}"
                told = f'<p>{e(self.alone_said(me))}</p>'
            body = (f'<div data-modal-body>' + (f'<div class="flash error" role="alert">{self.refusal_html(problem)}'
                                                 f'</div>' if problem and not said else "")
                    + told + f'<p>{e(hub.short_title(rec))} is {here}.</p>'
                    + (self._sign_alone(me, rt, ref, rec, no, url, back) if no.get("alone") else "")
                    + self._withdraw_ask(me, rt, ref, to, url) +
                    f'<div class="filters"><a class="btn secondary" '
                    f'href="{e(back or url)}" data-modal-close>Back</a></div></div>')
            return self.layout(req, heading, body, crumbs=crumbs + [(None, heading)])
        t = rt.transition(screen["state"], to)
        asking = ""
        if t and hub.retires(rt.id, t):
            if (ask := hub.retire_ask(ref)) is not None:
                why = f": {ask['reason']}" if ask.get("reason") else ""
                asking = f'<p class="muted">{self.who(ask["by"])} asked to retire it{e(why)}. Making this move agrees to it.</p>'
            elif not hub.retires_now(me, ref):
                two = hub.retire_rule_of(ref)[0]
                asking = (f'<p class="muted">It stays in force until {second(two)} agrees: making this move asks for that.</p>')
        names = [a["name"] for a in m["asks"]]
        shown = rec
        if form is not None:  # after a refusal: what the member typed, not what is saved
            shown = self._typed(rt, form, before=rec, only=names)
        else:  # a date the move starts at today (``today``), while the record holds none: the mover may change it
            for n in (t or {}).get("today", []):
                if schema.first(rec, rt.field(n)["path"]) in (None, ""):
                    shown = schema.place(shown, rt.field(n), hub.engine.now().date().isoformat())
        editable = {f["name"] for f in self._editable(rt, moves=True)}
        inputs = self._mark_refused(rt, self._asked_inputs(  # in the transition's order, in its screens' tabs
            {a["name"]: {**rt.field(a["name"]), "required": a["required"]} for a in m["asks"] if a["name"] in editable}, m["tabs"], shown, me,
            f"move-{rt.id.lower()}"), problem or None)
        inputs += self._move_answer_fields(me, ref, rt, m, form)  # the step the move does: its own fields, one submit
        asked = {a["label"] for a in m["asks"]}
        unasked = [lbl for lbl in m["requires"] if lbl not in asked]
        need = (f'<p class="muted">It needs {e(", ".join(unasked))} filled in first.</p>' if unasked else "")
        typed = (form or {}).get("_comment", "")
        typed = typed if isinstance(typed, str) else ""
        comment = ""
        if m["comment"] or m["sign"] or m["why"]:   # one that opens a finished record again says why
            need_said = m["why"] or m["needs_comment"]
            label = "Why it is opened again" if m["why"] else "Comment"
            comment = (f'<label>{label}{REQ * need_said}<textarea name="_comment" rows="3"{" required" * need_said}>'
                       f'{e(typed)}</textarea><small>Kept with the move in the record\'s history.</small></label>')
        sign = ""
        if m["sign"]:
            raw = hub.records.read(rt.id, rec["id"]) or rec
            ticked = " checked" if (form or {}).get("_sign_ok") else ""
            one = t and (rt.signature(t["sign"]) or {}).get("power") and not hub.signing_rule(ref)[0]
            alone_said = '<p class="muted">A second person is not asked: whoever wrote or changed it may approve it.</p>' if one else ""
            sign = (f'{self.signs_over(me, rt, ref, raw)}<div class="sign-move">{alone_said}<p class="sign">Moving it is your electronic signature: '
                    f'<b>“{e(m["sign"])}”</b>, over this {e(schema.mid_sentence(rt.label))} as it is now. If it changes before you '
                    f'move it, you are asked to read it again.</p>'
                    f'<label class="check"><input type="checkbox" name="_sign_ok" value="1" required{ticked}> '
                    f'I have read it, and I sign it “{e(m["sign"])}”</label>{self._sign_prompt(me)}'
                    f'<input type="hidden" name="_seen" value="{e(hub._record_digest(raw))}"></div>')
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        ver = e(str((rec.get("meta") or {}).get("versionId", "")))
        said = self.move_confirm(rt, t, rec) if t else ""  # what follows the move, as the type says it
        does = (f'<p class="muted">This is the step “{e(m["does"])}”.</p>' if m.get("does") else "")
        if m.get("does") and (opened := hub.open_step(rt, ref)):  # what that step warns of, here as in its own dialog
            does += self.step_warning(me, opened[0], opened[2])
        body = (f'<div data-modal-body>{err}<p>{e(hub.short_title(rec))}: from {here} to '
                f'{e(self._state_in_text(to, rt))}.</p>{asking}{does}'
                + (f'<p class="move-follows">{e(said)}</p>' if said else "") +
                f'<form method="post" action="{url}/move" class="card stack">'
                f'<input type="hidden" name="to" value="{e(to)}"><input type="hidden" name="_version" '
                f'value="{ver}"><input type="hidden" name="_screen" value="1">'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "")
                + f'{self._req_note(inputs)}{need}{inputs}{self._assign_selects(m.get("assign") or [], form or {}, uid=f"{rt.id}-{rec['id']}-{to}")}{comment}{sign}<div class="filters">'
                f'<button class="primary">{e(m["label"])}</button>'
                f'<a class="btn secondary" href="{e(back or url)}" data-modal-close>Cancel</a></div>'
                f'</form></div>')
        return self.layout(req, m["label"], body, crumbs=crumbs + [(None, m["label"])])

    def _withdraw_ask(self, me, rt, ref: str, to: str, url: str) -> str:
        """On the refused Retire move: the ask that waits, and for who asked or a policy owner the button that takes it back."""
        hub = self.hub
        t = rt.transition(rt.state_of(hub.records.read(*ref.split("/", 1)) or {}), to)
        ask = hub.retire_ask(ref) if t and hub.retires(rt.id, t) else None
        if not ask or not (ask["by"] == me["id"] or hub.is_policy_owner(me)):
            return ""
        return (f'<form method="post" action="{url}/move" class="inline"><input type="hidden" name="to" value="{e(to)}">'
                f'<input type="hidden" name="withdraw" value="1"><button class="secondary">Withdraw the ask to retire</button></form>')

    def _sign_alone(self, me, rt, ref: str, rec: dict, no: dict, url: str, back: str) -> str:
        """For the organization's owner, a move only the rule of two people keeps from them: what they would sign, and the form that
        signs it alone, with a reason."""
        raw = self.hub.records.read(rt.id, rec["id"]) or rec
        hidden = "".join(f'<input type="hidden" name="{k}" value="{e(v)}">' for k, v in (
            ("to", no["to"]), ("_version", str((rec.get("meta") or {}).get("versionId", ""))), ("_screen", "1"), ("_sign_ok", "1"),
            ("_seen", self.hub._record_digest(raw)), ("_back", back)) if v)
        return self.signs_over(me, rt, ref, raw) + self._alone_form(me, f"{url}/move", hidden, said=False)

    def _move_answer_fields(self, me, ref: str, rt, m: dict, form: dict | None) -> str:
        """The fields of the step a move does (``Hub.move_answers``) that the move itself does not ask, as the step's
        own form shows them, sent as ``task:<field>`` (what was typed is kept after a refusal). Nothing when the move
        does no step or the step asks no more: answering the task and moving the record is one submit."""
        if not m.get("answers"):
            return ""
        hub = self.hub
        opened = hub.open_step(rt, ref)
        if not opened:
            return ""
        run, _, step, item = opened
        try:
            ctx = hub.engine.context(me, item["id"])
        except (Denied, Invalid, HubError):
            return ""
        typed = {k[len("task:"):]: v for k, v in (form or {}).items() if k.startswith("task:")}
        prefill = dict(ctx.get("draft") or {})
        prefill.update(self._form_output(typed, {a["name"] for a in m["answers"] if a["type"] == "list"}))
        have = {a["name"] for a in m["answers"]}
        return "".join(
            self._field({**self._with_agents(hub.engine, run, step, f), "name": f"task:{f['name']}"},
                        ctx["choices"].get(f["name"]), prefill.get(f["name"]))
            for f in ctx["fields"] if f["name"] in have)

    def post_record(self, req, rtype, rid, verb):
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        if not rt:
            raise Invalid(f"there is no record type {rtype}")
        f = self.form(req)
        if verb == "edit":
            before = hub.read_record(me, ref, stored=True)
            base = f.get("_base") or f.get("_version") or None  # the version this form was opened from
            found: dict = {}
            try:
                if rtype == specifications.SPACE and f.get("_new"):
                    raise self._redirect(self.new_part(me, rid, f))
                if rtype == specifications.SPACE and f.get("_redraw"):   # another record specification: the form again, for it
                    from .server import Rendered
                    kept = {"_typed": self._typed(rt, f, op="edit", before=before), "_base": base, "_cancel": f.get("_cancel")}
                    raise Rendered(200, self.page_record({**req, "query": {"edit": "1"}}, rtype, rid, kept=kept))
                changes = self._from_form(rt, f, partial=True, before=before, op="edit")
                changes, found = self._merge_edit(me, ref, f, changes, before, base)
                if found.get("conflicts"):
                    raise Conflict(found["said"])
                if changes:
                    hub.update_record(me, ref, changes, expected_version=(found.get("now") or f.get("_version")) or None,
                                      agreed=f.get("agreed") or None, keep_listed=bool(f.get("keep_listed")), states=self._states_of(f))
            except Invalid as exc:  # the form again, saying why, with everything typed kept
                from .server import Rendered
                typed = self._typed(rt, f, op="edit", before=before)
                for k in found.get("theirs", []):  # what only the other person changed shows as they left it
                    if k in before:
                        typed[k] = before[k]
                kept = {"_typed": typed, "_base": base, "_cancel": f.get("_cancel"), **{
                    k: found[k] for k in ("conflicts", "who", "at") if found.get(k)}}
                kept["picks"] = {k: f[f"_pick_{k}"] for k in found.get("conflicts", [])
                                 if f.get(f"_pick_{k}") and not found.get("stale")}
                if isinstance(exc, MoveAsks):   # another space as its location: asked above the form, whose Save then agrees
                    kept["_ask"] = exc.ask
                page = self.page_record({**req, "query": {"edit": "1"}}, rtype, rid, kept=kept, error=exc)
                raise Rendered(409 if found.get("conflicts") or kept.get("_ask") else 422, page) from None
            if rtype == specifications.SPACE:
                self.draft_saved(me, rid)
            raise self._redirect(f"/records/{rtype}/{rid}")
        if verb == "move":
            return self._post_move(req, rt, ref, f)
        try:
            self._confirm_signer(req, f)
            hub.sign_record(me, ref, f.get("meaning", ""), f.get("comment", ""), seen=f.get("seen") or "-")
        except (Denied, Invalid) as exc:  # the signatures tab again, saying why, with the meaning and comment kept
            from .server import Rendered
            kept = {k: v for k, v in f.items() if k in ("meaning", "comment")}
            page = self.page_record({**req, "query": {"tab": "signatures"}}, rtype, rid, kept=kept, error=exc)
            raise Rendered(403 if isinstance(exc, Denied) else 422, page) from None
        raise self._redirect(f"/records/{rtype}/{rid}?tab=signatures")

    def _post_move(self, req, rt, ref: str, f: dict):
        """A move from the record's page, its transition screen or a board (``Hub.move_record``): the values its
        screen asked for by field name, its comment and, for a signed move, the mover's signature over what they read.
        Refused, it says why where it was asked: on its screen with what was typed kept, on the board, or at the top of
        the record's page."""
        from .server import Rendered
        me, hub = req["me"], self.hub
        rtype, _, rid = ref.partition("/")
        rec = hub.read_record(me, ref, stored=True)
        hub.require_told(me, hub.records.read(rtype, rid) or rec)
        rt = hub.type_for(rt, rec)  # the moves of the workflow this record follows
        if not rt.lifecycle:
            raise Invalid(f"{a_an(schema.mid_sentence(rt.label))} has no lifecycle")
        st, to = rt.state_of(rec), f.get("to", "")
        to = to.removeprefix(f"{(rec.get('meta') or {}).get('workflow')}/")   # a board's column names a workflow's own state by its key
        t = rt.transition(st, to)
        asked = t["asks"] if t else []
        answers = hub.move_answers(me, ref, to) if t else []  # a step the move does: its own fields, on the screen too
        screened = bool(t and hub.move_asks(me, rt, ref, hub.records.read(rtype, rid) or rec, t))
        back = self.safe_back(f.get("_back"))  # from a board: back to it
        if f.get("_ask"):  # a card's move, as it is offered now (whatever the board that sent it was drawn with)
            offer = self._record_moves(rt, rec, me, back).get(to) or {}
            if offer.get("how") == "screen":  # it asks for something: the dialog that asks for it, first
                raise self._redirect(offer["href"])
            if offer.get("item"):  # an edge of its workflow that asks for nothing: the step is done, as its dialog would send it
                sent = {"_dialog": "1", "_back": back or self.record_href(ref), "outcome": offer["outcome"]}
                return self.post_item({**req, "body": urllib.parse.urlencode({k: v for k, v in sent.items() if v}).encode()},
                                      offer["item"], "complete")
        try:
            if f.get("withdraw"):
                hub.withdraw_retire_ask(me, ref)
                raise self._redirect(back or f"{self.record_href(ref)}")
            no = None
            if t:  # a move this member may not make is refused for that, before anything asked of them
                no = next((x for x in hub.transition_screen(me, ref)["may_not"] if x["to"] == to), None)
                if no and not (no.get("alone") and f.get("alone")):
                    raise Denied(no["why"])
            if no and t and hub.retires(rtype, t):   # the organization's owner agrees alone to what they asked
                hub.approve_record(me, ref, to, comment=str(f.get("_comment") or ""), alone=self._alone_reason(req, f))
                raise self._redirect(back or f"{self.record_href(ref)}")
            values = self._changed_values(rt, f, rec, asked) if asked else {}
            signature = None
            if t and t.get("sign"):
                if not f.get("_sign_ok"):
                    raise Invalid(f"tick that you have read it and sign it {t['sign']!r}")
                if f.get("alone") and (rt.signature(t["sign"]) or {}).get("power"):   # the organization's owner approves it alone, with a reason
                    hub.approve_record(me, ref, to, seen=f.get("_seen") or "-", alone=self._alone_reason(req, f))
                    raise self._redirect(back or f"{self.record_href(ref)}")
                self._confirm_signer(req, f)
                signature = {"meaning": t["sign"], "comment": str(f.get("_comment") or ""),
                             "seen": f.get("_seen") or None}
            assign = {k[len("assign:"):]: (v[-1] if isinstance(v, list) else v) for k, v in f.items()
                      if k.startswith("assign:")}
            task = {}
            if answers:  # what the step the move does asks of its own, sent as task:<field>
                lists = {a["name"] for a in answers if a["type"] == "list"}
                task = self._form_output({k[len("task:"):]: v for k, v in f.items() if k.startswith("task:")}, lists)
            hub.move_record(me, ref, to, values, signature,
                            comment=(f.get("_comment") or None) if t and (t["comment"] or hub.asks_why(rt, t, st)) else None,
                            expected_version=f.get("_version") or None, assign=assign, assign_required=True,
                            answer=task)
        except (Denied, Invalid) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            if f.get("_screen") or screened:  # the move's screen again, saying why, typed kept
                raise Rendered(code, self._move_page(req, rt, rec, to, form=f, problem=exc, back=back)) from None
            if back or req.get("headers", {}).get("x-modal"):  # from a board, or a button the page's script
                # sends: why, in the dialog over the page, the card back where it was
                raise self.refused_move(req, hub.title(rec), exc, back or self.record_href(ref)) from None
            page = self.page_record({**req, "query": {}, "_work": {"error": exc}}, rtype, rid)
            raise Rendered(code, page) from None
        if rt.only_aside and to in rt.lifecycle["gone"]:   # it is not where it was any more: on to what held it
            up = hub.direct_owner(rec, rt)
            back = back or (self.record_href(up) if up else "")
        raise self._redirect(back or f"{self.record_href(ref)}")

    def post_place(self, req, rtype, rid):
        """A row dragged to a place in a manual order (``Hub.place_record``): beside the records it was dropped
        between (``after``, ``before``), in the section it was dropped in (``sections`` and ``section``). Refused,
        it says why in the dialog over the page it was dragged on (``_back``), or at the top of the record's page."""
        from .server import Rendered
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        if not hub.record_type(rtype):
            raise Invalid(f"there is no record type {rtype}")
        f = self.form(req)
        agreed = {"agreed": f.get("agreed") or None, "keep_listed": bool(f.get("keep_listed")), "states": self._states_of(f)}
        if "to" in f:   # not a place in a list's order: where the record is kept, and its place among those there (``Hub.place``)
            return self._post_move_to_place(me, ref, str(f.get("to") or ""), after=f.get("after") or None, before=f.get("before") or None,
                                            lock_out=bool(f.get("lock_out")), **agreed)
        back = self.safe_back(f.get("_back"))
        try:
            hub.place_record(me, ref, after=f.get("after") or None, before=f.get("before") or None,
                             rank=f.get("rank") or None, sections=f.get("sections") if "sections" in f else None,
                             section=f.get("section") or "", expected_version=f.get("_version") or None,
                             list_of=(f.get("view"), int(f.get("widget") or 0), f.get("of") or "")
                             if f.get("view") else None, **agreed)
        except MoveAsks as exc:   # into a section that is another space
            sent = "".join(f'<input type="hidden" name="{e(k)}" value="{e(str(v))}">' for k, v in f.items() if k not in ("agreed", "keep_listed") and not k.startswith("to:"))
            body = (f'<div data-modal-body><form method="post" action="/records/{e(ref)}/place" class="stack">{sent}{self._move_asked(exc.ask)}'
                    f'<div class="filters"><button class="primary">Move</button><a class="btn secondary" '
                    f'href="{e(back or self.record_href(ref))}" data-modal-close>Cancel</a></div></form></div>')
            raise Rendered(409, self.layout(req, exc.ask["title"], body)) from None
        except (Denied, Invalid) as exc:
            code = 409 if isinstance(exc, Conflict) else 403 if isinstance(exc, Denied) else 422
            if back:  # from a list or board: why, in the dialog, the row back where it was
                body = (f'<div data-modal-body><div class="flash error" role="alert">'
                        f'{self.refusal_html(exc, "It was not placed: ")}</div><p><a class="btn secondary" '
                        f'href="{e(back)}" data-modal-close>Back</a></p></div>')
                raise Rendered(code, self.layout(req, "Not placed", body)) from None
            raise Rendered(code, self.page_record({**req, "query": {}, "_work": {"error": exc}}, rtype, rid)) from None
        raise self._redirect(back or self.record_href(ref))

    @staticmethod
    def _states_of(f: dict) -> dict | None:
        """The states a form says for what moves to another space (``to:<key>``, ``_move_asked``)."""
        return {k[3:]: v for k, v in f.items() if k.startswith("to:") and v} or None

    @staticmethod
    def _move_asked(ask: dict) -> str:
        """The question before a record goes to another space (``hub.MoveAsks``), inside the form that is sent again to agree: what it
        does, the state each group of records goes to where one is said, the mark that answers it, and whether the space it leaves goes on
        listing it."""
        keep = (f'<label class="check"><input type="checkbox" name="keep_listed" value="1"> “{e(ask["keep"])}” goes on listing it</label>'
                if ask["keep"] else "")
        rows = []
        for x in ask.get("states") or []:
            opts = '<option value="">Choose…</option>' + "".join(
                f'<option value="{e(c["id"])}"{" selected" if c["id"] == x["chosen"] else ""}>{e(c["label"])}</option>' for c in x["choices"])
            rows.append(f'<li class="mv-row"><span class="mv-from"><b>{e(x["from"])}</b><small>{e(x["of"])}</small></span>'
                        f'<span class="mv-n">{e(x["count"])}</span><label class="mv-to"><span>Goes to, in {e(x["in"])}<span class="visually-hidden">, '
                        f'from {e(x["from"])}</span></span><select name="to:{e(x["key"])}" required>{opts}</select></label></li>')
        states = f'<ul class="mv-rows">{"".join(rows)}</ul>' if rows else ""
        return (f'<ul class="move-asks">{"".join(f"<li>{e(s)}</li>" for s in ask["says"])}</ul>{states}{keep}'
                f'<input type="hidden" name="agreed" value="{e(ask["mark"])}">')

    def _post_move_to_place(self, me, ref: str, to: str, *, after: str | None = None, before: str | None = None, agreed: str | None = None,
                            keep_listed: bool = False, lock_out: bool = False, states: dict | None = None):
        """A record moved to another place, or put in order where it is, between ``after`` and ``before`` (``Hub.place``): no new
        version, and nothing of what it says changes. Answers in JSON: the place it is in now (its path, as the member reads it),
        or why it was refused, in words; or, before it goes to another space, the question (``ask``, a 409): sent again with its mark as
        ``agreed``, it moves. ``lock_out``: with everyone locked out, as the question said."""
        from nova.places import kept_at
        from .server import Rendered, _json
        hub = self.hub
        head = {"Content-Type": "application/json"}
        rt0 = hub.record_type(ref.split("/", 1)[0])
        try:
            held = hub.read_record(me, ref, raw=True)   # (one the member may not read is refused as opening it is)
            was = kept_at(rt0, held) if rt0 else None   # as the move notes it, so Undo goes back there
            if lock_out and agreed:
                hub.start_move_locked_out(me, ref, to, agreed=agreed, keep_listed=keep_listed, states=states)
                raise Rendered(200, _json({"ok": True, "ref": ref, "locked": True}).decode(), headers=head)
            rec = hub.place(me, ref, to, after=after, before=before, agreed=agreed, keep_listed=keep_listed, states=states)
        except (Denied, Invalid, NotFound) as exc:
            code = 409 if isinstance(exc, (Conflict, MoveAsks)) else 403 if isinstance(exc, Denied) else 404 if isinstance(exc, NotFound) else 422
            raise Rendered(code, _json({"ok": False, "error": str(exc), "problems": list(getattr(exc, "problems", None) or []),
                                        **({"ask": exc.ask} if isinstance(exc, MoveAsks) else {})}).decode(),
                           headers=head) from None
        rt = hub.record_type(rec["resourceType"])
        now = kept_at(rt, rec)
        idx = hub.places(me)
        raise Rendered(200, _json({"ok": True, "ref": ref, "from": was, "to": now,
                                   "path": idx.label(now) if now and idx.get(now) is not None else now,
                                   "title": hub.title(rec)}).decode(), headers=head)

    def post_attach(self, req, rtype, rid):
        """A file from the record page (``Hub.attach``)."""
        me, hub = req["me"], self.hub
        rt = hub.record_type(rtype)
        if not rt:
            raise Invalid(f"there is no record type {rtype}")
        form = multipart(req)
        field = str(form.get("field") or "")
        if not field or rt.field(field) not in hub.attachable(rt):   # said before the file is asked for
            raise Invalid("pick the field to attach the file to")
        if not isinstance(form.get("file"), tuple) or not form["file"][2]:
            raise Invalid("choose a file to attach")
        name, ctype, data = form["file"]
        hub.attach(me, f"{rtype}/{rid}", field, data, name, ctype, expected_version=form.get("_version") or None)
        raise self._redirect(f"/records/{rtype}/{rid}")

    def get_file(self, req, rtype, rid, blob):
        data, meta = self.hub.read_file(req["me"], f"{rtype}/{rid}", blob)
        data, meta = self.hub.mark_obsolete(f"{rtype}/{rid}", data, meta)   # out of use: marked OBSOLETE, as it is downloaded
        return file_response(data, meta)

    def post_read_file(self, req, rtype, rid, blob):
        """"Try again" on a file whose words could not be read: it is read now (at most a minute), and the record then
        says so no longer, or when it was last tried."""
        ref = f"{rtype}/{rid}"
        self.hub.read_again(req["me"], ref, blob)
        raise self._redirect(self.record_href(ref))

    def api_add_file(self, req, rtype):
        """The file is the request body; its name in ``X-Filename`` (URL-encoded) and its type in Content-Type.
        Returns the attachment to put in a record's attachment field."""
        h = req.get("headers") or {}
        return self.hub.add_file(req["me"], rtype, req["body"] or b"",
                                 urllib.parse.unquote(h.get("x-filename", "")), h.get("content-type", ""))

    # ------------------------------------------------------------------------------------------ API
    def api_signatures(self, req, rtype, rid):
        """The signatures, and ``seen``: what a new signature on the record as it is now would cover."""
        ref = f"{rtype}/{rid}"
        return {"signatures": self.hub.signatures(req["me"], ref), "seen": self.hub.record_digest(req["me"], ref)}

    def api_sign(self, req, rtype, rid):
        d = self.body_json(req)
        self._confirm_signer(req, d)
        return self.hub.sign_record(req["me"], f"{rtype}/{rid}", d.get("meaning", ""), d.get("comment", ""),
                                    seen=d.get("seen") or "-")

    def api_history(self, req, rtype, rid):
        from .. import keep  # an agent is given the versions' kept text framed, as the record's own is
        return keep.framed_history(self.hub, req["me"], f"{rtype}/{rid}", self.hub.record_history(req["me"], f"{rtype}/{rid}"))

    # ------------------------------------------------------------------------------------------ views
    def page_view(self, req, vid):
        """A view or dashboard the organization defined: each widget computed for the member looking at it."""
        me = req["me"]
        v = self._view_here(me, vid)  # its groups, or its space, keep it from others by its address too, not only in the sidebar
        if v.space:   # seen through its space alone: the tab it is there
            raise self._redirect(self.space_tab_href(v.space, v.id))
        out = [self.view_limited(me, v), f"<p class='muted'>{e(v.summary)}</p>" if v.summary else ""]
        if v.of:  # a view of one record: which one, and over what days
            out.append(self.view_of_html(req, me, v, req["query"].get("of") or None))
        else:
            out.append(self.view_widgets(req, me, v) or "<p class='muted'>There is nothing here that you may see.</p>")
        out.append(self.copy_view_form(me, v))
        tree = next((w.get("type") for w in v.widgets if w.get("kind") == "tree"), None) if hasattr(v, "widgets") else None
        return self.pictured(req, self.layout(
            req, v.title, "".join(out) + self.picture_scripts(req), subnav=self.navigator(me, tree) if tree else "",
            actions=self.view_buttons(me, v)))

    def view_of_html(self, req, me, v, ref: str | None, *, keep: dict | None = None) -> str:
        """A view of one record over a period: on the record's page (``keep``: what its address keeps, the tab),
        its period to choose; on its own page, the record too (one of those the member reads)."""
        from .. import views as viewmod
        q = req["query"]
        vt = self.hub.record_type(v.of)
        label = vt.label if vt else v.of
        ctx, problem = None, ""
        try:
            ctx = viewmod.context(self.hub, me, v, ref, q.get("from") or None, q.get("through") or None)
        except (ValueError, Denied) as exc:
            problem = str(exc)
        fields = [f'<input type="hidden" name="{e(k)}" value="{e(x)}">' for k, x in (keep or {}).items()]
        if keep is None and self.hub.may_read(me, v.of):
            recs = self.hub.search_records(me, v.of, limit=200)
            opts = "".join(f'<option value="{e(r["resourceType"])}/{e(r["id"])}"'
                           + (" selected" if ctx and ctx.get("ref") == f"{r['resourceType']}/{r['id']}" else "")
                           + f">{e(self.hub.short_title(r))}</option>" for r in recs)
            fields.append(f'<label>{e(label)} <select name="of" required><option value="">Choose…</option>{opts}'
                          f'</select></label>')
        elif keep is None:
            return f"<p class='muted'>This view is of one {e(label.lower())}, and you may not read them.</p>"
        per = (ctx or {}).get("period") or {}
        if v.period:
            day = {k: per.get(k) or q.get(k, "") for k in ("from", "through")}
            fields.append(f'<label>From <input type="date" name="from" value="{e(day["from"])}"></label>'
                          f'<label>Through <input type="date" name="through" value="{e(day["through"])}"></label>')
        form = (f'<form method="get" class="filters view-of" aria-label="What the view is of">{"".join(fields)}'
                f'<button class="secondary">Show</button></form>') if v.period or keep is None else ""
        flash = f'<div class="flash error" role="alert"><p>{e(problem)}</p></div>' if problem else ""
        if ctx is None or not ctx.get("of"):
            return form + flash + (f"<p class='muted'>Choose {e(a_an(label.lower()))} to see it.</p>" if not problem
                                   else "")
        return form + flash + self.view_widgets(req, me, v, ctx=ctx)

    def view_widgets(self, req, me, v, *, live: bool = True, ctx: dict | None = None) -> str:
        """A view's widgets, computed for this member: on its grid when it has one (a widget without a place goes
        below, in order), else one after another. ``live=False`` (the editor's preview): nothing in it moves records.
        ``ctx``: a view of one record over a period (``views.context``)."""
        from .. import views as viewmod
        from .. import views_calendar
        mark = self.view_mark(me, v.id) if live else ""   # before the widgets are worked out (``view_live.py``)
        computed = viewmod.compute(self.hub, me, v, ctx, viewmod.quick_chosen(req["query"], v) if live else None,
                                   views_calendar.chosen(req["query"], v) if live else None)
        # with values changed or records added in place, all of it is drawn again after: its counts, order and sums follow
        area = '<div data-ip-area>{}</div>' if live and any(w.get("edit") or w.get("add") for w in computed) else "{}"
        computed = [w for w in computed if not w.get("absent")]   # a picture they may not open leaves no box, and no gap
        self.widget_locks(me, computed, (ctx or {}).get("ref") or "")
        if live and any(w["kind"] == "picture" for w in computed):
            req["_pictured"] = True   # the page needs what draws them (``pictured``)
        if any(schema.viewer_part(w["kind"]) for w in computed):
            live = False   # (drawing it again would take the open document with it)
        followed = (lambda drawn: self.view_followed(me, v.id, area.format(drawn), mark)) if live else area.format
        if not computed:
            return ""   # nothing to show: its page says so
        if not any(w.get("grid") for w in computed):
            drawn = (self.view_widget(req, me, w, v.title, live=live) for w in computed)
            return followed("".join(cell("vw", one) if live else one for one in drawn))
        cells, spots = [], viewmod.placed(computed)
        # a widget's rows only place it: the grid has a row between each two edges (a widget's top or bottom), none
        # that nothing starts or ends at, so a view that asks for more rows than its widgets fill leaves no gap
        edges = {n: i for i, n in enumerate(sorted({g["y"] for g in spots} | {g["y"] + g["h"] for g in spots}))}
        for w, g in sorted(zip(computed, spots), key=lambda p: (p[1]["y"], p[1]["x"])):
            top, bottom = edges[g["y"]], edges[g["y"] + g["h"]]
            cells.append(cell(f'dash-cell k-{e(w["kind"])}', self.view_widget(req, me, w, v.title, live=live),
                              f'grid-column:{g["x"] + 1}/span {g["w"]};grid-row:{top + 1}/span {bottom - top}'))
        return followed(f'<div class="dash-grid">{"".join(cells)}</div>')

    def _viewer_of_view(self, me, w, fallback: str) -> str:
        """A viewer widget of a view: as on a record's screen, of the record the view is of."""
        rec = w["rec"]
        rt = self.hub.record_type_for_reading(rec.get("resourceType") or "")
        unseen = visibility.hidden_fields(self.hub, me, rt, where=rec)
        shown = self._viewer_widget(me, rt, {"widget": w["kind"], "of": w["of"], "title": w["title"]}, rec, unseen) if rt else ""
        return shown or f"<div class='section'><h2>{e(w['title'] or fallback)}</h2><p class='muted'>There is nothing here that you may see.</p></div>"

    def view_widget(self, req, me, w, fallback: str = "", *, live: bool = True) -> str:
        """One computed widget (``views.compute``) as HTML."""
        from .. import views as viewmod
        hub = self.hub
        if schema.viewer_part(w["kind"]):
            return self._viewer_of_view(me, w, fallback) if "rec" in w else (
                f"<div class='section'><h2>{e(w['title'] or fallback)}</h2><p class='muted'>Not shown: {e(w['note'])}.</p></div>")
        if w["kind"] == "picture":
            return self.picture_tile(me, w, fallback, live=live and not req.get("_again")) if w["rec"] else ""
        if w["source"] == "action":   # its rows are asked for once the page is drawn (``list_pages.py``)
            return self.listed_later(w["title"], w["action"], f"/listed/view/{w['of_view']}/{w['action']}" if live else "")
        head = f"<h2>{e(w['title'] or fallback)} <span class='badge'>{e(str(w.get('measured') or w['total']))}</span></h2>"
        if w["note"]:
            if w.get("refused"):  # no number either; the chips stay, to switch off the one that asked
                head = f"<h2>{e(w['title'] or fallback)}</h2>{self._quick_chips(req, w)}"
            return f"<div class='section'>{head}<p class='muted'>Not shown: {e(w['note'])}.</p></div>"
        if w["kind"] == "links":
            items = "".join(f'<li><a href="{e(x["href"])}"' + (' rel="noopener noreferrer" target="_blank"'
                                                               if x["href"].startswith("https://") else "")
                            + f'>{e(x["label"])}</a></li>' for x in w["links"])
            return f"<div class='section'><h2>{e(w['title'] or fallback)}</h2><ul class='dash-links'>{items}</ul></div>"
        if w["kind"] == "tree":
            cols = self._tree_columns(w)
            change = self.cell_changer(req, me, w) if live and w.get("edit") else lambda r, c, words, first, headed: words
            # a reader shown one kind of page only (a reader of one module in a tree that also holds another's pages) sees no badges
            badges = w.get("every_kind") and len({r.get("resourceType") for _, r in w["tree"]}) > 1
            items = "".join(
                f'<li style="--depth:{d}">{self._key_tag(w, r)}<a href="{e(self._view_href(w, r))}"'
                f'{self._tree_tip(r) if w.get("every_kind") else ""}>{keep_dates(hub.title(r))}</a>{self.row_lock(w, r)}'
                f'{self._kind_badge(w["type"], r) if badges else ""}'
                + (' <span class="tree-cs">' + "".join(
                    f'<span class="tree-c{"" if cell else " none"}"><span class="vh">{e(c["label"])}: </span>{cell}</span> '
                    for c, cell in ((c, self._tree_cell(w, r, c) if c.get("days_until") else
                                     change(r, c, self._tree_cell(w, r, c), False, True)) for c in cols)) + "</span>" if cols else "")
                + "</li>" for d, r in w["tree"])
            heads = ("<li class='tree-head' aria-hidden='true'><span>Name</span>"  # the columns, said once above them
                     + "".join(f"<span class='tree-c'>{e(c['label'])}</span>" for c in cols) + "</li>") if cols else ""
            said = f"<p class='muted dash-aside'>{e(w['aside'][0].upper() + w['aside'][1:])}.</p>" if w.get("aside") else ""
            shown = f"<ul class='tree{' cols' if cols else ''}'>{heads}{items}</ul>"
            if cols:  # its box: how wide it is, not the window, says whether the columns fit beside the names
                shown = f"<div class='tablewrap tree-wrap'>{shown}</div>"
            return f"<div class='section'>{head}{self._view_add(me, w)}" + (shown if items else self._view_empty(w)) \
                + said + self._widget_box(req, me, w, live) + "</div>"
        if w["kind"] == "timeline":
            from .timeline import draw
            return (f"<div class='section'>{head}" + draw(
                w["bars"], hub.engine.now().date(), title=w["title"] or fallback, href=self.record_href,
                grouped=bool(w.get("group_by")), undated=w["undated"], cut=w["cut"], limit=w["limit"]) + "</div>")
        if w["kind"] == "calendar":
            return f"<div class='section'>{head}{self._view_add(me, w)}{self._view_month(req, w, w['title'] or fallback, live)}</div>"
        aside = f"<p class='muted dash-aside'>{e(w['aside'][0].upper() + w['aside'][1:])}.</p>" if w.get("aside") else ""
        if w["kind"] == "count":
            stat = w["stat"] if w.get("computed") else w["total"]
            return f"<div class='section card'><h2>{e(w['title'])}</h2><p class='stat'>{e(str(stat))}</p>{aside}</div>"
        if w["kind"] == "line":
            from .charts import line_chart
            return f"<div class='section'>{head}{line_chart(w['line'] or {}, w['title'] or fallback)}{aside}</div>"
        if w["kind"] == "history":
            from .charts import history_chart
            return f"<div class='section'>{head}{history_chart(w.get('history') or {}, w['title'] or fallback)}{aside}</div>"
        if w["kind"] == "chart":
            texts = w.get("texts") or {}
            size = {k: abs(float(decimals.number(n) or 0)) for k, n in w["counts"].items()}
            top = max(size.values(), default=0) or 1
            srt = state_keys.viewed(hub, w["type"]) if w["source"] == "records" and w.get("type") and w.get("groups") else None
            lifecycle = bool(srt and srt.lifecycle and w["group_by"] in (srt.lifecycle["path"],
                                                                         srt.lifecycle.get("field")))
            named = (lambda k: self._state_words(srt, k)) if lifecycle else (  # a state or a choice in its words
                (lambda k: self._group_words(srt, w, k)) if srt is not None else str)
            counts = w["counts"]
            lrt = srt or (state_keys.viewed(hub, w["type"]) if w["source"] == "records" and w.get("type") else None)
            if lrt and lrt.lifecycle and w["group_by"] in (lrt.lifecycle["path"], lrt.lifecycle.get("field")):
                # its states in the lifecycle's order, whether counted (by code) or worked out (in words)
                rank = {x: i for i, s in enumerate(state_keys.all_keys(hub, lrt)) for x in (s, state_keys.label(hub, lrt, s))}
                counts = dict(sorted(counts.items(), key=lambda kv: rank.get(kv[0], len(rank))))
            else:
                lrt = None
            if w.get("stack"):
                return (f"<div class='section'>{head}"
                        + self._stack_bar(w, lrt, counts, named, w["title"] or fallback,
                                          state_keys.of(hub, me, lrt).words() if lrt else {})
                        + aside + "</div>")
            bars = "".join(f"<tr><th scope='row'>{e(named(k))}</th><td><div class='bar-row'><span class='bar-track'>"
                           f"<span class='bar' style='width:{max(4, int(100 * size[k] / top)) if size[k] else 0}%'>"
                           f"</span></span><span class='bar-n'>{e(str(texts.get(k, n)))}</span></div></td></tr>"
                           for k, n in counts.items())
            return (f"<div class='section'>{head}" + (f"<table class='chart'><tbody>{bars}</tbody></table>" if bars
                                                      else self._view_empty(w)) + aside + "</div>")
        if w["kind"] == "board" and w.get("lanes_of"):  # lanes: one board for each value of a field, none last
            return self._view_lanes(req, me, w, fallback, live=live)
        if w["kind"] == "board":
            groups, counts = w["groups"], w["counts"]
            back = self.here(req)
            if w.get("mixed"):  # records of several types: how far each is, and each card makes its own type's moves (``_card_type``)
                cols = "".join(self._board_column(c, schema.PROGRESS.get, w, live, back, me, req=req) for c in viewmod.board_columns([], groups, counts))
                return f"<div class='section'>{head}{self._quick_chips(req, w)}<div class='board'>{cols}</div></div>"
            moving = self._board_moves(me, w) if live else None
            srt = state_keys.viewed(hub, w["type"]) if w["source"] == "records" and w.get("type") else None
            groups, counts = self._board_order(groups, counts, moving, w.get("reach"))
            lifecycle = bool(srt and srt.lifecycle and w["group_by"] in (srt.lifecycle["path"],
                                                                         srt.lifecycle.get("field")))
            named = ((lambda k: (w.get("stage_words") or {}).get(k) or self._state_words(srt, k)) if lifecycle
                     else (lambda k: self._group_words(srt, w, k)))
            placing = bool(live and w.get("rank") and srt and self._may_write(me, srt.id))  # in manual order
            cols = "".join(self._board_column(c, named, w, moving, back, me, placing, req=req if live else None)
                           for c in viewmod.board_columns(w.get("board_columns") or [], groups, counts,
                                                          w.get("reach")))
            ranked = (" data-ranked='" + e(json.dumps({"kind": "board", "rank": w["rank"]})) + "'") if placing else ""
            return (f"<div class='section'>{head}{self._view_add(me, w)}{self._quick_chips(req, w)}"
                    f"<div class='board'{ranked}>{cols or self._view_empty(w)}</div></div>")
        from ..views import shown_columns
        cols = shown_columns(w)  # its own, else what names each row (work: the step, its record, who holds it)
        change = self.cell_changer(req, me, w) if live and w.get("edit") else None  # what may be changed where it is read
        if w["kind"] == "list" and w.get("rank"):
            return self._ranked_list(req, me, w, head, cols, live, change)
        if w["kind"] == "list":
            items = "".join(f"<li>{self._list_row(w, r, cols, change)}</li>" for r in w["rows"])
            return f"<div class='section'>{head}{self._view_add(me, w)}" + (
                f"<ul class='dash-list'>{items}</ul>" if items else self._view_empty(w)) + self._widget_box(req, me, w, live) + "</div>"
        keyed = w["source"] == "records" and any(hub.key_shown(r) for r in w["rows"])  # a Key column, as a list has
        heads = ("<th scope='col'>Key</th>" if keyed else "") + "".join(
            f"<th scope='col'>{e(c['label'])}</th>" for c in cols)
        body = "".join("<tr>" + (f'<td class="key">{e(hub.key_shown(r))}</td>' if keyed else "") + "".join(
            f"<td>{self._view_cell(w, r, c, i == 0, change=change)}</td>" for i, c in enumerate(cols)) + "</tr>"
            for r in w["rows"])
        return f"<div class='section'>{head}{self._view_add(me, w)}" + (
            f"<div class='tablewrap'><table><thead><tr>{heads}</tr></thead><tbody>{body}</tbody></table></div>"
            if w["rows"] else self._view_empty(w)) + self._widget_box(req, me, w, live) + "</div>"

    @staticmethod
    def _view_empty(w) -> str:
        """What a widget with nothing to show says: its own words (``empty``), else "Nothing yet."."""
        return f"<p class='muted dash-empty'>{e(w.get('empty') or 'Nothing yet.')}</p>"

    def _view_add(self, me, w) -> str:
        """A widget's ``add`` of a type whose records are not made by their title alone (``AddHere``: the box at the end of the list
        is theirs): a link to its create screen, filled in with the record the view is of, by the ``via`` field or as the place it is
        kept in; only for a member who may create one."""
        at = self.hub.record_type(w["add"]) if w.get("add") and w["add"] != schema.ROOT else None
        if at is None or schema.typed_title(at) is not None or not self._may_create(me, at.id) or (w.get("via") and not w.get("add_of")):
            return ""
        of = w.get("add_of")
        host = self.hub.record_type(of.split("/", 1)[0]) if of else None
        name = w.get("via") or ((places.home_field(at, host) or {}).get("name") if host is not None else None)
        if host is not None and at.owner and name == at.owner["field"] and not self.offered_in(at, self.hub.records.read(*of.split("/", 1))):
            return ""   # the space it is in does not take one
        q = f"?{urllib.parse.urlencode({name: of})}" if name and of else ""
        return (f'<div class="filters child-add"><a class="btn secondary" href="/records/{e(at.id)}/new{e(q)}" '
                f'data-modal>Add {e(a_an(self._lower(at.label)))}</a></div>')

    def _tree_columns(self, w) -> list[dict]:
        """A tree's columns as it shows them beside each row's name: each the widget names but the one that only says
        the name again."""
        def says_name(c):
            filled = [(r, x) for _, r in w["tree"] if (x := w["value"](r, c["path"])) not in (None, "")]
            return bool(filled) and all(self._cell_words(x) == self.hub.title(r) for r, x in filled)
        return [c for c in w["columns"] if not says_name(c)]

    def _tree_cell(self, w, r, c) -> str:
        """One of a tree row's columns: a state as its lozenge, anything else in words."""
        rt = self.hub.record_type(r.get("resourceType") or "") or self.hub.record_type(w["type"] or "")
        if rt is not None and w["source"] == "records":
            rt = self.hub.as_held(rt, r if r.get("resourceType") else {**r, "resourceType": w["type"]})
        lc = getattr(rt, "lifecycle", None) if w["source"] == "records" else None
        if lc and c["path"] in (lc["path"], lc.get("field")):  # a record being revised: the state in use, as its page says
            held = (w.get("in_force") or {}).get(f"{r.get('resourceType') or w['type']}/{r.get('id')}")
            return self._state_loz(held or schema.first(r, lc["path"]), rt)
        x = views_rows.cell(self.hub, w, r, c)
        return keep_dates(self._cell_words(x)) if x not in (None, "") else ""

    def _stack_bar(self, w, srt, counts: dict, named, title: str, shared: dict) -> str:
        """A stacked bar chart (``stack``): one bar split into its groups, each as wide as its share, then each group's
        words and number. Its own parts (``[[widget.column]]``) each hold some states, in its order (the groups none
        names after them, as Other); a lifecycle's part takes its first state's tone. ``shared``: the words for each
        state's key, where two workflows' words say whose they are (``state_keys``)."""
        from decimal import Decimal

        def num(ks):
            got = sum((Decimal(decimals.number(counts[k]) or 0) for k in ks), Decimal(0))
            return got, (str((w.get("texts") or {}).get(ks[0], counts[ks[0]])) if len(ks) == 1 else
                         decimals.words(got))
        spec, parts, used = w.get("board_columns") or [], [], set()
        for c in spec:
            ks = [k for k in counts if any(k in (s, named(s) if srt else s) for s in c["states"])]
            used.update(ks)
            n, text = num(ks) if ks else (Decimal(0), "0")
            parts.append({"label": c["label"] or " / ".join(named(s) for s in c["states"]),
                          "n": n, "text": text,
                          "tone": self._state_tone(c["states"][0], srt) if srt else ""})
        rest = [k for k in counts if k not in used]
        if spec and rest:
            n, text = num(rest)
            parts.append({"label": "Other", "n": n, "text": text, "tone": "default"})
        elif not spec:
            said = ((srt.lifecycle or {}).get("labels") or {}) if srt else {}   # a worked-out chart's are in words
            code = {**{words: k for k, words in said.items()}, **({srt.state_label(s): s for s in srt.states()} if srt else {})}
            code.update({words: k for k, words in shared.items()})
            parts = [{"label": named(k), "n": num([k])[0], "text": num([k])[1],
                      "tone": self._state_tone(code.get(k, k), srt) if srt else ""} for k in counts]
        top = sum((abs(p["n"]) for p in parts), Decimal(0))
        if not top:
            return self._view_empty(w)
        for i, p in enumerate(parts):
            p["cls"] = p["tone"] or f"vl-s{i % 8 + 1}"
        shown = [p for p in parts if p["n"]] or parts  # a part with none is left out, unless every part has none
        said = ", ".join(f"{p['label']} {p['text']}" for p in shown)
        bar = "".join(f"<span class='stack-part {p['cls']}' style='width:{float(100 * abs(p['n']) / top):.2f}%' "
                      f"title='{e(p['label'])}: {e(p['text'])}'></span>" for p in parts if p["n"])
        keys = "".join(f"<li><span class='stack-key {p['cls']}'></span>{e(p['label'])} <b>{e(p['text'])}</b></li>"
                       for p in shown)
        return (f"<div class='stackbar' role='img' aria-label='{e(title)}: {e(said)}'>{bar}</div>"
                f"<ul class='stack-legend'>{keys}</ul>")

    def _board_order(self, groups: dict, counts: dict, moving, reach=None) -> tuple[dict, dict]:
        """A board of a lifecycle has a column for each state its cards can be in, in the lifecycle's order."""
        if not moving:
            return groups, counts
        from .. import views as viewmod
        order = reach if reach is not None else viewmod.card_states(
            self.hub, moving, [r for rows in groups.values() for r in rows])
        groups = {k: groups.get(k, []) for k in order + [k for k in groups if k not in order]}
        return groups, {k: counts.get(k, 0) for k in groups}

    def _board_column(self, c, named, w, moving, back, me, placing: bool = False, head: bool = False, req=None) -> str:
        """One column of a board (``views.board_columns``): its name, its count (with a limit: "4 of 3", and said to be
        over it, never held to it: a card is still dragged in), its cards. A column holding several states is dropped
        on as its first state the card may move to (``data-states``); "Other" is no place to drop. In manual order
        (``placing``) the column is a place cards are dropped in, and its cards are in that order, whatever states
        they are in. ``head``: it is only the head over the lanes, whose cards are theirs. ``req``: the page it is on, when a
        record may be added at its end (``AddHere._column_box``)."""
        label = c["label"] or " / ".join(named(k) for k in c["states"])
        wip, over = c["wip"], bool(c["wip"]) and c["n"] > c["wip"]
        attrs = "" if c["other"] else f' data-col="{e(c["states"][0])}"'
        if len(c["states"]) > 1 and not c["other"]:
            attrs += f' data-states="{e(json.dumps(c["states"]))}"'
        if wip:
            attrs += f' data-wip="{wip}"'
        n = (f'<span class="n{" over" if over else ""}" data-n="{c["n"]}">{c["n"]} of {wip}</span>'
             f'<span class="over-note"{"" if over else " hidden"}>Over the limit</span>' if wip
             else f'<span class="n">{c["n"]}</span>')
        rows = c["rows"]
        mine = self._placed_by(me, w, rows) if placing else set()
        if placing:
            attrs += " data-slot"
            if len(c["states"]) > 1:  # one order over the states it holds (a rank is no one state's)
                path = state_keys.viewed(self.hub, w["type"]).field(w["rank"])["path"]
                rows = sorted(rows, key=lambda r: (not (v := schema.first(r, path)), v or ""))
        return (f'<section class="col{" over" if over else ""}"{attrs} aria-label="{e(label)}"><header>'
                f'<span class="col-name">{e(label)}</span>{n}</header>'
                + "".join(self._placeable(self._view_tile(w, r, moving, back, me), w, r) if _row_ref(w, r) in mine
                          else self._view_tile(w, r, moving, back, me) for r in rows)
                + ("" if head else self._column_rest(c, label, w))
                + (self._column_box(req, me, w, True, c, label) if req is not None else "") + "</section>")

    @staticmethod
    def _column_rest(c, label: str, w) -> str:
        """Under the last card of a column that draws only some of its records (the widget's ``limit``): how many of how
        many, and a link to the list of them all where there is one (``nova/board_rest.py``)."""
        shown = len(c["rows"])
        if shown >= c["n"]:
            return ""
        href = w["list_of"](c["states"], w.get("lane"), c["other"]) if w.get("list_of") else None
        lane = f", {w['title']}" if w.get("lane") is not None else ""
        go = f' <a href="{e(href)}">Open as a list<span class="vh">: {e(label + lane)}</span></a>' if href else ""
        return f'<p class="col-rest"><span class="col-rest-n">{shown} of {c["n"]}</span> shown.{go}</p>'

    def _view_lanes(self, req, me, w, fallback: str, *, live: bool) -> str:
        """A board with lanes (``views._lanes``): the widget's own head, then each lane as the board it would be
        alone, headed by its value. A card moves within the board it is on. The columns the widget names are in every
        lane; a column's limit counts it across all the lanes and is said once, in a head above the lanes, not in
        each."""
        from .. import views as viewmod
        srt = state_keys.viewed(self.hub, w["type"]) if w["source"] == "records" and w.get("type") else None
        spec = w.get("board_columns") or []
        plain = [{**c, "wip": None} for c in spec]  # the limit is the head's: a lane shows only how many it holds
        out = []
        for k, cols in w["lanes_of"].items():
            words = (w.get("lane_names") or {}).get(k) or self._group_words(srt, {**w, "group_by": w["lanes"]}, k)
            one = {**w, "lanes_of": None, "lane": k, "groups": cols, "counts": w["lane_columns"][k],
                   "title": words, "total": w["lane_counts"][k], "board_columns": plain, "quick": []}
            html = self.view_widget(req, me, one, fallback, live=live).replace("<h2>", "<h3 class='lane-name'>", 1)
            out.append(f"<section class='lane' aria-label='{e(words)}'>{html.replace('</h2>', '</h3>', 1)}</section>")
        top = ""
        if any(isinstance(c.get("wip"), int) and not isinstance(c["wip"], bool) and c["wip"] > 0 for c in spec):
            moving = self._board_moves(me, w) if live else None
            groups, counts = self._board_order(w["groups"], w["counts"], moving, w.get("reach"))
            lifecycle = bool(srt and srt.lifecycle and w["group_by"] in (srt.lifecycle["path"],
                                                                         srt.lifecycle.get("field")))
            named = ((lambda k: (w.get("stage_words") or {}).get(k) or self._state_words(srt, k)) if lifecycle
                     else (lambda k: self._group_words(srt, w, k)))
            heads = "".join(self._board_column({**c, "rows": []}, named, w, None, "", me, head=True)
                            for c in viewmod.board_columns(spec, groups, counts, w.get("reach")))
            top = f"<div class='board lane-head' aria-label='Column limits, over all rows'>{heads}</div>"
        head = f"<h2>{e(w['title'] or fallback)} <span class='badge'>{w['total']}</span></h2>"
        return (f"<div class='section'>{head}{self._quick_chips(req, w)}<div class='lanes'>{top}{''.join(out)}</div>"
                f"</div>")

    def _placed_by(self, me, w, rows: list[dict]) -> set[str]:
        """Those of a widget's rows its reader may put in a place, by reference: the ones they may edit (``Hub.place_record``)."""
        return self.hub.those(me, "edit", [r if r.get("resourceType") else {**r, "resourceType": w["type"]} for r in rows],
                              reach=self.reach_of(me))

    @staticmethod
    def _placeable(html_: str, w, r) -> str:
        """A row or card of a widget in manual order that its reader may place: dragged to a place (``assets.py``,
        ``ranked``), by the record it is and the version the page drew."""
        ref = _row_ref(w, r)
        ver = str((r.get("meta") or {}).get("versionId", ""))
        return re.sub(r"^<(a|div|li) ", lambda m: f'<{m.group(1)} data-place="{e(ref)}" data-version="{e(ver)}" '
                                                  f'draggable="true" ', html_, count=1)

    def _ranked_list(self, req, me, w, head: str, cols: list, live: bool, change=None) -> str:
        """A list in manual order (``order = "rank"``), as it is split into sections when it says (``sections``): a
        section for each record the field may point at, then one for the rows that point at none. Whoever may edit
        the type drags a row to a place, and to another section, which sets the field with its place."""
        rt = state_keys.viewed(self.hub, w["type"])
        may = bool(live and rt and self._may_write(me, rt.id))
        split = w.get("split")
        shown = [*w["rows"], *(r for x in split["sections"] for r in x["rows"]), *split["unsectioned"]] if split else w["rows"]
        mine = self._placed_by(me, w, shown) if may else set()

        def row(r) -> str:
            li = f'<li class="rank-row">{self._list_row(w, r, cols, change)}</li>'
            return self._placeable(li, w, r) if _row_ref(w, r) in mine else li
        if split is None:
            items = "".join(row(r) for r in w["rows"])
            body = (f'<section class="rank-sec" data-slot><ul class="dash-list rank-items" data-items>{items}</ul>'
                    f'</section>' if (items or may) else "<p class='muted'>Nothing yet.</p>") + self._widget_box(req, me, w, live)
        else:
            def sec(ref, title: str, rows: list, offered: bool = True) -> str:
                label = f'<a href="{e(self.record_href(ref))}">{e(title)}</a>' if ref else e(title)
                slot = " data-slot" if offered else ""  # a section the list does not offer takes no drop
                return (f'<section class="rank-sec"{slot} data-section="{e(ref or "")}" aria-label="{e(title)}">'
                        f'<h3 class="rank-h">{label} <span class="badge">{len(rows)}</span></h3>'
                        f'<ul class="dash-list rank-items" data-items>{"".join(row(r) for r in rows)}</ul>'
                        + (self._widget_box(req, me, w, live, {split["field"]: ref} if ref else None, title) if offered else "") + "</section>")
            body = "".join(sec(x["ref"], x["title"], x["rows"], x.get("offered", True)) for x in split["sections"]) \
                + sec(None, split["label"], split["unsectioned"])
        cfg = {"kind": "list", "rank": w["rank"], **({"sections": split["field"]} if split else {}),
               **({"offers": w["offers"]} if split and w.get("offers") else {})}
        hint = ("<p class='muted small'>Drag a row to a place"
                + (" or into another section" if split else "") + ", or press Alt with the up or down arrow on one."
                "</p>") if may else ""
        return (f"<div class='section'>{head}{hint}<div class='ranked' data-ranked='{e(json.dumps(cfg))}'>{body}"
                f"</div></div>")

    def _view_month(self, req, w, title: str, live: bool) -> str:
        """A calendar widget's month or week (``views_calendar.month``), with links to those beside it and to the other of the two: which
        one is in the address (``month<n>=2026-12``, ``week<n>=2026-12-07``), so it is shared and kept as the page's address is."""
        from .. import views_calendar
        from .month import draw, name_of
        first, today, zone = w["first"], self.hub.engine.now().date(), self.hub.engine.zone()
        dated, cols = views_calendar.date_of(self.hub, w), [c for c in w["columns"] if c["path"] not in ("title", w["date"])]

        def entry(r) -> str:
            at = clock.shown(dated(r), zone)[11:16]
            title = self.hub.title(r)
            rest = " · ".join(x for c in cols if (x := str(self._cell_words(w["value"](r, c["path"])))) not in ("", title))
            return (f'<a href="{e(self._view_href(w, r))}">' + (f'<span class="month-at">{e(at)}</span> ' if at else "")
                    + f'{self._key_tag(w, r)}{keep_dates(title)}</a>{self.row_lock(w, r)}' + (f'<span class="about">{keep_dates(rest)}</span>' if rest else ""))

        weekly = isinstance(first, views_calendar.Week)

        def link(to, words: str, label: str) -> str:
            q = {k: v for k, v in req["query"].items() if k not in (f"month{w['place']}", f"week{w['place']}")}
            if isinstance(to, views_calendar.Week):
                q[f"week{w['place']}"] = to.isoformat()
            elif to != today.replace(day=1):
                q[f"month{w['place']}"] = f"{to:%Y-%m}"
            href = req.get("shown", req["path"]) + (f"?{urllib.parse.urlencode(q, doseq=True)}" if q else "")
            return f'<a class="btn secondary" href="{e(href)}" aria-label="{e(label)}">{words}</a>'
        nav = ""
        if live:
            before, after = views_calendar.beside(first, -1), views_calendar.beside(first, 1)
            now = views_calendar.week_of(today) if weekly else today.replace(day=1)
            this, other = "This week" if weekly else "This month", views_calendar.other(first, today)
            nav = (f'<nav aria-label="{e(title)}: {"week" if weekly else "month"}">' + link(before, "‹", name_of(before))
                   + link(now, this, f"{this}, {name_of(now)}") + link(after, "›", name_of(after))
                   + link(other, "Month" if weekly else "Week", f"As a {'month' if weekly else 'week'}, {name_of(other)}") + "</nav>")
        cut = (f'<p class="muted dash-aside">Only the first {len(w["rows"])} of {w["total"]} are drawn.</p>' if w["total"] > len(w["rows"]) else "")
        if n := w.get("undated"):
            cut += f'<p class="muted dash-aside">{n} with no date.</p>'
        none = f"<p class='muted dash-empty'>{e(w.get('empty') or 'Nothing in ' + (name_of(first).replace('Week', 'the week') if weekly else name_of(first)) + '.')}</p>"
        return draw(first, {d: [entry(r) for r in rs] for d, rs in w["days"].items()}, today, title=title, nav=nav, empty=none, cut=cut)

    def _quick_chips(self, req, w) -> str:
        """A board's quick filters: a toggle chip each, the ones on kept in the address (``quick<n>=0,2``), so a
        chip is a link, shared and kept by the page's address. Chips switched on combine with AND."""
        if not w.get("quick"):
            return ""
        key, on, q = f"quick{w['place']}", w.get("quick_on") or [], dict(req["query"])
        chips = []
        for i, c in enumerate(w["quick"]):
            now = sorted((set(on) ^ {i}))
            q2 = {k: v for k, v in q.items() if k != key}
            if now:
                q2[key] = ",".join(str(x) for x in now)
            href = req.get("shown", req["path"]) + (f"?{urllib.parse.urlencode(q2)}" if q2 else "")
            chips.append(f'<a class="chip{" on" if i in on else ""}" href="{e(href)}" '
                         f'aria-pressed="{"true" if i in on else "false"}" role="button">{e(c["label"])}</a>')
        return f'<div class="filters quick" role="group" aria-label="Quick filters">{"".join(chips)}</div>'

    def _view_href(self, w, r) -> str:
        if w["source"] == "records":
            return self.record_href(f"{r.get('resourceType') or w['type']}/{r['id']}")
        if w["source"] == "signatures":  # a sign-off opens the record it is on
            return self.record_href(r["record"])
        return self.item_href(r) if w["source"] == "items" else self.run_href(r)

    def _cell_words(self, v) -> str:
        """A view's value as a person reads it: Yes or No, a number as written (200, 12.30), a time the hub kept in
        the organization's zone (the track keeps instants in UTC)."""
        if v is None:
            return ""
        if isinstance(v, bool):
            return "Yes" if v else "No"
        if isinstance(v, decimals.Decimal):
            return decimals.words(v)
        if isinstance(v, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d.*", v):
            return clock.shown(v, self.hub.engine.zone())
        return str(v)

    def _key_tag(self, w, r) -> str:
        """A record's key, muted, to go before its name on a card, a list row or a tree row (WEB-3): none for a row
        that is no record, or a record with no key."""
        key = self.hub.key_shown(r) if w["source"] == "records" else ""
        return f'<span class="key">{e(key)}</span> ' if key else ""

    def _markdown_cell(self, w, path: str, val) -> str | None:
        """A value of a formatted-text (markdown) field in a view's table, as its reader sees it (a link is a link, not its
        marks); None for any other column. Raw marks such as ``[words](https://…)`` never show in a cell."""
        if not isinstance(val, str) or w.get("source") != "records" or not w.get("type"):
            return None
        rt = state_keys.viewed(self.hub, w["type"])
        f = next((x for x in rt.fields if x["path"] == path), None) if rt else None
        if not f or f["type"] != "markdown":
            return None
        from .. import markup
        return markup.inline(visibility.text_told(self.hub, rt, val, self._shut))

    def _list_row(self, w, r, cols: list, change=None) -> str:
        """A list's row: its first column opens the record, the others that have a value beside it, and with ``change``
        (``InPlace.cell_changer``) those with none that may be given one."""
        beside = ((c, keep_dates(self._cell_words(views_rows.cell(self.hub, w, r, c)))) for c in cols[1:])
        return self._view_cell(w, r, cols[0], True, tag=True, change=change) + "".join(
            f' <span class="muted">{x}</span>' for x in (
                change(r, c, words, False, False) if change else words for c, words in beside) if x)

    def _view_cell(self, w, r, c, first, tag: bool = False, change=None) -> str:
        """A row's value in a view's table or list, as HTML: a date in it is kept whole ("2026-11-" / "30" never).
        ``tag``: the first cell of a list row, which is led by its record's key (a table has a Key column). ``change``: what
        makes it the link that changes the value, where the member may (``InPlace.cell_changer``)."""
        val = views_rows.cell(self.hub, w, r, c)
        change = None if c.get("days_until") else change   # (worked out: nothing to change)
        text = self._markdown_cell(w, c["path"], val) if not first else None
        text = keep_dates(self._cell_words(val)) if text is None else text
        if tone := getattr(val, "tone", ""):   # words chosen by condition, in their tone
            text = f'<span class="loz words {self.TONE_CLASS.get(tone, "default")}">{text}</span>'
        shown = (f'<a href="{e(self._view_href(w, r))}">{text or e(self.hub.title(r) if views_rows.LINE in r else r.get("id", ""))}</a>'
                 + (self._kind_badge(w["type"], r) if w.get("every_kind") else "") if first else text)
        return ((self._key_tag(w, r) if tag and first else "") + (change(r, c, shown, first, True) if change else shown)
                + (self.row_lock(w, r) if first else ""))

    def _board_moves(self, me, w):
        """The record type whose lifecycle a board widget shows (grouped by its state), when the member may move
        its records; else None."""
        if w["kind"] != "board" or w["source"] != "records":
            return None
        rt = state_keys.viewed(self.hub, w["type"])
        lc = rt.lifecycle if rt else None
        if not lc or w["group_by"] not in (lc["path"], lc.get("field")) or not self._may_write(me, rt.id):
            return None
        return rt

    def _record_moves(self, rt, rec, me, back: str = "") -> dict:
        """Where a record's card may go: the moves its page offers this member now (``Hub.move_options``: the
        record page's reasons; not those only a workflow makes, which its step's form makes). One that asks for
        nothing is made at once (``how`` "post"); one that asks for something, or says something first
        (``Hub.move_asks``, ``confirm``), opens its transition screen in a dialog ("screen", at ``href``). The record's
        own type moves it (a board of an abstract type holds records of the types under it). The edges its workflow's
        open step may take come after (``_edge_moves``)."""
        hub = self.hub
        rt = hub.record_type(rec.get("resourceType") or "") or rt
        ref, raw = f"{rt.id}/{rec['id']}", hub.records.read(rt.id, rec["id"]) or rec
        now, out = hub.type_for(rt, raw), {}
        for o in hub.move_options(me, now, ref, raw):
            t = o["t"]
            if o["why"] or t["by"] == "workflow" or t["to"] in out:
                continue
            asks = bool(t.get("confirm")) or hub.move_asks(me, now, ref, raw, t)
            q = urllib.parse.urlencode({"to": t["to"], **({"_back": back} if back else {})})
            out[t["to"]] = {"how": "screen" if asks else "post",
                            "label": (t["label"] if t.get("label") and not t["label"].startswith("Move to ")
                                      else self._state_words(rt, t["to"])) + ("…" if asks else ""),
                            **({"href": f"/records/{ref}/move?{q}"} if asks else {})}
        for to, m in self._edge_moves(rt, raw, me, back).items():
            out.setdefault(to, m)
        return out

    def _edge_moves(self, rt, raw: dict, me, back: str = "") -> dict:
        """Where a record moved by its workflow's edges may go from here: the open step's outcome the member may give, one
        per state it leads to. One that asks for nothing (``Engine.asks_first``) is ``{"how": "post", "label", "item",
        "outcome"}``: a drop on its column does the step, and so makes the move (``_post_move``). Any other opens the
        dialog its record page opens for it, its required person picker among them (``{"how": "screen", "label",
        "href"}``); the step is done, and the record moves, when that is submitted."""
        hub, ref = self.hub, f"{rt.id}/{raw['id']}"
        rt = hub.type_for(rt, raw)
        lc = rt.lifecycle
        opened = hub.open_step(rt, ref) if lc else None
        if not opened:
            return {}
        run, wf, step, item = opened
        cur = schema.first(raw, lc["path"])
        if step.at_state != cur or not hub.engine.eligibility(me, item)[0]:
            return {}
        # a step with outcomes ends by one of them, each an edge; a step with none ends by its one way on
        edges = set(hub.engine.open_outcomes(run, step, me, item)) if step.outcomes else {step.on_edge}
        shut = hub.engine.ways_refused(me, run, step)   # nor one a gate keeps shut
        edges = {x for x in edges if hub.engine.exit_open_to(me, item, step, x) and (x if step.outcomes else "") not in shut}   # only the exits they take
        verb = "decide" if step.kind == "gate" else "answer"
        iid = item.get("id") or item.get("_id")
        out = {}

        def way(label: str, outcome: str) -> dict:
            if not hub.engine.asks_first(me, run, step, outcome):
                return {"how": "post", "label": label, "item": iid, "outcome": outcome}
            q = urllib.parse.urlencode({**({"outcome": outcome} if outcome else {}), **({"_back": back} if back else {})})
            return {"how": "screen", "label": f"{label}…", "href": f"/items/{iid}/{verb}" + (f"?{q}" if q else "")}
        for t in lc["transition"]:
            if (t["by"] != "workflow" or t.get("edge") not in edges or t["to"] == cur or t["to"] in out
                    or t.get("abandon") or t.get("entry") or not schema.leaves(lc, t, cur)):
                continue
            out[t["to"]] = way(t["label"], t["edge"] if step.outcomes else "")
        from ..states import resting_stops
        rests = resting_stops(wf.shape or {}, rt.states())  # an outcome's column: the record stays, the work ends there
        for x in (wf.shape or {}).get("edges") or []:
            if x.get("id") not in edges or x.get("from") != cur or not step.outcomes:
                continue
            for to in x.get("lands") or ():
                if rests.get(to) == cur and to not in out:
                    out[to] = way(x.get("label") or self._state_words(rt, to), x["id"])
        return out

    def _view_tile(self, w, r, moving=None, back: str = "", me=None) -> str:
        from ..views import shown_columns
        cols = shown_columns(w)
        first = views_rows.cell(self.hub, w, r, cols[0])
        more = cols[1:]
        title = self.hub.title(r) if w["source"] == "records" else ""
        rtype = self.hub.record_type_for_reading(r.get("resourceType") or "") if title else None
        if rtype is not None and title in (rtype.label, rtype.id) and not rtype.title:
            title = ""  # a type nothing titles is named by its kind: that tells the cards apart no better than a column does
        if title:  # the card is headed by the record's title, whatever column comes first (a status leads none)
            if cols[0]["path"] != "title" and str(self._cell_words(first) or "") != title:
                more = cols
            first = title

        def said(c, x):  # a bare number on a card says what it counts by its column: "Revision 5", never "5"
            words = self._cell_words(x)
            number = isinstance(x, (int, float, decimals.Decimal)) and not isinstance(x, bool)
            return f"{c['label']} {words}" if number and c.get("label") else words
        rest = " · ".join(said(c, x) for c, x in ((c, views_rows.cell(self.hub, w, r, c)) for c in more) if x not in (None, ""))
        inner = (f'<div class="t">{self._key_tag(w, r)}{keep_dates(self._cell_words(first) or r.get("id", ""))}{self.row_lock(w, r)}</div>'
                 + (f'<div class="about">{keep_dates(rest)}</div>' if rest else ""))
        if moving and w.get("mixed"):
            moving = self._card_type(me, r)
        if not moving:
            return self.board_card(inner, self._view_href(w, r), "", "", "", {}, "", {})
        ver = str((r.get("meta") or {}).get("versionId", ""))
        own = r.get("resourceType") or moving.id  # a board of an abstract type holds records of the types under it
        moves, cols = self._record_moves(moving, r, me, back), None
        flows = state_keys.of(self.hub, me, moving)
        if not w.get("mixed"):
            moves = {flows.key(r, to, moving.id): m for to, m in moves.items()}
        if w.get("mixed"):  # the states of its own type it may go to in each column, in their order: a drop makes the first, and gives nothing up
            held = self.hub.as_held(moving, r)
            cols = {c: [st for st in moves if held.progress(st) == c and not held.given_up(st)] for c in schema.PROGRESS}
        return self.board_card(inner, self._view_href(w, r), "", f"{own}/{r['id']}", str(first or r["id"]),
                               moves, f"/records/{own}/{r['id']}/move",
                               {"_version": ver, "_back": back, "_ask": "1"}, cols)

    def _card_type(self, me, r):
        """The type of a card on a board of records of any type, when it has states and the member may move its records; else None."""
        rt = self.hub.record_type(r.get("resourceType") or "")
        return rt if rt is not None and rt.lifecycle and self.hub.may(me, "edit", r, reach=self.reach_of(me)) else None

    # ------------------------------------------------------------------------------------------ modules
    @staticmethod
    def _left_out_html(waits: list[tuple[str, str]], what: str) -> str:
        """The records a part ships that are not there, each with why (``Hub.shipped_waiting``)."""
        return (f'<div class="flash warning" role="status"><p><b>{e(what)}.</b> Nova tries again after the next approval.</p><ul>'
                + "".join(f"<li>{e(r)}: {e(why)}</li>" for r, why in waits) + "</ul></div>") if waits else ""

    def _what_waits_html(self, me: dict) -> str:
        """Every version there is to put into force, and the one button for all of them: the modules, the overlay and its connectors."""
        hub, waits = self.hub, self.hub.what_waits()
        parts = waits["parts"]
        if not parts:
            return ""
        rows = []
        for x in parts:
            module = x["kind"] == "module"
            what = e(x["what"][0].upper() + x["what"][1:])
            what = f'<a href="/modules/{e(x["id"])}">{what}</a>' if module else what
            stranger = hub.module_other_publisher(x["id"]) if module else None
            rows.append(f"<tr><td>{what}"
                        + (f"<br><span class='error'>Check who made it: {e(stranger)}.</span>" if stranger else "")
                        + f"</td><td>{e(x['version'])}</td><td>{e(str(x['have'] or 'none'))}</td><td>"
                        + (", ".join(self.who(r) for r in x["reviewed_by"]) if x["reviewed_by"] else
                           "nobody yet: on its page" if module else "nobody yet: nova overlay review") + "</td></tr>")
        missing = hub.not_reviewed(me, parts)
        two = any(x["rule"][0] for x in parts)
        barred = hub.ask_refusal(me, MODULES)
        hidden = f'<input type="hidden" name="digest" value="{waits["seen"]}">'
        shown = ""
        if waits["settings_seen"]:
            hidden += f'<input type="hidden" name="settings_digest" value="{waits["settings_seen"]}">'
            shown = "".join(self.settings_beside(mid, m) for mid, m in waits["settings"].items())
        if first := waits["first"]:
            words = hub.said_first(first)
            act = f'<p>{e(words[0].upper() + words[1:])}: ' + ", ".join(f'<a href="/modules/{e(m)}">{e(m)}</a>' for m in first) + ".</p>"
        elif barred:
            act = f'<p class="muted">{e(schema.sentence(barred))}.</p>'
        elif not missing:
            many = len(parts) > 1
            act = (f'<form method="post" action="/modules/upgrade" class="inline">{hidden}<button class="primary" data-confirm="Upgrade '
                   f'{f"all {len(parts)}? You sign each of them in" if many else e(parts[0]["what"]) + "? You sign it in"}.">'
                   f'{"Upgrade all of it" if many else "Upgrade it"}</button></form>')
        else:
            held = hub.held_words(me["id"], *{r for x in parts for r in x["reviewed_by"]})
            act = f'<p class="muted">It can be upgraded once {another(two)} has reviewed {e("; ".join(missing))}.</p>'
            if held:
                act += f'<p class="muted">{e(held)}</p>'
            if all(x["reviewed_by"] and (x["rule"][1] or hub.review_stands(me, x["reviewed_by"], x["rule"])) for x in parts) and hub.may_approve_alone(me, "you reviewed it"):
                act += self._alone_form(me, "/modules/upgrade", hidden, label="Upgrade alone, as the organization's owner")
        left = "".join(f"<li>{e(why[0].upper() + why[1:])}.</li>" for why in waits["left"])
        return (f'<section class="card" id="what-waits"><h2>Waiting to be put into force</h2><p class="muted">All of it is upgraded together, '
                f'or, when any of it is refused or fails, none of it.</p><div class="tablewrap"><table><thead><tr><th scope="col">What</th>'
                f'<th scope="col">Version</th><th scope="col">In force</th><th scope="col">Reviewed by</th></tr></thead><tbody>'
                + "".join(rows) + f"</tbody></table></div>{f'<p>No part of it:</p><ul>{left}</ul>' if left else ''}{shown}{act}</section>")

    ADD_MODULE = (
        '<section class="card settings stack" id="add-module" style="max-width:760px"><h2>Add a module</h2>'
        '<p class="muted">A module file (.nova-module) from a publisher this Nova trusts. Nothing of it runs until one policy owner '
        'has reviewed it and another installs it.</p>'
        '<form method="post" action="/modules/add" enctype="multipart/form-data" class="stack">'
        '<div class="field"><label>Module file<input type="file" name="file" required accept=".nova-module" '
        f'data-max-bytes="{module_package.MAX_PACKAGE}"></label></div>'
        '<div class="filters"><button class="primary">Add the module</button></div></form></section>')

    @staticmethod
    def _module_changes_html(plan: dict) -> str:
        """The module's own note of what this version changed (``changes`` in its module.json), in its words; and each action none of its
        workflows names."""
        note, idle = (plan or {}).get("changes") or "", (plan or {}).get("unnamed") or ()
        said = f"<div class='warn'>No workflow of this module names {e(', '.join(idle))}, so nothing runs {'it' if len(idle) == 1 else 'them'}.</div>" if idle else ""
        if not note:
            return said
        paras = "".join(f"<p>{e(p.strip())}</p>" for p in note.split("\n\n") if p.strip())
        return f"{said}<div class='card module-changes'><h3>What changed in version {e(plan['version'])}</h3>{paras}</div>"

    def page_module(self, req, mid):
        """The page of a module, for a policy owner: its record's, where it has one (``nova/module_records.py``); a module that came with Nova
        and was never installed has none."""
        from ..hub import Denied
        me = req["me"]
        if not self._owner(me):
            raise Denied("a policy owner manages modules")
        if (ref := self.hub.module_ref(mid)) and self._may_read(me, ref.partition("/")[0]) and not self.hub.kept_from(me, ref):
            return self.page_record(req, *ref.split("/", 1))
        says = self._module_says(req, mid)
        return self.layout(req, says.title, says.body, crumbs=[says.among])

    def _module_says(self, req, mid: str, recorded: bool = False) -> Says:
        """What a policy owner reads of a module and does with it: what there is to put into force, its review, and its removal. ``recorded``: on
        the page of its record, which is there when nothing else of the module is, and has the removal last (``InstalledPages.module_said``)."""
        from ..hub import NotFound
        me, hub, among = req["me"], self.hub, self.installed_among(mid)
        noun = hub.part_kind(mid)
        st = hub.module_status(mid)
        installed = st["installed"]
        out = [self._upgrade_failed_html()]
        if st["state"] == "not_running":
            out.append(f'<div class="flash error" role="alert"><p><b>Installed, not running.</b> {e(st["why"])}: '
                       f'{e(st["next"])}.</p></div>')
        look = None   # the version there is to put in force, else the one in force
        package = hub.waiting_package(mid)
        try:
            look = hub.module_looked_at(mid)
        except FileNotFoundError:
            if not installed and not package and recorded:
                return Says(f"{noun.title()} {mid}", "".join(out) + '<p class="muted">There is nothing of it here to install: add its file to have it '
                            'again.</p>', among)
            if not installed and not package:
                raise NotFound(f"there is no {noun} {mid} " + ("here" if noun == "connector" else "in the modules directory")
                               + ", and no package of it waits") from None
        except ValueError as exc:
            if st["running"]:
                look = hub.module_as_in_force(mid)   # what came with Nova does not read: said below, with what runs
            elif not installed:
                out.append(f'<div class="flash error" role="alert"><p><b>It does not read.</b> {e(str(exc))}</p></div>')
        drop = ""
        if package:   # taken back as it was added: by one policy owner
            drop = (f'<form method="post" action="/modules/{e(mid)}/drop" class="inline"><button class="secondary" data-confirm="Drop '
                    f'version {e(package["version"])} of {e(mid)}? Its file can be added again.">Drop it</button></form>')
        lost = hub.package_offered(mid)[1] is not None
        if lost:   # its files do not read any more: said by itself, not with what else there is to put in force
            out.append(f"<div class='section'><h2>Version {e(package['version'])} was added</h2>" + self._module_other_html(mid)
                       + self._module_package_html(package) + f"<div class='filters'>{drop}</div></div>")
            package, drop = None, ""
        if installed:
            out.append(self._left_out_html(hub.shipped_waiting(mid), "Records it ships that could not be written yet"))
        name = look.organization.get("name", mid) if look is not None else f"{noun.title()} {mid}"
        if look is None:   # nothing to say of it but that; an installed one can still be removed
            return Says(name, "".join(out) + (self._module_removal_html(me, mid) if installed and not recorded else ""), among)
        plan = hub.module_plan(mid, look)
        out.append(self._own_versions_html(me, mid, look, plan))
        rows = [("unread", "Its code sends an agent's words unread, or reads words strangers wrote"),
                ("code_says", "What its actions may read and write, and for whom: putting this version in force approves it"),
                ("asks", "It asks to reach these. No agent does until the organization approves it, on Settings under Where data goes"),
                ("clashes", "Refused: these belong to someone else, so the module cannot change them"),
                ("handed_over", "Handed over to another module, with who may do what"),
                ("along", "Modules upgraded with it: each is reviewed first, as this one is"),
                ("code_names", "Your organization's own code names what is handed over: change it after the upgrade"),
                ("new", "Arrive active"),
                ("remarked", "Only their remarks or layout differ: put in force as they are, with no approval"),
                ("changed", "Changed: in force with the upgrade"),
                ("kept", "Stay as the organization has them, for it changed or retired these itself: the module's text is proposed, for another policy owner to compare"),
                ("pending", "Already proposed, waiting for approval"),
                ("removed", "Retired: this version no longer has them"),
                ("stays_retired", "Left retired: a policy owner retired these here, and the module has not changed them"),
                ("records", "Records it ships"),
                ("records_refused", "Refused: these records cannot begin as their files say, so nobody signs for this version"),
                ("records_left_out", "Left out: what the organization changed itself asks for more before these may be as their files say. Somebody may make them by hand"),
                ("roles", "New groups"), ("data_classes", "New access classes"),
                ("grants_added", "Access it gives"), ("grants_removed", "Access it takes back"),
                ("standard", "What Standard says then")]
        reviewers = [r for r in plan["reviewed_by"]]
        two, may = hub.review_rule("module", mid, look)

        def review_words(what: str) -> str:
            if reviewers:
                return "Reviewed by " + ", ".join(self.who(r) for r in reviewers) + "."
            if not two:
                return f"Not reviewed yet: a policy owner reviews {what} before it is put into force."
            owner_may = may and hub.may_approve_alone(me, "you reviewed it")
            return (f"Not reviewed yet: a policy owner reviews {what} before another one puts it into force."
                    + (" As the organization's owner you may do both, with a reason." if owner_may else ""))
        have = hub.module_version(mid) if installed else None
        same_version = installed and str(have) == str(plan["version"])
        older = bool(have) and packmod.version_key(plan["version"]) < packmod.version_key(have)
        what = "Install" if not installed else "Go back" if older else "Upgrade"
        again = (not installed) and bool(hub.track.trusted({"action": "module.removed", "subject": f"module:{mid}"}, limit=1))
        heading = (f"Install version {e(plan['version'])}" + (" again" if again else "") if not installed else
                   f"Other files of version {e(plan['version'])} came with this Nova" if plan["needs_review"] and same_version else
                   (f"{'Go back' if older else 'Upgrade'} from version {e(have)} to version {e(plan['version'])}" if have else
                    f"Upgrade to version {e(plan['version'])}") if plan["needs_review"] else
                   f"Version {e(plan['version'])} is running" if st["running"] else
                   f"Version {e(plan['version'])} is installed, not running")
        out.append(f"<div class='section'><h2>{heading}</h2>")
        if not lost:
            out.append(self._module_other_html(mid))
        if package:
            out.append(self._module_package_html(package))
        if stranger := hub.module_other_publisher(mid):
            out.append(f'<div class="flash warning" role="status"><p><b>Check who made it.</b> '
                       f'{e(stranger[0].upper() + stranger[1:])}.</p></div>')
        out.append(self._three_texts_html(me, mid, look))
        needs = hub.module_needs(mid, look.requires)
        if needs:  # what must be installed first, and whether it is
            said = {"running": "installed and running", "not_running": "installed, but not running here",
                    "available": "not installed: install it first"}
            out.append("<p>It builds on " + ", ".join(
                f"<b>{e(n['module'])}</b> ({e(said[n['state']])})" for n in needs) + ".</p>")
        if installed and not plan["needs_review"]:
            out.append("<p class='muted'>" + (f"The organization runs the copy of this {noun} it keeps: there is nothing to "
                       "upgrade." if st["running"] else "Its files are the ones put into force, but this server is not "
                       "running its code.") + f"</p>{drop}")
        else:
            brought = [c for _, c in hub.brought_with(look)]
            two, may = strictest([(two, may), *(hub.review_rule("module", c.id, c) for c in brought)])
            for c in brought:   # one review covers both, so who reviewed only one of them has not reviewed this
                reviewers = [r for r in reviewers if r in hub.module_code_reviewers(c.id, c)]
            review = review_words("it, with what is installed with it," if brought else f"the {noun} (its code and definitions)")
            may_put = hub.review_stands(me, reviewers, (two, may))
            told = "".join(
                f'<div class="flash info" id="brings-connector"><p><b>The {e(c.organization.get("name", c.id))} connector is '
                f'installed with it.</b> This one approval puts both into force, or neither.</p></div>'
                + self.connector_told(c) + self.connector_settings_html(me, c.id, c, asked_with=mid) for c in brought)
            if installed:
                out.append(self._module_changes_html(plan) + told)
                for other in dict.fromkeys(x for x, _, _ in plan["held"]):   # in force with this upgrade, or neither is
                    out.append(f"<h3>Changed in the {e(other)} module: in force with this upgrade</h3><ul>" + "".join(
                        f"<li>{e(label)}" + ("<ul class='muted'>" + "".join(f"<li>{e(n)}</li>" for n in notes) + "</ul>" if notes else "")
                        + "</li>" for x, label, notes in plan["held"] if x == other) + "</ul>")
                out.append(f"<p>Its code (pack.py) is <b>{'changed' if plan['code_changed'] else 'unchanged'}</b>. "
                           f"{review}</p>")
                shown = rows
            else:  # an install puts all of it in force at once: what arrives, not the changelog of an upgrade
                out.append(f"<p>Its code (pack.py) runs once it is installed. {review}</p>" + told)
                arrives = sorted(x for k in ("new", "changed", "kept", "same", "remarked") for x in plan[k])
                if arrives:
                    out.append("<h3>Arrive in force when you install</h3><ul>" + "".join(
                        f"<li>{e(x)}</li>" for x in arrives) + "</ul>")
                out.append("<p class='muted'>" + (f"Nothing waits for approval: {'another' if [r for r in reviewers if r != me['id']] else 'a'} "
                           f"policy owner reviewed the {noun}, and installing it is signed by you." if may_put else
                           "The review is the approval of all this: once it is installed, nothing of it waits for another.") + (" Records it left when it was removed open again, and "
                           "people who were in its groups are in them again." if again else "") + "</p>")
                shown = [r for r in rows if r[0] in ("unread", "asks", "clashes", "records", "records_refused", "roles", "data_classes", "grants_added", "standard")]
            for key, label in shown:
                if plan[key]:
                    lines = [self._grant_line(x) if key.startswith('grants_') else ' '.join(x) if isinstance(x, list) else x
                             for x in plan[key]]
                    # what a changed one changes is said here, to whoever reviews the version: the review is its approval
                    says = hub.upgrade_impact(look, plan[key]) if key == "changed" else {}
                    items = "".join(f"<li>{e(x)}" + ("<ul class='muted'>" + "".join(f"<li>{e(n)}</li>" for n in says[x]) + "</ul>" if says.get(x) else "")
                                    + "</li>" for x in dict.fromkeys(lines))   # a writer's four tuples read as one
                    out.append(f"<h3>{e(label)}</h3><ul>{items}</ul>")
            if may_put and plan["lines"]:
                out.append(self._new_lines_html(look, plan["lines"]))
            if may_put:
                out.append(self._new_screens_html(me, plan["screens"]))
            buttons = ""
            seen = f'<input type="hidden" name="digest" value="{e(look.digest)}">'   # what is read here is what is signed for
            if signs := hub.settings_digest(look, brought):
                seen += f'<input type="hidden" name="settings_digest" value="{signs}">'
                out.append(self.settings_beside(mid, look))
            barred = hub.ask_refusal(me, MODULES)
            if barred:
                buttons += f"<p class='muted'>{e(schema.sentence(barred))}.</p>"
            if me["id"] not in reviewers and not plan["records_refused"] and not barred:
                buttons += (f'<form method="post" action="/modules/{e(mid)}/review-code" class="inline">{seen}<button '
                            f'class="secondary" data-confirm="Sign that you reviewed {e(mid)} {e(plan["version"])}, '
                            f'its code and definitions?">I have reviewed it</button></form>')
            if may_put and not plan["clashes"] and not barred:
                action = "/modules" if not installed else f"/modules/{e(mid)}/upgrade"
                sure = f'Go back to version {e(plan["version"])} of {e(mid)}' if older else f'{what} {e(mid)}'
                buttons += (f'<form method="post" action="{action}" class="inline"{' id="module-change"' if plan["lines"] or plan["screens"] else ""}><input type="hidden" name="name" '
                            f'value="{e(mid)}">{seen}<button class="primary" data-confirm="{sure}? You sign it '
                            f'in.">{what}</button></form>')
            elif reviewers and not may_put and not barred:
                alone = may and not plan["clashes"] and hub.may_approve_alone(me, "you reviewed it")
                held = hub.held_words(me["id"], *reviewers)
                whose = ("You reviewed it" if me["id"] in reviewers else
                         "Whoever reviewed it signs in by what you gave them, or answers to you")
                said = e(held) if held else f"{whose}: another policy owner puts it into force."
                buttons += (f"<p class='muted'>{said}"
                            + (" Or you alone, as the organization's owner, with a reason." if alone else "") + "</p>")
                if alone:
                    if plan["lines"]:
                        out.append(self._new_lines_html(look, plan["lines"]))
                    out.append(self._new_screens_html(me, plan["screens"]))
                    buttons += self._alone_form(
                        me, "/modules" if not installed else f"/modules/{e(mid)}/upgrade",
                        f'<input type="hidden" name="name" value="{e(mid)}">{seen}',
                        label=f"{what} alone, as the organization's owner").replace("<form ", '<form id="module-change" ' if plan["lines"] or plan["screens"] else "<form ", 1)
            out.append(f"<div class='filters'>{buttons}{drop}</div>")
        out.append("</div>")
        if noun == "connector":
            out.append(self._connector_found(mid) + self.connector_told(look) + self.connector_settings_html(me, mid, look))
        unheld = hub.module_roles_unheld(mid) if installed else hub.module_roles_unheld(mid, offered=[
            {"id": r["id"], "name": r.get("name")} for r in look.roles])
        if unheld:
            people = [m for m in hub.members("person") if m["status"] == "active" and m["id"] != me["id"]]
            if installed:
                rows_ = "".join(
                    f'<li><b>{e(r["name"])}</b>: no one holds it. <form method="post" action="/modules/{e(mid)}/give-role" '
                    f'class="inline"><input type="hidden" name="role" value="{e(r["id"])}">{self.person_picker("member", people, attrs=f' aria-label="Give {e(r["name"])} to"', blank=None)} '
                    f'<button class="secondary">Give the group</button>'
                    f'</form></li>' for r in unheld)
                out.append(f"<div class='section'><h2>Groups no one is in</h2><p class='muted'>The {noun}'s work is given to "
                           f"these groups. Giving one may wait for a second policy owner.</p><ul>{rows_}</ul></div>"
                           if people else "")
            elif noun != "connector":   # (a connector's are said above, with what it brings)
                out.append("<div class='section'><h2>Groups it brings</h2><p class='muted'>No one is in these yet: give them "
                           "from this page once it is installed.</p><ul>" + "".join(
                               f"<li>{e(r['name'])}</li>" for r in unheld) + "</ul></div>")
        if installed and not recorded:
            out.append(self._module_removal_html(me, mid))
        return Says(name, "".join(out), among)

    def _new_lines_html(self, look, suggested: dict) -> str:
        """Each new record type with the line suggested for it, to take, change or leave out: the fields belong to the form that puts the
        module in (``form="module-change"``), so one signature covers all of it."""
        hub = self.hub
        names = {"everyone": "Everyone", **{g["id"]: g["name"] for g in look.needs_groups}, **hub.group_names()}
        out = []
        for t, row in suggested.items():
            said = permission_lines.line_words(hub, row["lists"]) if any(row["lists"].values()) else "closed to everybody"
            for g in look.needs_groups:   # (not made yet: said by its name all the same)
                said = re.sub(rf"(?<![\w-]){re.escape(g['id'])}(?![\w-])", g["name"], said)
            acts = self._line_boxes("module-change", t, row["lists"], names)
            was = json.dumps(row["lists"], sort_keys=True)
            out.append(f'<li><b>{e(row["label"])}</b>: {e(said)}'
                       f'<input type="hidden" form="module-change" name="line.{e(t)}.was" value="{e(was)}">'
                       f'<details><summary>Change it</summary>{acts}</details>'
                       f'<label class="check"><input type="checkbox" form="module-change" name="line.{e(t)}.out" value="1"> Leave it out: '
                       f'nobody may open these until Standard gives them a line</label></li>')
        return ('<div class="new-lines"><h3>Who may do what with the new record types</h3><p class="muted">Each line goes into the '
                'permission specification Standard as it stands here, with the same signature.</p><ul class="plain">'
                + "".join(out) + "</ul></div>")

    def _new_screens_html(self, me: dict, coming: list[dict]) -> str:
        """The screens the module brings, and the other screen specifications they can be put into too, each ticked: fields of the
        form that puts the module in, as the lines are. Nothing where there is no other one to choose."""
        from .specification_screens import SLOTS
        hub = self.hub
        others = [ref for ref in screen_rows.offered(hub, me) if not self._record_closed(me, ref)] if coming else []
        if not others:
            return ""
        shown = "".join(f"<li>{e(r['label'])}: {e(SLOTS.get(r['action'], r['action']))}</li>" for r in coming)
        boxes = "".join(f'<label class="check"><input type="checkbox" form="module-change" name="screens_in" value="{e(ref)}" checked> '
                        f'{e(str((specifications.says(hub, ref) or {}).get("name") or ref))}</label>' for ref in others)
        return ('<div class="new-screens" style="margin-bottom:16px"><h3>Screens for the new record types</h3><p class="muted">They go '
                f'into the screen specification Standard.</p><ul>{shown}</ul><p class="muted">Put them into these too:</p>{boxes}</div>')

    @staticmethod
    def _line_boxes(form: str, t: str, lists: dict, names: dict) -> str:
        """A box for each group under each list of a line, as fields ``line.<t>.<list>`` of the form ``form``."""
        return "".join(
            f'<fieldset class="line-act"><legend>{e(act.capitalize())}</legend>' + "".join(
                f'<label class="check"><input type="checkbox" form="{form}" name="line.{e(t)}.{act}" value="{e(g)}"'
                f'{" checked" if g in (lists.get(act) or []) else ""}> {e(name)}</label>' for g, name in names.items()) + "</fieldset>"
            for act in permission_lines.SUGGESTED)

    @staticmethod
    def _lines_chosen(f: dict) -> dict:
        """What was chosen in :meth:`_new_lines_html`: the lines of the types that do not take what was suggested."""
        out = {}
        for key in f:
            if not (m := re.fullmatch(r"line\.([\w-]+)\.was", key)):
                continue
            t, was = m[1], json.loads(str(f[key]))
            got = {a: [] if f.get(f"line.{t}.out") else sorted(_many(f.get(f"line.{t}.{a}"))) for a in permission_lines.SUGGESTED}
            if got != {a: sorted(was.get(a) or []) for a in permission_lines.SUGGESTED}:
                out[t] = got
        return out

    def _module_other_html(self, mid: str) -> str:
        """Which version runs, and what became of the one that waits or came with Nova."""
        other = self.hub.module_other_version(mid)
        return f"<p class='module-other'>{e(other['words'][0].upper() + other['words'][1:])}.</p>" if other else ""

    def _module_package_html(self, package: dict) -> str:
        """Who signed the package that waits, who added it, and what tells its file from any other."""
        by = package["publisher"]
        rows = [("Signed by", f'{e(by["name"])} ({e(by["id"])}), with the key <code>{e(by["key"][:12])}</code>'),
                ("Added by", f'{self.who(package["by"])}, {self._at(package["at"])}'),
                *([("Built from commit", f'<code>{e(package["source"][:12])}</code>')] if package.get("source") else []),
                ("sha256 of the file", f'<code>{e(package["package"])}</code>')]
        return ('<table class="kv module-package" style="margin-bottom:16px">' + "".join(f'<tr><th scope="row">{k}</th><td>{v}</td></tr>' for k, v in rows)
                + "</table>")

    def _module_removal_html(self, me: dict, mid: str) -> str:
        """The part of an installed module's page that asks for its removal, or settles the ask."""
        hub, asked = self.hub, self.hub.module_removal_request(mid)
        noun = hub.part_kind(mid)
        again = "".join(f"<p>Once it is removed, {e(x)}.</p>" for x in agent_reads.removal_words(hub, mid))
        if asked:
            two, may = hub.second_person_asked({"rule": asked.get("rule")})
            barred = hub.ask_refusal(me, MODULES)
            refused = two and bool(hub.no_second_person(me["id"], asked["by"]))
            return (f'<div class="section"><h2>Removal is asked for</h2><p>{self.who(asked["by"])} asked to remove '
                    f'this {noun} ({e(asked.get("reason") or "no reason given")}). {e(schema.sentence(second(two)))} approves it.</p>{again}'
                    + (f'<p class="muted">{e(held)}</p>' if two and (held := hub.held_words(me["id"], asked["by"])) else "")
                    + ("" if refused or barred else f'<form method="post" action="/modules/{e(mid)}/approve-removal" class="inline">'
                       f'<button class="danger" data-confirm="Remove {e(mid)}? You sign it.">Approve removing it</button>'
                       f'</form> ')
                    + (self._alone_form(me, f"/modules/{e(mid)}/approve-removal")
                       if refused and may and not barred and hub.may_approve_alone(me, "you asked for it") else "")
                    + f'<form method="post" action="/modules/{e(mid)}/withdraw-removal" class="inline">'
                      f'<button class="secondary">Withdraw the ask</button></form></div>')
        if kept := hub.module_kept_by(mid):   # (it would be refused so)
            return f'<div class="section"><h2>Remove</h2><p class="muted">{e(schema.sentence(kept))}.</p></div>'
        named = next((m.organization.get("connectors") or [] for m in hub.pack.modules if m.id == mid), [])
        stays = "".join(f" The {e(c.organization.get('name', c.id))} connector stays installed."
                        for c in hub.pack.modules if c.id in named and c.kind == "connector")
        return (f'<div class="section"><h2>Remove</h2><p class="muted">Its workflows, views and types are '
                f'retired, and what it added to other definitions is taken out. Records stay, to read, with '
                f'their history and signatures, and cannot be changed. Access it gave is taken back; people keep their groups, and '
                f'have them again if it is installed again. {e(schema.sentence(second(hub.ask_rule(MODULES)[0])))} approves the removal.{stays}</p>{again}'
                f'<form method="post" action="/modules/{e(mid)}/remove" class="stack"><label>Why *<input name="reason" '
                f'required></label><button class="danger" data-confirm="Ask to remove {e(mid)}?">Ask to '
                f'remove the {noun}</button></form></div>')

    def post_module(self, req):
        f = self.form(req)
        name = f.get("name", "")
        self._change_installed(req, f, "install_module", name, self._alone_reason(req, f), str(f.get("digest", "")),
                               str(f.get("settings_digest", "")), self._lines_chosen(f),
                               _many(f.get("screens_in")), to=f"/modules/{name}" if self.hub.part_kind(name) == "connector" else "/modules")

    def post_upgrade_waiting(self, req):
        f = self.form(req)
        self._change_installed(req, f, "upgrade_all_that_waits", self._alone_reason(req, f), str(f.get("digest", "")),
                               str(f.get("settings_digest", "")))

    def _change_installed(self, req, f, change: str, *args, to: str = "/modules") -> None:
        """A change to what is installed (a method of the hub), asked for on a page. One that changes more records than are changed
        while people work is not made at once: the person is told so, and starts it with everyone locked out."""
        from .server import Rendered
        try:
            if f.get("lock_out"):
                self.hub.start_locked_out(change, req["me"], *args)
            else:
                getattr(self.hub, change)(req["me"], *args)
        except LockOutNeeded as exc:
            raise Rendered(409, self.page_lock_out(req, exc, f)) from None
        raise self._redirect(to)

    def page_lock_out(self, req, exc: LockOutNeeded, f) -> str:
        kept = "".join(f'<input type="hidden" name="{e(k)}" value="{e(str(v))}">' for k in f
                       if k in ("name", "digest", "settings_digest", "alone", "screens_in") or k.startswith("line.")
                       for v in (f[k] if isinstance(f[k], list) else [f[k]]) if v)
        return self.layout(req, "Lock everyone out while it runs?", (
            f'<div class="card" role="status"><p>This changes {e(exc.about)}, {exc.why}. Nothing is changed '
            f'yet.</p><p>While it runs nobody can use Nova, you included: pages, the API, MCP, agents and the clock wait, and a page left '
            f'open opens again by itself. It is made whole or not at all.</p>'
            f'<form method="post" action="{e(req["path"])}">{kept}<input type="hidden" name="lock_out" value="1">'
            + (self._sign_prompt(req["me"]) if f.get("alone") else "") +
            '<button class="primary">Lock everyone out and start</button> <a class="btn secondary" href="/modules">Not now</a></form></div>'),
            crumbs=[("/modules", "Modules")])

    def _upgrade_failed_html(self) -> str:
        """The last change made with everyone locked out, when it failed: whoever started it saw only that Nova was being upgraded."""
        said = self.hub.db.get_setting(self.hub.FAILED)
        return "" if not said else (
            f'<div class="flash error" role="alert"><p><b>It did not go through: {e(said["what"])}.</b> Everything is as it was before '
            f'{self.who(said["by"])} started it, {self._at(said["at"])}. {e(schema.sentence(said["error"]))}</p></div>')

    def _module_file_at_a_page(self, req, what: str) -> None:
        """A module's package is added and dropped by a person signed in at the page: never with a token, the owner's own too."""
        if not req.get("cookie_session"):
            self.hub.track.append(req["me"], "access.denied", req["path"], data={"relation": "policy_owner", "what": f"{what} a module"})
            raise Denied(f"a module's package is {what} from the page, by a person signed in, never with a token")

    def post_module_package(self, req):
        """A module file (``nova/module_package.py``) a policy owner adds: refused in words on the page it was sent from, else kept
        and shown, waiting, on the module's own page."""
        from .server import Rendered
        self._module_file_at_a_page(req, "added")
        sent: dict = {}
        try:
            sent = multipart(req)
            got = sent.get("file")
            if not isinstance(got, tuple) or not got[2]:
                raise Invalid(f"choose the {'connector' if sent.get('from') == 'connectors' else 'module'} file to add")
            added = self.hub.add_module_package(req["me"], got[2])
        except Invalid as exc:
            if sent.get("from") == "connectors" and self.hub.module_record_type(CONNECTOR_TYPE) is not None:
                raise Rendered(422, self.page_records({**req, "query": {}}, CONNECTOR_TYPE, refused=exc)) from None
            raise Rendered(422, self.page_modules(req, error=exc)) from None
        raise self._redirect(f"/modules/{added['module']}")

    def post_module_verb(self, req, mid, verb):
        if verb == "review-code":
            self.hub.approve_module_code(req["me"], mid, str(self.form(req).get("digest", "")))
            raise self._redirect(f"/modules/{mid}")   # who reviewed it reads there what is next: another installs it, or they alone
        if verb == "upgrade":
            f = self.form(req)
            self._change_installed(req, f, "upgrade_module", mid, self._alone_reason(req, f), str(f.get("digest", "")),
                                   str(f.get("settings_digest", "")), self._lines_chosen(f), _many(f.get("screens_in")))
        if verb == "drop":
            self._module_file_at_a_page(req, "dropped")
            among = self.installed_among(mid)[0]
            self.hub.drop_module_package(req["me"], mid)
            raise self._redirect(among)
        if verb == "settings":
            f = self.form(req)
            self.hub.set_connector_settings(req["me"], mid, {k: v for k, v in f.items() if isinstance(v, str)})
            raise self._redirect(f"/modules/{mid}")
        if verb == "approve-settings":
            f = self.form(req)
            self.hub.approve_connector_settings(req["me"], mid, self._alone_reason(req, f), str(f.get("settings_digest", "")))
            raise self._redirect(f"/modules/{mid}")
        if verb == "withdraw-settings":
            self.hub.withdraw_connector_settings(req["me"], mid)
            raise self._redirect(f"/modules/{mid}")
        if verb == "give-role":
            form, hub = self.form(req), self.hub
            who = hub.member(form.get("member", ""))
            hub.set_roles(req["me"], who["id"], [*who["roles"], form.get("role", "")])
            raise self._redirect(f"/modules/{mid}")
        if verb == "approve-removal":
            f = self.form(req)
            self._change_installed(req, f, "approve_module_removal", mid, self._alone_reason(req, f))
        if verb == "withdraw-removal":
            self.hub.withdraw_module_removal(req["me"], mid)
            raise self._redirect(f"/modules/{mid}")
        self.hub.uninstall_module(req["me"], mid, self.form(req).get("reason", ""))
        raise self._redirect(f"/modules/{mid}")
