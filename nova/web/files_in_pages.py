"""**Bring in files** (``/define/files``, #770): a person who has their definitions as files chooses them all at once, reads what each is and
what is wrong with it, and proposes them as one. This reads the files as text (nothing of them is run) and draws the page; what is asked of
each and what is proposed is ``nova/files_in.py``, by the doors of each kind's own page. The chosen files go along in the page from one step
to the next: nothing is stored before Propose. Mixed into the site."""
from __future__ import annotations

import html
import pathlib
import re

from .. import actions as actionsmod
from .. import files_in, remarks, schema, screen_widgets, specification_set, specifications
from ..hub import Denied, Invalid, NotFound
from ..workflows import DefinitionError
from . import from_file
from .action_pages import read_files
from .records_pages import multipart

e = html.escape
PAGE = "/define/files"
ID = re.compile(r"[\w.-]+|new:[\w-]+")
FIRST = ("type", files_in.FIELDS, "settings")   # what the first of two rounds is made of
SPEC_ACT = "I have read the specifications, and I sign them"
KINDS = {"type": "Record type", "fields": "Fields added to a record type", "screen": "Screen", "settings": "Settings page", "skill": "Skill",
         "action": "Action", "workflow": "Workflow"}
# what is made on its own page and never from here, each as (what it is called, its page)
PERMISSION = ("a permission specification", f"/records/{specifications.PERMISSIONS}")
AGENT = ("an agent", "/team/new?kind=agent")
GROUP = ("a group", "/settings/groups/new")
PERSON = ("a person or a service", "/team")
VIEW = ("a view", "/define/views/new")
GATE = ("a gate", "/define/gates/new")
BLOCK = ("a block", "/blocks/new")


def _clean(name: str) -> str:
    """A file's name as it is shown and carried: no folders, no odd characters."""
    return re.sub(r"[^\w. ()-]", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip()[:120] or "file"


def _read(name: str, text: str):
    """``(kind, id, where)`` of one file's text: ``where`` names the page it is made on, for a kind that never comes in here.
    Invalid where it is no definition."""
    stem = pathlib.PurePath(name).stem
    if name.lower().endswith(".md"):
        if from_file.kind_of(text) != "skill":
            raise Invalid(f"{name} is not a skill: a skill's file begins with its keys, between two lines of ---")
        doc = remarks.raw(text)
        return "skill", str(doc.get("id") or ""), None
    try:
        doc = remarks.loads(text)
    except remarks.TextError as exc:
        raise Invalid(f"{name} is {exc}") from None
    if not isinstance(doc, dict):
        raise Invalid(f"{name} is not a definition: it is not a JSON object")
    has, did = set(doc), str(doc.get("id") or "")
    if name in ("module.json", "pack.json", "connector.json"):
        return None, did, ("a module, an organization's overlay or a connector", "/records/ModuleRecord")
    if "lines" in has:
        return None, did, PERMISSION
    if "sponsor" in has or {"model", "skills"} <= has:
        return None, did, AGENT
    if doc.get("kind") in ("person", "service") or "roles" in has and "name" in has:
        return None, did, PERSON
    if "members" in has and "name" in has:
        return None, did, GROUP
    names = {specifications.NAMES[k] for k in specification_set.ORDER[1:]}
    if not has & {"title", "label", "message", "plural", "instructions"} and has & {"name", "workflows", "screens", "panel", "offers", "types",
                                                                                   specifications.NAMES[specifications.PERMISSIONS], *names}:
        # a specification, which says a name and no title; a change of one may leave even the name out
        kind = (specifications.SPACE if has & {specifications.NAMES[specifications.PERMISSIONS], *names} else
                specifications.WORKFLOWS if has & {"workflows", "moves"} else specifications.SCREENS if has & {"screens", "panel"} else
                specifications.RECORDS if has & {"offers", "types"} else None)
        if kind:
            return kind, did or f"new:{stem}", None
    kind = from_file.kind_of(text)
    if kind is None and "field" in has and has <= {"id", "field", "remark"}:
        return files_in.FIELDS, did or stem, None
    if kind == "view":
        return None, did, VIEW
    if kind == "gate":
        return None, did, GATE
    if "runtime" in has:
        return None, did, BLOCK
    if kind is None:
        raise Invalid(f"Nova does not know what {name} is. The values of settings, people, groups, spaces and keys are made on their own pages")
    return kind, did, None


def items_of(files: list[tuple[str, str]], bad: list[tuple[str, str]]) -> list[files_in.Item]:
    """The definitions in ``files`` (``(name, text)``), an action's two files as one. ``bad``: those that could not be read, with why."""
    out = []
    for name, why in bad:
        item = files_in.Item([name])
        item.refuse(why)
        out.append(item)
    code = {n[:-3]: (n, t) for n, t in files if n.lower().endswith(".py")}
    for name, text in files:
        if name.lower().endswith(".py"):
            continue
        item = files_in.Item([name])
        out.append(item)
        try:
            stem = pathlib.PurePath(name).stem
            if stem in code and from_file.kind_of(text) in (None, "action"):   # a .json with its code beside it is an action's
                item.kind, item.did, where = "action", "", None
            else:
                item.kind, item.did, where = _read(name, text)
            if where:
                item.state, item.href, item.said = files_in.ELSEWHERE, where[1], [where[0]]
                continue
            item.source = text
            if item.kind == "action":
                pair = code.pop(stem, None)
                given = [(name, "application/json", text.encode())] + ([(pair[0], "text/x-python", pair[1].encode())] if pair else [])
                item.files += [pair[0]] if pair else []
                doc = read_files(given)
                item.did, item.source = str(doc.get("id") or ""), remarks.dumps(doc)
            if not ID.fullmatch(item.did) or (item.did.startswith("new:") and not files_in.is_spec(item.kind)):
                raise Invalid(f"{name} says no id: a definition has an id of letters, digits and dashes")
        except (Invalid, DefinitionError, remarks.TextError) as exc:
            item.refuse(*(getattr(exc, "problems", None) or [str(exc)]))
    for name, _ in code.values():
        item = files_in.Item([name])
        item.refuse(f"{name} is code with no definition: choose the action's .json with it")
        out.append(item)
    return out


def _title(item: files_in.Item) -> str:
    try:
        doc = remarks.meaning(item.source)
    except (remarks.TextError, ValueError, AttributeError):
        return item.did
    return str(doc.get("label") or doc.get("title") or doc.get("name") or item.did) if isinstance(doc, dict) else item.did


class FilesInPages:
    def files_in_routes(self, R) -> None:
        R("GET", PAGE, self.page_files_in)
        R("POST", PAGE, self.post_files_in)

    def page_files_in(self, req, *, files=(), bad=(), items=(), note="", problems=(), done=""):
        me = req["me"]
        if me["kind"] != "person":
            raise Denied("definitions are brought in by a person")
        err = ('<div class="flash error" role="alert"><p>Nothing was proposed.</p><ul>'
               + "".join(f"<li>{e(schema.sentence(p))}</li>" for p in self.told(problems)) + "</ul></div>") if problems else ""
        choose = ('<input type="file" name="file" multiple accept=".json,.md,.py,application/json,text/markdown,text/x-python" '
                  'onchange="this.form.submit()" style="width:0;height:0;opacity:0;position:absolute">')
        held = "".join(f'<input type="hidden" name="name" value="{e(n)}"><input type="hidden" name="text" value="{e(t)}">' for n, t in files)
        held += "".join(f'<input type="hidden" name="badname" value="{e(n)}"><input type="hidden" name="badwhy" value="{e(w)}">' for n, w in bad)
        table = self._files_table(me, items) if items else ""
        acts = ('<noscript><button class="secondary" name="op" value="check">Read them in</button></noscript>' if not items else
                f'<label>What changes and why<input name="note" value="{e(note)}"></label>'
                f'<div class="actions"><button class="primary" name="op" value="propose">Propose all</button>'
                f'<button class="secondary" name="op" value="check">Check again</button></div>')
        body = (f'<p class="muted">For definitions you have written already: record types, fields added to one, actions (the .json and '
                f'the .py), skills, workflows, screens, settings pages, and record, screen, workflow and space specifications. Who may do '
                f'what, people, groups, agents, spaces, views and the values of settings are made on their own pages.</p>'
                f'<p class="muted">{self.then_approved(me)} One approval puts all of them in force, or none.</p>{done}{err}'
                f'<form method="post" action="{PAGE}" enctype="multipart/form-data" class="card from-file">{held}'
                f'<p><label class="btn secondary" style="cursor:pointer">{"Add more files" if items else "Choose files"}{choose}</label></p>'
                f'{table}{acts}</form>')
        return self.layout(req, "Bring in files", body, crumbs=[("/records", "Records"), (None, "Bring in files")])

    def _files_table(self, me: dict, items) -> str:
        rows, count = "", {}
        for item in items:
            state = item.state
            count[state] = count.get(state, 0) + 1
            kind = (specifications.KINDS[item.kind].label if files_in.is_spec(item.kind) else KINDS.get(item.kind, ""))
            what = f"{e(kind)}<br><b>{e(_title(item))}</b>" if item.source else ""
            rows += (f'<tr data-state="{e(state)}"><td><input type="checkbox" name="out" value="{e(item.files[0])}" '
                     f'aria-label="Leave out {e(item.files[0])}"></td><td>{"<br>".join(map(e, item.files))}</td><td>{what}</td>'
                     f'<td>{self._file_said(me, item)}</td></tr>')
        words = [(files_in.READY, "ready"), (files_in.ALONE, "on its own"), (files_in.WAITS, "waiting"), (files_in.REFUSED, "refused"), (files_in.SAME, "unchanged"),
                 (files_in.ELSEWHERE, "made elsewhere")]
        summed = ", ".join(f"{count[s]} {w}" for s, w in words if count.get(s))
        must = ('<p class="flash warning" role="status">Tick what is refused to take it out, or choose it again once it is put right. '
                'Nothing is proposed while one is refused.</p>') if count.get(files_in.REFUSED) else ""
        if count.get(files_in.REFUSED) and any(i.kind == "type" and i.state == files_in.READY and i.version is None for i in items):
            must += ('<div class="flash warning two-rounds" role="status"><p><b>This set brings new record types.</b> Nobody may work with '
                     'their records until the permission specification says who, and that is written on its own page. What needs it '
                     'cannot come in with them, so the set comes in two rounds:</p><ol><li>The record types, their fields and the settings '
                     'pages: propose them and have them approved.</li><li>Say in the permission specification who works with them, then '
                     'choose all the files again. What is in force by then is left out.</li></ol><p><button class="secondary" name="op" '
                     'value="first">Keep only the first round</button></p></div>')
        return (f'<p class="files-count">{e(summed)}</p>{must}<div class="tablewrap"><table class="list files-in"><thead><tr>'
                f'<th scope="col">Leave out</th><th scope="col">File</th><th scope="col">What it is</th><th scope="col">What Nova says</th>'
                f'</tr></thead><tbody>{rows}</tbody></table></div>')

    def _file_said(self, me: dict, item) -> str:
        said = "".join(f"<li>{e(schema.sentence(p))}</li>" for p in self.told(item.said))
        if item.state == files_in.REFUSED:
            return f'<span class="loz bad">refused</span><ul class="ed-problems">{said}</ul>'
        if item.state == files_in.WAITS:
            return f'<span class="loz">waits</span><ul>{said}</ul>'
        if item.state == files_in.ELSEWHERE:
            what = item.said[0] if item.said else "a workflow of Setup"
            return f'<a href="{e(item.href)}">Make this on its own page</a>: it is {e(what)}. It is not brought in.'
        if item.state == files_in.SAME:
            return "Nothing to change: it says what is in force. Left out."
        changes = ""
        if item.version is not None:
            href = (self.record_href(f"{item.kind}/{item.did}") if files_in.is_spec(item.kind) else
                    self._page_of("type" if item.kind == files_in.FIELDS else item.kind, item.did))
            changes = f'<a href="{e(href)}">A new version</a> of what is there: it changes it.'
        if item.state == files_in.ALONE:
            return f"Waits on its own: records follow it, so its approval asks what becomes of them. {changes}"
        return f'<span class="loz done">ready</span> {changes or "New."}'

    # ------------------------------------------------------------------------------------------ the two steps
    def _files_sent(self, req) -> tuple[dict, list, list, list[str]]:
        """The form, the files it carries with those just chosen, those that could not be read, and what was wrong with the upload."""
        form = multipart(req)
        many = lambda k: v if isinstance(v := form.get(k, []), list) else [v]   # noqa: E731
        out = set(map(str, many("out")))
        files = [(str(n), str(t).replace("\r\n", "\n")) for n, t in zip(many("name"), many("text"))]
        bad = [(str(n), str(w)) for n, w in zip(many("badname"), many("badwhy"))]
        if out:   # an action's two go together
            stems = {pathlib.PurePath(n).stem for n in out if n.lower().endswith(".json")}
            files = [(n, t) for n, t in files if n not in out and not (n.lower().endswith(".py") and pathlib.PurePath(n).stem in stems)]
            bad = [(n, w) for n, w in bad if n not in out]
        problems = []
        chosen = [f for f in many("file") if isinstance(f, tuple) and f[0]]
        size = sum(len(t.encode("utf-8", "replace")) for _, t in files) + sum(len(f[2]) for f in chosen)
        if size > files_in.MAX_TOTAL or len(chosen) + len(files) > 2 * files_in.MOST:
            problems.append(f"that is too much at once: at most {files_in.MOST} definitions and {files_in.MAX_TOTAL // (1024 * 1024)} MB. "
                            f"None of the files just chosen was added")
            chosen = []
        for f in chosen:
            name = _clean(f[0])
            try:
                end = name.rpartition(".")[2].lower()
                if end not in ("json", "md", "py"):
                    raise Invalid(f"{name} is not a definition: choose the files themselves, each a .json, a .md or a .py")
                text = from_file.text_of(name, f[2], *((actionsmod.MAX_CODE, "the code") if end == "py" else ()))
            except Invalid as exc:
                bad.append((name, str(exc)))
                continue
            taken = dict(files)
            if taken.get(name) == text:
                continue
            stem, n = pathlib.PurePath(name).stem, 2
            while name in taken:   # two folders may each have a file of one name: both are kept
                name, n = f"{stem} ({n}).{end}", n + 1
            files.append((name, text))
        return form, files, bad, problems

    def _asked_at_its_page(self, req, item) -> None:
        """What a kind's own page asks before it reads the text, asked here of the same functions."""
        me, hub = req["me"], self.hub
        try:
            if item.kind == "workflow" and hub.versions(item.did) and item.did not in self._open_workflows(me):
                raise Invalid(f"the id {item.did} is taken, choose another id")
            if item.kind == "action":
                record = str(remarks.raw(item.source).get("record") or "")
                if hub.record_type(record) is not None:
                    self._type_for(me, record)
            if item.kind == "screen":
                screen_widgets.kept(hub, me, item.did, item.source)
        except (Invalid, Denied, NotFound) as exc:
            item.refuse(*(getattr(exc, "problems", None) or [str(exc)]))

    def post_files_in(self, req):
        me, hub = req["me"], self.hub
        if me["kind"] != "person":
            raise Denied("definitions are brought in by a person")
        form, files, bad, problems = self._files_sent(req)
        note = str(form.get("note") or "")
        items = items_of(files, bad)
        if form.get("op") == "first":   # asked for by the person: the rest are taken out of the page, and chosen again later
            names = {n for i in items if i.kind in FIRST for n in i.files}
            files, bad = [(n, t) for n, t in files if n in names], []
            items = items_of(files, bad)
        for item in items:
            if not item.state:
                self._asked_at_its_page(req, item)
        try:
            if str(form.get("op") or "") == "propose" and not problems:
                if refused := [i for i in items if i.state == files_in.REFUSED]:
                    files_in.look(hub, me, items)
                    raise Invalid("", [f"{i.files[0]} is refused: take it out first" for i in refused])
                out = files_in.propose(hub, me, items, note)
                return self._files_proposed(req, out, items)
            files_in.look(hub, me, items)
        except (Invalid, Denied) as exc:
            problems += getattr(exc, "problems", None) or [str(exc)]
            if not any(i.state for i in items):   # too many to look at
                items = []
        return self.page_files_in(req, files=files, bad=bad, items=items, note=note, problems=problems)

    def _files_proposed(self, req, out: dict, items):
        """To the page of the change, or, where something did not go with it, what became of each."""
        aside = [i for i in items if i.state in (files_in.ALONE, files_in.WAITS, files_in.ELSEWHERE)]
        if out["together"] and not aside:
            raise self._redirect(f"/define/together/{out['together']}")
        me = req["me"]
        rows = f'<li><a href="/define/together/{e(out["together"])}">The change that is approved as one</a></li>' if out["together"] else ""
        rows += "".join(f'<li><a href="/workflows/{e(did)}">{e(did)}</a> waits on its own.</li>' for did in out["alone"])
        rows += "".join(f"<li>{e(i.files[0])}: {self._file_said(me, i)}</li>" for i in aside if i.state != files_in.ALONE)
        return self.page_files_in(req, done=f'<div class="card" role="status"><h2>Proposed</h2><ul>{rows}</ul></div>')

    # ------------------------------------------------------------------------------------------ on the page of the change
    def brought_specifications(self, me: dict, tid: str) -> tuple[str, str, bool]:
        """The specifications that wait with a change, for its page: ``(what they say, what its approval's form sends and asks of the
        signer, whether this reader may not read them all)``; all empty where it brought none."""
        hub = self.hub
        refs = files_in.waiting(hub, tid)
        if not refs:
            return "", "", False
        shut = any(self._record_closed(me, r) for r in refs)
        rows, hidden = "", ""
        for ref in refs:
            kind, _, rid = ref.partition("/")
            if self._record_closed(me, ref):
                rows += "<li>A specification you may not open.</li>"
                continue
            rec = hub.records.read(kind, rid)
            if specifications.says(hub, ref) is not None:   # a change of one in force: what its own page says it does
                seen, shut_too = self.spaces_told(me, specifications.spaces_using(hub, ref))
                words = (f"<h4>Spaces it changes</h4><p>{e(specifications.reach_in_words(hub, ref, len(seen), shut_too))}</p>"
                         f"{self.spaces_coming(me, ref, rec)}<h4>What it does</h4>{self.changes_said(me, hub.record_type(kind), ref, rec)}")
            elif kind == specifications.SPACE:
                named = specification_set.named(hub, ref)
                words = self._set_names(me, named) + self._set_who(me, named) + self._set_flows(me, named)
            else:
                words = f"<p>{e('. '.join(specifications.in_words(hub, kind, rec)))}</p>"
            about = f'<p>{e(str(rec.get("about")))}</p>' if rec.get("about") else ""
            rows += (f'<li data-part="{e(ref)}"><h3>{e(specifications.KINDS[kind].label)}: {self.record_link(ref)}</h3>{about}{words}</li>')
            hidden += f'<input type="hidden" name="spec:{e(ref)}" value="{e(hub._record_digest(rec))}">'
        signs = (f'<p class="sign">Approving is also your electronic signature on {"the specification" if len(refs) == 1 else f"each of the {len(refs)} specifications"}: '
                 f'<b>“{e(specifications.APPROVED)}”</b>.</p><label class="check"><input type="checkbox" name="_sign_ok" value="1" required> '
                 f'{SPEC_ACT}</label>{self._sign_prompt(me)}')
        said = f'<section class="section" id="specifications"><h2>Specifications</h2><ul class="plain">{rows}</ul></section>'
        return said, hidden + signs, shut

    def specifications_together(self, me: dict, tid: str) -> str:
        """The page of a change that is specifications only: what they say and the one decision."""
        hub, got = self.hub, files_in.kept(self.hub, tid)
        said, more, shut = self.brought_specifications(me, tid)
        if not said:   # decided
            links = "".join(f"<li>{self.record_link(ref)}</li>" for ref in got["specs"])
            return f'<div class="card" role="status"><p>Nothing of this change waits any more.</p><ul>{links}</ul></div>'
        at, out = f"/define/together/{e(tid)}", ""
        why = hub.approval_refusal(me, {"author": got["by"]})
        if shut:
            out = '<p class="muted">You may not approve this: part of it is a specification you may not open.</p>'
        elif me["kind"] != "person" or not hub.is_policy_owner(me):
            out = f'<p class="muted">It waits for {e(hub.policy_owners_words())} who did not propose it.</p>'
        elif not why:
            out = f'<form method="post" action="{at}/approve" class="inline">{more}<button class="primary">Approve and sign</button></form>'
        elif hub.may_approve_alone(me, why):
            out = self._alone_form(me, f"{at}/approve", more)
        else:
            out = f'<p class="muted">You may not approve this: {e(why)}.</p>'
        out += (f'<form method="post" action="{at}/withdraw" class="inline"><label>Why <input name="reason"></label> '
                f'<button class="secondary">{"Withdraw" if got["by"] == me["id"] else "Decline"}</button></form>')
        return (f'<p>Proposed by {self.who(got["by"])}. One approval puts all of it in force, or none of it.</p>{said}'
                f'<section class="card" id="decide"><h2>The decision</h2><div class="filters">{out}</div></section>')

    def specs_signed(self, req, tid: str, f: dict) -> dict[str, str]:
        """``{ref: digest}`` as the approver read them, once they are signed for as one signature is."""
        if not files_in.waiting(self.hub, tid):
            return {}
        if not f.get("_sign_ok"):
            raise Invalid("tick that you have read the specifications and sign them")
        self._confirm_signer(req, f)
        return {k[len("spec:"):]: str(v) for k, v in f.items() if k.startswith("spec:")}
