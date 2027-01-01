"""A picture on its record's page (``nova/pictures.py``): the picture, its data as a table, and what draws it. Mixed into the site.

The three are on the page as it is sent, and ``PICTURE_JS`` shows one at a time. A drawing's code runs in the sealed frame
(``viewport.py``), started by that script alone: a page that another fetches a part of runs no script, so it has the table and never
starts a frame outside the page policy that keeps frames in (``viewport.around``).
"""
from __future__ import annotations

import html
import json
from decimal import Decimal

from .. import decimals, drawings, pictures, remarks, schema
from .. import views_query as vq
from ..data_request import EVERYWHERE, HERE, RECORD, Answer, Column
from ..hub import Denied, Invalid
from . import prefix as prefixmod
from . import viewport
from .charts import line_chart
from .drawing_pages import MODEL

e = html.escape
MAX_BARS = 60
STILL = "Its drawing does not run on this page."
MOST_PLACES = 200   # of one type, offered for a request to be about
UNSAID = "Some records may not be shown."
NOTHING = '<p class="muted">Nothing here that you may read.</p>'
PANES = (("picture", "Picture"), ("data", "Data"), ("code", "Code"))

# A mark is kept while the code draws. One still there when the page opens again means the browser gave up on the page while it drew (code
# that takes all its memory ends the page too): it is then drawn only when asked for.
PICTURE_JS = """document.addEventListener("DOMContentLoaded", () => document.querySelectorAll("[data-picture]").forEach((sec) => {
  const tabs = sec.querySelector(".pic-tabs"), panes = [...sec.querySelectorAll("[data-pane]")];
  const show = (name) => {
    panes.forEach((p) => { p.hidden = p.dataset.pane !== name; });
    tabs.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.value === name)));
  };
  tabs.addEventListener("click", (ev) => { if (ev.target.value) show(ev.target.value); });
  tabs.hidden = false;
  show(sec.dataset.show);
  const given = sec.querySelector("script[type='application/json']");
  if (!given) return;
  const box = sec.querySelector("[data-box]"), mark = "nova-drawing:" + sec.dataset.picture;
  const done = () => sessionStorage.removeItem(mark);
  const failed = (kind, line) => { done(); sec.dispatchEvent(new CustomEvent("nova-picture-error", { bubbles: true, detail: { kind, line } })); };
  const draw = () => {
    sessionStorage.setItem(mark, "1");
    NovaViewport.show(box, { ...JSON.parse(given.textContent), onReady: done, onError: failed,
      onOpen: (row) => { const a = sec.querySelector('[data-row="' + row + '"] a'); if (a) a.click(); } });
  };
  window.addEventListener("pagehide", done);
  if (!sessionStorage.getItem(mark)) { draw(); return; }
  const note = document.createElement("p"), button = document.createElement("button");
  note.textContent = "This picture did not finish the last time it was drawn here.";
  button.type = "button"; button.className = "secondary"; button.textContent = "Draw it";
  button.addEventListener("click", draw);
  box.replaceChildren(note, button);
}));"""


class PicturePages:
    # ------------------------------------------------------------------ a tab of its space, or of one that lists it
    def _picture_space(self, rt, rec: dict) -> str | None:
        """The space a picture is kept in; None for one kept elsewhere, and for a record that is no picture."""
        space = pictures.home(rt, rec) if rt is not None and rt.is_a(pictures.PICTURE) else None
        return space if space and space.partition("/")[0] in self.hub.space_types() else None

    def _picture_tab(self, me: dict, space: str, ref: str):
        """The tab of the space that is this picture alone."""
        return next((v for v in self.hub.views_of_space(me, space) if [w.get("picture") for w in v.widgets] == [ref]), None)

    def _tab_spaces(self, me: dict, rt, rec: dict) -> list[str]:
        """The spaces a picture may be a tab of, of those ``me`` may open: the one it is kept in, then each that lists it (#510), by title."""
        if rt is None or not rt.is_a(pictures.PICTURE) or self.hub.is_gone(rec, rt):
            return []
        own, listing = self._picture_space(rt, rec), self.hub.spaces_listing(me, f"{rt.id}/{rec['id']}")[0]
        return [*([own] if own else []), *(f"{x['space']['resourceType']}/{x['space']['id']}" for x in listing)]

    def _space_named(self, me: dict, space: str) -> str:
        return self.hub.short_title(self.hub.read_record(me, space))

    def tab_link(self, me: dict, rt, rec: dict) -> str:
        """In a picture's menu: each tab that shows it, and making it one more, for whoever may change the views of a space where it is none yet."""
        ref, own, links, more = f"{rt.id}/{rec['id']}", self._picture_space(rt, rec), "", False
        for space in self._tab_spaces(me, rt, rec):
            if (v := self._picture_tab(me, space, ref)) is not None:
                words = "Open its tab" if space == own else f"Open its tab in {self._space_named(me, space)}"
                links += f'<a href="{e(self.space_tab_href(space, v.id))}">{e(words)}</a>'
            else:
                more = more or not self.hub.view_change_refusal(me, space, "create")
        return links + (f'<a href="/records/{e(ref)}/tab" data-modal>Show as a tab…</a>' if more else "")

    def page_picture_tab(self, req, rtype, rid, *, sent: dict | None = None, error: Exception | None = None):
        """Making a picture a tab of its space, or of one that lists it: which, and what the tab is called. The name is the view's, which
        whoever may open the space reads."""
        me, ref, url, sent = req["me"], f"{rtype}/{rid}", f"/records/{e(rtype)}/{e(rid)}", sent or {}
        rec = self.hub.read_record(me, ref)
        spaces, title = self._spaces_to_show_in(me, ref, rec), self.hub.title(rec)
        err = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error else ""
        named = [(s, e(self._space_named(me, s))) for s in spaces]
        if len(named) == 1:
            which, where = f'<input type="hidden" name="space" value="{e(spaces[0])}">', f"It is a tab of {named[0][1]}, and changes when the picture does."
        else:   # nobody's choice is made for them
            options = "".join(f'<option value="{e(s)}"{" selected" if s == sent.get("space") else ""}>{name}</option>' for s, name in named)
            label = e(self.hub.record_type(spaces[0].partition("/")[0]).label)
            which, where = f'<label>{label} <select name="space" required><option value=""></option>{options}</select></label>', "The tab changes when the picture does."
        if spaces != [self._picture_space(self.hub.record_type(rtype), rec)]:
            where += " In a space that only lists the picture, it still draws from where it is kept."
        form = (f'<form method="post" action="{url}/tab" class="stack">{which}'
                f'<label>Name <input name="name" required maxlength="200" value="{e(str(sent.get("name", title)))}"></label>'
                f'<p class="muted">{where} Whoever may not open the picture has no tab, but '
                f'a search may still find this name.</p>'
                f'<div class="filters"><button class="primary">Show as a tab</button><a class="btn secondary" href="{url}" data-modal-close>Cancel</a></div></form>')
        return self.layout(req, "Show as a tab", f"<div data-modal-body>{err}{form}</div>", crumbs=[(url, title), (None, "Show as a tab")])

    def _spaces_to_show_in(self, me: dict, ref: str, rec: dict) -> list[str]:
        """The spaces a picture may be made a tab of, by ``me`` and now; where it is one already in each, on to its tab."""
        spaces = self._tab_spaces(me, self.hub.record_type(ref.partition("/")[0]), rec)
        if not spaces:
            raise Invalid("only a picture that a space holds or lists is a tab of one")
        tabs = {s: self._picture_tab(me, s, ref) for s in spaces}
        why = {s: self.hub.view_change_refusal(me, s, "create") for s, v in tabs.items() if v is None}
        if free := [s for s, no in why.items() if not no]:
            return free
        if there := next(((s, v) for s, v in tabs.items() if v is not None), None):
            raise self._redirect(self.space_tab_href(there[0], there[1].id))
        raise Denied(next(iter(why.values())))

    def post_picture_tab(self, req, rtype, rid):
        """A picture becomes a tab of a space: a view of the space that is this picture, and follows it."""
        from .server import Rendered
        me, hub, ref, f = req["me"], self.hub, f"{rtype}/{rid}", self.form(req)
        rec, sent = hub.read_record(me, ref), {k: str(f.get(k) or "").strip() for k in ("space", "name")}
        if (space := sent["space"]) in self._tab_spaces(me, hub.record_type(rtype), rec) and (v := self._picture_tab(me, space, ref)) is not None:
            raise self._redirect(self.space_tab_href(space, v.id))   # sent twice
        spaces = self._spaces_to_show_in(me, ref, rec)
        try:
            if space not in spaces:
                raise Invalid("Choose a space that holds or lists the picture, and whose views you may change.")
            if not sent["name"]:
                raise Invalid("Give the tab a name.")
            out = hub.save_view(me, remarks.dumps({"id": hub.free_view_id(sent["name"]), "title": sent["name"], "widget": [{"kind": "picture", "picture": ref}]}),
                                "A picture as a tab", space=space)
        except Invalid as exc:
            raise Rendered(422, self.page_picture_tab(req, rtype, rid, sent=sent, error=exc)) from None
        raise self._redirect(self.view_href(out["view_id"], out["ref"]))

    # ------------------------------------------------------------------ the picture
    def picture_html(self, me: dict, rt, rec: dict, ref: str, *, live: bool = True, code: drawings.Code | None = None) -> str:
        """The picture ``rec`` as ``me`` has it. ``live`` False: a page that starts no frame (one shown again after a refusal). ``code``: what
        draws it when neither is saved yet (``draw_pages.py``)."""
        got = pictures.look(self.hub, me, rt, rec, code)
        title = self.hub.title(rec)
        chart = chart_html(got.answers[0], got.chart, title) if got.chart and not got.why else ""
        runs = live and got.code is not None and not got.why
        drawn = '<div data-box><noscript><p class="muted">A drawing needs JavaScript.</p></noscript></div>' if runs else chart or (
            f'<p class="muted">{e(got.why or (STILL if got.code else "No chart or drawing is chosen for it: its data is under Data."))}</p>')
        said = [UNSAID]
        if got.code is not None and got.code.by_model:
            said.append("A model wrote the code that draws it.")
        ask = ""   # the way on, for the writer of code nobody approved: its approval is asked for on the drawing's page
        if got.code is not None and got.code.ref and not got.code.approved:
            said.append("This is your draft: others see only its data until a policy owner approves the code.")
            if self.hub.read_record(me, got.code.ref, raw=True).get("status") == drawings.DRAFT:
                ask = f' <a href="{e(self.record_href(got.code.ref))}">Send the code for review</a>'
            else:
                said.append("It is waiting for that.")
        why = f'<p class="muted">{e(got.why)}</p>' if got.why else ""
        data, nothing = self._picture_data(got.answers), not (runs or chart)
        told = bool(data) and any(a.problem for a in got.answers)   # the data says itself what is wrong with it
        panes = {"picture": drawn, "data": (why if nothing and not told else "") + data, "code": self._picture_code(me, rec, got)}
        given = ""
        if runs:
            given = json.dumps({"code": got.code.code, "library": viewport.library(got.code.code), "rows": got.rows(), "parts": got.parts(),
                                "title": title}, ensure_ascii=False).replace("<", "\\u003c")
            given = f'<script type="application/json">{given}</script>'
        buttons = "".join(f'<button type="button" value="{p}" aria-pressed="false">{words}</button>' for p, words in PANES)
        first = "data" if nothing and data else "picture"   # of a picture that is not drawn, what it would be drawn from, and why it is not
        return (f'<section class="picture" data-picture="{e(ref)}" data-show="{first}" aria-label="Picture">'
                f'<div class="dz-mode pic-tabs" role="group" aria-label="Show" hidden>{buttons}</div>'
                + "".join(f'<div data-pane="{p}">{panes[p]}</div>' for p, _ in PANES)
                + f'<p class="muted small">{e(" ".join(said))}{ask}</p>{given}</section>')

    def picture_tile(self, me: dict, w: dict, fallback: str, *, live: bool = True) -> str:
        """A picture as a widget of a view (``views.compute``): as it was at the widget's version, its data answered for ``me`` now."""
        ref = w["picture"]
        return (f'<div class="section"><h2><a href="{e(self.record_href(ref))}">{e(w["title"] or fallback)}</a></h2>'
                + self.picture_html(me, self.hub.record_type(ref.partition("/")[0]), w["rec"], ref, live=live) + "</div>")

    def picture_places(self, f: dict, rec: dict | None, me: dict) -> dict:
        """A picture's field ``data`` as its form asks for it: the place of a request offers here, everywhere, and the other records such a picture
        may be kept in that ``me`` may open, by key. Any other field as it is."""
        rt = self.hub.record_type((rec or {}).get("resourceType") or "")
        if rt is None or f["path"] != "data" or f.get("_preview") or not rt.is_a(pictures.PICTURE):
            return f
        offers = [(HERE, "All that is kept where the picture is"), (EVERYWHERE, "The whole organization")]
        for t in self.hub.concrete(rt.owner["target"]) if rt.owner else []:
            if self.hub.may_read(me, t):
                offers += [((r.get("meta") or {}).get("key") or f"{t}/{r['id']}", self.hub.title(r)) for r in self.hub.search_records(me, t, limit=MOST_PLACES)]
        return {**f, "columns": [{**c, "_offers": offers} if c["name"] == "place" else c for c in f["columns"]]}

    @staticmethod
    def picture_scripts(req: dict | None = None) -> str:
        """What a page with pictures on it ends with, once. ``req``: only where the page showed one."""
        if req is not None and not req.get("_pictured"):
            return ""
        return f'<script src="{viewport.SCRIPT_PATH}" defer></script><script>{PICTURE_JS}</script>'

    @staticmethod
    def pictured(req: dict, page: str):
        """The page, with the policy that keeps its frames in (``viewport.around``) where it showed a picture."""
        if not req.get("_pictured"):
            return page
        return viewport.around(page, prefixmod.taken(req["headers"]))

    def _picture_data(self, answers: list[Answer]) -> str:
        out, row = [], 0
        for a in answers:
            out.append(f"<h3>{e(a.request.name)}</h3>" if len(answers) > 1 else "")
            if a.problem:
                out.append(f'<p class="muted">{e(a.problem[0].upper() + a.problem[1:])}.</p>')
                continue
            out.append(answer_html(a, row, self.record_href))
            row += len(a.rows)
        return "".join(out)

    def _picture_code(self, me: dict, rec: dict, got) -> str:
        """What draws it: the code that runs for this reader and where it stands, or which of Nova's charts."""
        ref, code = schema.ref_of(rec.get("drawing")), got.code
        if code is not None and not code.ref:
            return f'<pre class="code" tabindex="0">{e(code.code)}</pre>'
        if not ref:
            return "<p>" + ("One of Nova's own charts draws it, so there is no code." if got.chart else "No chart or drawing is chosen for it.") + "</p>"
        if code is None:
            return f"<p>{e(drawings.why_not(self.hub, me, ref))}</p>" + (f"<p>{self.record_link(ref)}</p>" if self._seen(me, ref) else "")
        stands = "approved, in force" if code.approved else "your draft, not approved yet"
        return (f'<p>{self.record_link(ref)}, version {code.version}: {stands}.</p>{MODEL if code.by_model else ""}'
                f'<pre class="code" tabindex="0">{e(code.code)}</pre>')


# ------------------------------------------------------------------------------------------------ an answer as a table
def words_of(c: Column, v) -> str:
    """A value of an answer as a person reads it."""
    if v is None or v == []:
        return "—"
    if isinstance(v, list):
        return ", ".join(words_of(c, x) for x in v)
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if c.kind == "number":
        return decimals.words(v, c.unit) if isinstance(v, Decimal) else str(round(v, 2) if isinstance(v, float) else v)
    if c.kind == "date" and c.period:   # the period whose first day it is
        day = str(v)
        return vq.bucket_label({"month": day[:7], "year": day[:4], "quarter": f"{day[:4]}-Q{(int(day[5:7]) + 2) // 3}"}.get(c.period, day), c.period)
    return str(v)[:16].replace("T", " ") if c.kind == "time" else str(v)


def answer_html(a: Answer, first: int, href) -> str:
    """An answer's caps and rows. ``first``: the number of its first row among the picture's; ``href``: a record's address. A row of a
    record links to it from its name (its first column when it has none), which is also what the picture opens."""
    names = {i.name for i in a.request.columns if i.path.lower() == RECORD}
    named = next((c for c in a.columns if c.name in names), a.columns[0])
    num = lambda c: " class=num" if c.kind == "number" and not c.many else ""
    rows = []
    for n, (values, ref) in enumerate(zip(a.rows, a.refs), first):
        cells = ""
        for c in a.columns:
            words = e(words_of(c, values.get(c.name)))
            cells += f'<td{num(c)} data-label="{e(c.label)}">' + (f'<a href="{e(href(ref))}">{words}</a>' if ref and c is named else words) + "</td>"
        rows.append(f'<tr data-row="{n}">{cells}</tr>')
    heads = "".join(f'<th scope="col"{num(c)}>{e(c.label)}' + (f' <span class="unit">({e(c.unit)})</span>' if c.unit else "") + "</th>" for c in a.columns)
    notes = "".join(f'<p class="muted">{e(n)}</p>' for n in a.notes)
    return notes + (f'<div class="tablewrap pic-data" tabindex="0"><table class="rows"><thead><tr>{heads}</tr></thead>'
                    f'<tbody>{"".join(rows)}</tbody></table></div>' if rows else NOTHING)


# ------------------------------------------------------------------------------------------------ Nova's own charts
def chart_html(a: Answer, chart: str, title: str) -> str:
    """One of Nova's own charts of an answer it can be drawn from (``pictures.look``): its first number, by the rest."""
    grouped = {i.name for i in a.request.by}
    size = next(c for c in a.columns if c.kind == "number" and not c.many and c.name not in grouped)
    by = [c for c in a.columns if c.name in grouped or not grouped and c.kind != "number"]
    if not a.rows:
        return NOTHING
    return (_lines if chart == "lines" else _bars)(a, by, size, title)


def _bars(a: Answer, by: list[Column], size: Column, title: str) -> str:
    sizes = [abs(float(r[size.name] or 0)) for r in a.rows[:MAX_BARS]]
    top = max(sizes) or 1
    bars = "".join(
        f"<tr><th scope='row'>{e(', '.join(words_of(c, r[c.name]) for c in by) or size.label)}</th><td><div class='bar-row'><span class='bar-track'>"
        f"<span class='bar' style='width:{max(4, int(100 * n / top)) if n else 0}%'></span></span>"
        f"<span class='bar-n'>{e((words_of(size, r[size.name]) + ' ' + size.unit).strip())}</span></div></td></tr>" for r, n in zip(a.rows, sizes))
    more = f'<p class="muted">Only the first {MAX_BARS} of {len(a.rows):,} are drawn: all of them are under Data.</p>' if len(a.rows) > MAX_BARS else ""
    return f'<table class="chart" aria-label="{e(title)}"><tbody>{bars}</tbody></table>{more}'


def _lines(a: Answer, by: list[Column], size: Column, title: str) -> str:
    """A line for each value of what else the totals are by, along the first date (or the first of them, when none is one)."""
    along = next((c for c in by if c.kind in ("date", "time")), by[0])
    rest = [c for c in by if c is not along]
    steps = list(dict.fromkeys(r[along.name] for r in a.rows))   # in the order of the answer: a date's own
    held: dict[str, dict] = {}
    for r in a.rows:
        held.setdefault(", ".join(words_of(c, r[c.name]) for c in rest) or size.label, {})[r[along.name]] = r[size.name]
    if along is not by[0] and along.kind in ("date", "time"):   # within each of the first's values: put in order here
        steps.sort(key=lambda v: (v is None, v or ""))
    return line_chart({"x": [words_of(along, s) for s in steps], "unit": size.unit, "measure": size.label, "series": [
        {"name": name, "values": [at.get(s) for s in steps], "texts": [words_of(size, at.get(s)) for s in steps]} for name, at in held.items()]}, title)
