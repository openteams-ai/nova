"""Asking for a picture in words (``nova/drawing_agent.py``): the page of the prompt box, at the record the picture is for, or at a picture to
change it. Mixed into the site.

One page, whatever stands: what was asked last and the picture that came of it, drawn for whoever asked, nobody else and not saved; the box
to change it in words; and Save. While the agent works the page asks now and then whether it is done, and opens again when it is. Code that
fails in the frame is sent back once, by itself, with the kind of error and its line.
"""
from __future__ import annotations

import html

from .. import drawing_agent, pictures, schema
from ..hub import Denied, Invalid
from . import prefix as prefixmod
from . import viewport
from .picker import Choice, option

e = html.escape
SEES = ("{name} is given your words and the names of the types and fields you may read. It is never given a record. Nothing is kept until you save it.")

WAIT_JS = """document.addEventListener("DOMContentLoaded", () => {
  const box = document.querySelector("[data-asked]");
  const look = async () => {
    try {
      const res = await fetch(box.dataset.asked, { credentials: "same-origin" });
      if (res.ok && !(await res.json()).waits) { location.reload(); return; }
    } catch (e) { /* asked again */ }
    setTimeout(look, 1500);
  };
  if (box) look();
});"""

FAILED_JS = """document.addEventListener("nova-picture-error", (ev) => {
  const form = document.getElementById("draw-failed");
  if (!form) return;
  form.elements.kind.value = ev.detail.kind;
  form.elements.line.value = ev.detail.line || "";
  form.submit();
});"""


class DrawPages:
    def draw_link(self, me: dict, rt, rec: dict) -> str:
        """The way to the box, in the menu of a record that may hold a picture of theirs, and of a picture they may change; and to the form of a
        new one, for whoever sets it up by hand."""
        may, ref = drawing_agent.kinds(self.hub, me, rec), f"{rt.id}/{rec['id']}"
        if not may or rt.is_a(pictures.PICTURE):
            return f'<a href="/records/{e(ref)}/draw">Change it in words…</a>' if may else ""
        kinds = [self.hub.record_type(t) for t in may]
        return f'<a href="/records/{e(ref)}/draw">Draw a picture…</a>' + "".join(
            f'<a href="/records/{e(k.id)}/new?{e(k.owner["field"])}={e(ref)}" data-modal>New {e(self._lower(k.label))}…</a>' for k in kinds)

    def page_draw(self, req, rtype, rid, *, kept: dict | None = None, error: Exception | None = None):
        me, hub, kept = req["me"], self.hub, kept or {}
        ref = f"{rtype}/{rid}"
        rec = hub.read_record(me, ref)
        rt = hub.record_type(rtype)
        may = drawing_agent.kinds(hub, me, rec)
        if not may:
            raise Denied(f"{me['name']} may not keep a picture here")
        agent = drawing_agent.agent_for(hub)
        run_id = kept.get("after") or str(req["query"].get("asked") or "")
        run = drawing_agent.asked(hub, me, ref, run_id) if run_id else None
        ask = run["ctx"]["picture"] if run else {}
        waits, changes = bool(run) and drawing_agent.waits(hub, run), rt.is_a(pictures.PICTURE)
        out, scripts, live = [], "", False
        if error is not None:
            out.append(f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>')
        if ask.get("words"):
            out.append(f'<p class="asked-for"><span class="muted">You asked:</span> {e(ask["words"][-1])}</p>')
        if waits:
            stuck = hub.worker_status(ask["agent"])["why"]
            out.append(f'<p role="status" data-asked="/api/pictures/{e(run["id"])}?at={e(ref)}">{e(self.member_name(ask["agent"]))} is '
                       f'{"putting the code right" if ask.get("failed") else "drawing it"}…</p>'
                       + (f'<p class="muted">{e(stuck)}</p>' if stuck else "") + f'<noscript><p><a href="{e(self._draw_href(ref, run))}">Look again</a></p></noscript>')
            scripts = f"<script>{WAIT_JS}</script>"
        elif run and not ask.get("answer"):
            out.append(f'<p>{e(self.member_name(ask["agent"]))} could not draw it.' + (f' It says: “{e(ask["why"])}”' if ask.get("why") else "") + "</p>")
        elif run:
            shown, more, live = self._drawn(me, run, may, ref, error is None)
            out.append(shown)
            scripts = more
        if agent is None:
            words = schema.sentence(drawing_agent.NOBODY)
            out.append(f'<p>{e(words)}' + (' <a href="/team">Team</a>' if hub.is_policy_owner(me) else "") + "</p>")
        elif not waits:
            answered = ask.get("answer")
            if run and not answered and not kept:   # what was asked is there to be put another way
                kept = {"words": ask["words"][-1]}
            out.append(self._box(run if answered or ask.get("before") else None, agent, kept, changes))
        title = "Change it in words" if changes else "Draw a picture"
        page = self.layout(req, title, "".join(out) + scripts, crumbs=[*self.location_crumbs(me, rt, ref), (self.record_href(ref), hub.short_title(rec)), (None, title)])
        return viewport.around(page, prefixmod.taken(req["headers"])) if live else page

    def _draw_href(self, ref: str, run: dict | str) -> str:
        return f"/records/{ref}/draw?asked={run if isinstance(run, str) else run['id']}"

    def _box(self, run: dict | None, agent: dict, kept: dict, changes: bool) -> str:
        what = "What should be different?" if run or changes else "What do you want to see?"
        after = f'<input type="hidden" name="after" value="{e(run["id"])}">' if run else ""
        return (f'<form method="post" class="card stack">{after}<label>{what}<textarea name="words" rows="3" required maxlength="{drawing_agent.MOST_WORDS}">'
                f'{e(str(kept.get("words") or ""))}</textarea></label>'
                f'<p class="muted small">{e(SEES.format(name=agent["name"]))}</p>'
                f'<div class="filters"><button class="{"secondary" if run else "primary"}" name="do" value="ask">{"Draw it again" if run else "Draw it"}</button></div></form>')

    def _drawn(self, me: dict, run: dict, may: list[str], ref: str, live: bool) -> tuple[str, str, bool]:
        """The picture that came back, as it would be saved, and the form that saves it; the scripts it needs; and whether code runs in it."""
        hub, ask = self.hub, run["ctx"]["picture"]
        rec, code = drawing_agent.picture(hub, me, run, may[0])
        shown = self.picture_html(me, hub.record_type(may[0]), rec, f"asked/{run['id']}", live=live, code=code)
        runs = live and "data-box" in shown
        again = "" if code is None or ask.get("failed") else (
            f'<form method="post" id="draw-failed" hidden><input type="hidden" name="after" value="{e(run["id"])}"><input type="hidden" name="do" '
            'value="failed"><input type="hidden" name="kind"><input type="hidden" name="line"></form>')
        changes = ref.partition("/")[0] == may[0]
        which = f'<input type="hidden" name="kind" value="{e(may[0])}">' if len(may) == 1 else (
            '<label>Keep it as<select name="kind">' + "".join(option(Choice(t, hub.record_type(t).label, origin=hub.origin("type", t))) for t in may) + "</select></label>")
        save = (f'<form method="post" class="stack"><input type="hidden" name="after" value="{e(run["id"])}">{which}'
                f'<label>Title <input name="title" value="{e(rec["title"])}" required maxlength="200"></label>'
                f'<div class="filters"><button class="primary" name="do" value="save">{"Save the change" if changes else "Save"}</button></div></form>')
        if code is not None:
            save += '<p class="muted small">Others see only its data until a policy owner approves the code.</p>'
        if drawing_agent.unchanged(ask["answer"], ask.get("before")):
            shown = '<p>Only its title is different.</p>' + shown
        return shown + again + save, self.picture_scripts() + (f"<script>{FAILED_JS}</script>" if again else ""), runs

    def post_draw(self, req, rtype, rid):
        from .server import Rendered
        me, hub, ref = req["me"], self.hub, f"{rtype}/{rid}"
        f = {k: (v[0] if isinstance(v, list) else v) for k, v in self.form(req).items()}
        after = f.get("after") or None
        try:
            if f.get("do") == "save":
                run = drawing_agent.asked(hub, me, ref, after or "")
                kind = str(f.get("kind") or "")
                if kind not in drawing_agent.kinds(hub, me, hub.read_record(me, ref)):
                    raise Invalid("say what to keep it as")
                to = self.record_href(drawing_agent.save(hub, me, run, kind, str(f.get("title") or "")))
            elif f.get("do") == "failed":
                line = str(f.get("line") or "")
                failed = {"kind": f.get("kind") if f.get("kind") in viewport.KINDS else "Error", "line": int(line) if line.isdecimal() and len(line) < 7 else None}
                to = self._draw_href(ref, drawing_agent.ask(hub, me, ref, after=after, failed=failed))
            else:
                to = self._draw_href(ref, drawing_agent.ask(hub, me, ref, str(f.get("words") or ""), after=after))
        except (Denied, Invalid) as exc:
            page = self.page_draw({**req, "query": {}}, rtype, rid, kept=f, error=exc)
            raise Rendered(403 if isinstance(exc, Denied) else 422, page) from None
        raise self._redirect(to)

    def api_picture_asked(self, req, run):
        """Whether the agent has not answered yet, for the page that waits for it."""
        got = drawing_agent.asked(self.hub, req["me"], str(req["query"].get("at") or ""), run)
        return {"waits": drawing_agent.waits(self.hub, got)}

    def api_item_drawn(self, req, iid):
        """An agent's answer to a picture asked for in words (``drawing_agent.take``)."""
        return drawing_agent.take(self.hub, req["me"], iid, self.body_json(req))
