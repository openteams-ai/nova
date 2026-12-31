"""A page a module brings of its own (``PAGES`` in its pack.py, ``nova/pack.py`` ``_pages``), at ``/pages/<module>/<name>``.

The core draws it and knows nothing of what it is about. The module's ``show(hub, member, query)`` says what is on the
page, as plain words in a small shape that is escaped here; its ``act(hub, member, verb, fields)`` does what a button or
a form asks and returns the words to say it was done (or raises ``Invalid`` with what is wrong, which is shown with what
was typed kept). Who may open it is the module's own ``exists`` (the organization has the page at all: if not, 404) and
``may`` (the person may use it: if not, refused in words); both are asked of every call, so a page the organization does not
have is never drawn, and one a person may not use is not offered to them.

What ``show`` returns::

    {"intro": text, "lines": [text], "forms": [form],
     "sections": [{"title", "lines": [text], "forms": [form],
                   "rows": [{"text", "ref", "tags": [{"text", "tone"}], "detail", "lines": [text], "forms": [form]}]}]}

    form = {"label", "verb", "hidden": {name: value}, "submit", "tone": "primary" | "danger" | None, "open": bool,
            "help": text, "fields": [{"name", "label", "kind": "text" | "select" | "textarea" | "check", "value",
            "options": [[value, label]], "suggest": [value], "help", "required"}]}

A form with no field is a button. One with fields opens from its label, or is drawn open when ``open`` is true. Every
change is a POST that carries the verb; nothing a GET does changes anything."""

from __future__ import annotations

import html
import threading
import time

from ..hub import Denied, HubError, Invalid, NotFound

e = html.escape

SAID_FOR = 120  # seconds a message waits for the page that shows it
_said_lock = threading.Lock()



class ModulePages:
    def pack_page_routes(self, R) -> None:
        R("GET", r"/pages/(?P<mod>[a-z0-9-]+)/(?P<name>[a-z0-9-]+)", self.page_pack_page)
        R("POST", r"/pages/(?P<mod>[a-z0-9-]+)/(?P<name>[a-z0-9-]+)", self.post_pack_page)

    # ------------------------------------------------------------------------------------------ what was just done
    def say_next(self, me, where: str, what) -> None:
        """Keep ``what`` for ``me`` to see once on their next load of ``where``, after a change redirects them there.
        It is kept here, never put in the address, so a link someone else makes cannot put words on the page as Nova's."""
        now = time.monotonic()
        with _said_lock:
            kept = self.__dict__.setdefault("_said", {})
            for k in [k for k, (_, at) in kept.items() if now - at > SAID_FOR]:
                kept.pop(k, None)
            kept[(me["id"], where)] = (what, now)

    def said_now(self, me, where: str):
        """What was kept for ``me`` on ``where``, once (None when nothing is, or it has waited too long)."""
        with _said_lock:
            got = self.__dict__.setdefault("_said", {}).pop((me["id"], where), None)
        return got[0] if got and time.monotonic() - got[1] <= SAID_FOR else None

    # ------------------------------------------------------------------------------------------ who may
    def pack_page(self, mod: str, name: str):
        """(id, spec) of the page the organization has, or NotFound (a page it does not have is not told apart from one that
        was never written)."""
        pid = f"{mod}.{name}"
        spec = (getattr(self.hub.pack, "pages", None) or {}).get(pid)
        try:
            there = bool(spec and spec["exists"](self.hub))
        except Exception:  # noqa: BLE001 - a module's check that fails is a page that is not there
            there = False
        if not there:
            raise NotFound("there is no such page")
        return pid, spec

    def pack_page_refused(self, me, spec) -> str | None:
        """The words that refuse ``me`` the page, or None when they may use it."""
        try:
            if spec["may"](self.hub, me):
                return None
        except Exception:  # noqa: BLE001
            pass
        return f"{me['name']} may not use this page"

    def pack_page_links(self, me, *, list_of: str | None = None, page: str | None = None) -> list[dict]:
        """The links to module pages a person may use: those that sit on the list page of ``list_of``, or the one
        ``page`` names (``"<module>.<name>"``), each ``{"href", "text"}``. A page that is not there, or is not for them,
        is not in it."""
        out = []
        for pid, spec in sorted((getattr(self.hub.pack, "pages", None) or {}).items()):
            if not ((list_of and spec.get("list_of") and self.hub.record_type(list_of)
                     and self.hub.record_type(list_of).is_a(spec["list_of"])) or (page and pid == page)):
                continue
            try:
                if spec["exists"](self.hub) and spec["may"](self.hub, me):
                    mod, name = pid.split(".", 1)
                    out.append({"href": spec.get("moved") or f"/pages/{mod}/{name}", "text": spec["title"]})
            except Exception:  # noqa: BLE001
                continue
        return out

    # ------------------------------------------------------------------------------------------ the page
    def page_pack_page(self, req, mod, name, *, error=None, kept=None, said=None):
        pid, spec = self.pack_page(mod, name)
        if spec.get("moved"):   # (what is there says who may see it)
            from .server import Redirect
            raise Redirect(spec["moved"])
        me = req["me"]
        why = self.pack_page_refused(me, spec)
        if why:
            raise Denied(why)
        shown = spec["show"](self.hub, me, req["query"])
        if not isinstance(shown, dict):
            raise NotFound("there is no such page")
        url = f"/pages/{mod}/{name}"
        out = []
        said = said if said is not None else "" if req.get("bare") else str(self.said_now(me, pid) or "")[:300]   # (said once, to the browser)
        if said:
            out.append(f'<div class="flash success" role="status"><p>{e(str(said))}</p></div>')
        if error:
            out.append('<div class="flash error" role="alert"><p>That did not go through:</p><ul>'
                       + "".join(f"<li>{e(str(p))}</li>" for p in error) + "</ul></div>")
        if shown.get("intro"):
            out.append(f'<div class="flash info mp-intro" role="note"><p>{e(str(shown["intro"]))}</p></div>')
        out += [f'<p class="muted">{e(str(t))}</p>' for t in shown.get("lines") or [] if t]
        out += [self._mp_form(f, url, kept) for f in shown.get("forms") or []]
        for sec in shown.get("sections") or []:
            if isinstance(sec, dict):
                out.append(self._mp_section(sec, url, kept))
        return self.layout(req, spec["title"], "".join(out), crumbs=[(None, spec["title"])])

    def _mp_section(self, sec: dict, url: str, kept) -> str:
        parts = ['<section class="mp-section">' + (f'<h2>{e(str(sec["title"]))}</h2>' if sec.get("title") else "")]
        parts += [f'<p class="muted">{e(str(t))}</p>' for t in sec.get("lines") or [] if t]
        parts += [self._mp_form(f, url, kept) for f in sec.get("forms") or []]
        rows = []
        for r in sec.get("rows") or []:
            if not isinstance(r, dict):
                continue
            text = e(str(r.get("text") or ""))
            if r.get("ref") and "/" in str(r["ref"]):
                text = f'<a href="{e(self.record_href(str(r["ref"])))}">{text}</a>'
            detail = f'<br><span class="muted small">{e(str(r["detail"]))}</span>' if r.get("detail") else ""
            lines = "".join(f'<br><span class="small">{e(str(t))}</span>' for t in r.get("lines") or [] if t)
            acts = "".join(self._mp_form(f, url, kept) for f in r.get("forms") or [])
            rows.append(f'<li><b>{text}</b> {self._tags(r.get("tags"))}{detail}{lines}'
                        + (f'<div class="mp-acts">{acts}</div>' if acts else "") + "</li>")
        if rows:
            parts.append(f'<ul class="mp-rows">{"".join(rows)}</ul>')
        return "".join(parts) + "</section>"

    def _mp_form(self, f: dict, url: str, kept) -> str:
        if not isinstance(f, dict):
            return ""
        kept = kept if isinstance(kept, dict) and kept.get("verb") == f.get("verb") and all(
            str(kept.get(k)) == str(v) for k, v in (f.get("hidden") or {}).items()) else {}
        hidden = f'<input type="hidden" name="verb" value="{e(str(f.get("verb") or ""))}">' + "".join(
            f'<input type="hidden" name="{e(str(k))}" value="{e(str(v))}">' for k, v in (f.get("hidden") or {}).items())
        tone = {"primary": "primary", "danger": "danger-subtle"}.get(str(f.get("tone") or ""), "secondary")
        label = str(f.get("label") or "")
        if not f.get("fields"):
            return (f'<form method="post" action="{e(url)}" class="inline">{hidden}'
                    f'<button class="btn {tone}">{e(label)}</button></form>')
        body = "".join(self._mp_field(x, kept) for x in f["fields"] if isinstance(x, dict))
        if f.get("help"):
            body = f'<p class="muted small">{e(str(f["help"]))}</p>' + body
        form = (f'<form method="post" action="{e(url)}" class="stack">{hidden}{body}'
                f'<button class="btn {tone if tone != "secondary" else "primary"}">{e(str(f.get("submit") or label))}</button></form>')
        if f.get("open"):
            return f'<div class="mp-open"><h3>{e(label)}</h3>{form}</div>'
        return f'<details class="menu-pop"><summary class="btn {tone}">{e(label)}</summary>{form}</details>'

    @staticmethod
    def _mp_field(x: dict, kept: dict) -> str:
        name = str(x.get("name") or "")
        value = kept.get(name, x.get("value", ""))
        req = " required" if x.get("required") else ""
        label = e(str(x.get("label") or name))
        help_ = f'<small class="help">{e(str(x["help"]))}</small>' if x.get("help") else ""
        kind = x.get("kind") or "text"
        if kind == "select":
            opts = "".join(f'<option value="{e(str(v))}"{" selected" if str(v) == str(value) else ""}>{e(str(w))}</option>'
                           for v, w in x.get("options") or [])
            control = f'<select name="{e(name)}"{req}>{opts}</select>'
        elif kind == "textarea":
            control = f'<textarea name="{e(name)}" rows="6"{req}>{e(str(value or ""))}</textarea>'
        elif kind == "check":
            on = " checked" if value not in (None, "", False, "0") else ""
            return (f'<div class="field"><label class="radio"><input type="checkbox" name="{e(name)}" value="1"{on}> '
                    f'{label}</label>{help_}</div>')
        else:
            sug = x.get("suggest") or []
            lst = f' list="mp-{e(name)}"' if sug else ""
            control = (f'<input name="{e(name)}" value="{e(str(value or ""))}"{lst}{req}>'
                       + (f'<datalist id="mp-{e(name)}">' + "".join(f'<option value="{e(str(v))}">' for v in sug)
                          + "</datalist>" if sug else ""))
        return f'<div class="field"><label>{label}{control}</label>{help_}</div>'

    def post_pack_page(self, req, mod, name):
        pid, spec = self.pack_page(mod, name)
        if spec.get("moved"):   # (what is there says who may see it)
            from .server import Redirect
            raise Redirect(spec["moved"])
        me = req["me"]
        why = self.pack_page_refused(me, spec)
        if why:
            raise Denied(why)
        f = self.form(req)
        one = {k: (v[0] if isinstance(v, list) else v) for k, v in f.items()}
        verb = str(one.pop("verb", ""))
        try:
            said = spec["act"](self.hub, me, verb, one)
        except Invalid as exc:
            from .server import Rendered
            kept = {**one, "verb": verb}
            raise Rendered(422, self.page_pack_page({**req, "query": {}}, mod, name, error=exc.problems or [str(exc)],
                                                 kept=kept)) from None
        except HubError:
            raise
        from .server import Redirect
        self.say_next(me, pid, str(said or "Done."))
        raise Redirect(f"/pages/{mod}/{name}")
