"""Drafts on the pages (``nova/definition_drafts.py``): the same for every kind of definition they are kept of. An editor opens the
draft its reader is writing, keeps it, and sends it when the change is proposed; the definition's own page shows each draft, with what
this reader may do with it; and the list of a kind's definitions says which are being written. ``Says`` is what every such page is made of."""

from __future__ import annotations

import difflib
from html import escape as e
from typing import NamedTuple

from .. import remarks, schema, text_files
from ..catalog import DEFINITIONS
from ..definition_drafts import DRAFTED


def _own(kind: str, source: str) -> str:
    """What the organization wrote of a definition's text: without what modules added to one of the kinds they add to."""
    return schema.own_text(source) if kind in DEFINITIONS else source


def as_written(kind: str, *sources: str) -> list[str]:
    """Definitions' texts as people read and write them, all in one form so they can be compared: a skill's as Markdown
    (``nova/text_files.py``), unless one of them says what that cannot, and every other kind's as it is kept."""
    if kind != "skill":
        return list(sources)
    try:
        texts = [text_files.write(remarks.raw(s)) if s.strip() else "" for s in sources]
    except remarks.TextError:
        return list(sources)
    return list(sources) if None in texts else texts


class Says(NamedTuple):
    """What a definition says, for its page: under which title, among which list (address, name), and what may be done with it."""
    title: str
    body: str
    among: tuple[str, str]
    actions: str = ""
    scripts: tuple = ()


class DraftPages:
    """Mixed into the web App."""

    def _page_of(self, kind: str, did: str) -> str:
        """The address of a definition's page."""
        return f"/define/{self.hub.PAGES[kind][0]}/{did}" if kind in self.hub.PAGES else f"/{kind}s/{did}"

    # ------------------------------------------------------------------------------------------ in an editor
    def _own_draft(self, me: dict, kind: str, source: str) -> dict | None:
        """The draft this member is writing of the definition a text is about."""
        try:
            did = remarks.raw(_own(kind, source)).get("id")
        except (remarks.TextError, AttributeError):
            return None
        return next(iter(self.hub.drafts(kind, did, me["id"])), None) if isinstance(did, str) else None

    def _begun(self, req, kind: str, did: str | None) -> int | None:
        """The version of somebody else's draft that what is written here carries on: chosen on the definition's page (``?draft=``), or the
        only text there is; then sent along by the editor's form. None for whoever has a draft of their own: the editor opens that one."""
        if req["method"] == "POST":
            said = self.form(req).get("begun_from") or ""
            said = str(said[0] if isinstance(said, list) else said)
            return int(said) if said.isdecimal() else None
        rows = self.hub.drafts(kind, did) if did else []
        if not rows or any(v["author"] == req["me"]["id"] for v in rows):
            return None
        if asked := next((v["version"] for v in rows if str(v["version"]) == req["query"].get("draft", "")), None):
            return asked
        table, col = self.hub.KINDS[kind]
        return None if self.hub.db[table].exists({col: did, "status": {"$ne": "draft"}}) else rows[0]["version"]

    def _draft_opened(self, req, kind: str, did: str | None) -> tuple[str | None, str, int | None]:
        """The text an editor opens with, its note and its version: the reader's own draft, else the one they begin from; none, and it
        opens with what is in force."""
        rows = self.hub.drafts(kind, did) if did else []
        mine = next((v for v in rows if v["author"] == req["me"]["id"]), None)
        if mine:
            return _own(kind, mine["source"]), mine["note"], mine["version"]
        begun = self._begun(req, kind, did) if rows else None
        return next(((_own(kind, v["source"]), "", begun) for v in rows if v["version"] == begun), (None, "", None))

    @staticmethod
    def _begun_field(begun: int | None, form: str = "") -> str:
        """What a form that carries on somebody else's draft says with the text: which one it is. ``form``: the id of the form, where the
        field stands outside it."""
        of = f' form="{form}"' if form else ""
        return f'<input type="hidden" name="begun_from" value="{begun}"{of}>' if begun else ""

    def _draft_said(self, me: dict, kind: str, did: str | None, begun: int | None = None) -> str:
        """In the editor, for whoever is writing a draft of the definition: that this is it, and what came into force since. For whoever
        begins one from somebody else's (``begun``): whose."""
        row = next(iter(self.hub.drafts(kind, did, me["id"])), None) if did else None
        if row is None:
            theirs = self.hub.db[self.hub.KINDS[kind][0]].get(f"{did}@{begun}") if did and begun else None
            return (f'<p class="muted">You begin from version {begun}, which {self.who(theirs["author"])} wrote. What you keep or propose is yours, and '
                    f'neither of you is the second person who approves it.</p>') if theirs else ""
        newer = self.hub.draft_behind(kind, row)
        said = (f'<div class="section-msg warning" role="note"><p><strong>Version {newer} came into force since you last kept this draft.</strong> '
                f'<a href="{e(self._page_of(kind, did))}">See what is in force now</a> and put here what you need of it: approving your draft would undo the rest. '
                f'Keep it again, and it can be sent.</p></div>') if newer else ""
        return f'<p class="muted">This is your draft, version {row["version"]}, kept {self._at(row["kept_at"])}. Nobody has been asked to approve it.</p>{said}'

    def _kept_or_proposed(self, me: dict, kind: str, source: str, note: str, begun: int | None, keep: bool,
                          said: dict | None = None) -> dict:
        """What the buttons of an editor come to: the text kept as this member's draft, or proposed, and then as the draft they were
        writing, when there is one, or as one begun from somebody else's: that has to be known when it is approved. ``said``: what the form
        said of who may do what with a new type, ``{"lines": …}``."""
        hub, draft = self.hub, self._own_draft(me, kind, source)
        if not keep and not draft and not begun:
            alone = {"workflow": hub.propose_workflow, "block": hub.propose_block, "action": hub.propose_action}
            return alone[kind](me, source, note) if kind in alone else hub.propose(kind, me, source, note, **(said or {}))
        with hub.db:
            out = hub.keep_draft(me, kind, source, note, version=draft and draft["version"], begun_from=begun)
            if said:
                hub.set_type_lines(me, out["type_id"], out["version"], said["lines"])
            return out if keep else hub.send_draft(me, kind, out[f"{kind}_id"], out["version"], note)

    @staticmethod
    def _keep_button(kind: str) -> str:
        """Beside the button that proposes what an editor holds, where drafts are kept of the kind."""
        return '<button class="secondary" name="keep" value="1" formnovalidate>Keep as a draft</button>' if kind in DRAFTED else ""

    # ------------------------------------------------------------------------------------------ on the definition's page and the list
    def _draft_card(self, me: dict, kind: str, v: dict, versions: list[dict]) -> str:
        """A draft on its definition's page: whose it is, what it changes in the text, and what this reader may do with it."""
        hub, did, own = self.hub, v[self.hub.KINDS[kind][1]], v["author"] == me["id"]
        active = next((x for x in versions if x["status"] == "active"), None)
        was, now = as_written(kind, _own(kind, active["source"]) if active else "", _own(kind, v["source"]))
        diff = "\n".join(difflib.unified_diff(was.splitlines(), now.splitlines(), "in force", f"v{v['version']}", lineterm=""))
        page = e(self._page_of(kind, did))
        at = f"{page}/{v['version']}"
        newer = hub.draft_behind(kind, v)
        said = (f'<p class="muted stale">Version {newer} came into force since it was last kept: whoever writes it looks at that one, and keeps '
                f'the draft again, before it is sent.</p>') if newer else ""
        send = (f'<form method="post" action="{at}/send" class="inline"><label>What changes, and why <input name="note" value="{e(v["note"])}" required></label> '
                f'<button>Send for review</button></form>') if own and not newer else ""
        writes = any(x["status"] == "draft" and x["author"] == me["id"] for x in versions)
        edit = (f'<a class="btn secondary" href="{page}/edit">Carry on writing</a>' if own else "" if writes else
                f'<a class="btn secondary" href="{page}/edit?draft={v["version"]}">Begin your own from it</a>')
        drop = (f'<form method="post" action="{at}/drop" class="inline"><button class="secondary">Drop it</button></form>'
                if own or (me["kind"] == "person" and hub.is_policy_owner(me)) else "")
        return (f'<div class="card draft"><p><b>Draft: v{v["version"]}</b></p><p>{self.who(v["author"])} is writing it, and last kept it '
                f'{self._at(v["kept_at"])}. Nobody has been asked to approve it, and nothing runs by it.</p>{said}'
                f'<details><summary>Changes to the text</summary><pre class="diff">{self._diff(diff)}</pre></details>'
                f'<div class="filters">{send}{edit}{drop}</div></div>')

    def _drafts_list(self, me: dict, kind: str) -> str:
        """On the page of the definitions of a kind: those somebody is still writing. The reader's own come first."""
        rows = sorted(self.hub.drafts(kind), key=lambda v: v["author"] != me["id"])
        lines = "".join(f'<li><a href="{e(self._page_of(kind, did := v[self.hub.KINDS[kind][1]]))}#v{v["version"]}">{e(self.hub._definition_name(kind, did, v["source"]))}</a>: '
                        f'{"yours" if v["author"] == me["id"] else self.who(v["author"])}, kept {self._at(v["kept_at"])}</li>' for v in rows)
        return f'<div class="section" id="drafts"><h2>Drafts</h2><p class="muted">Still being written: nobody has been asked to approve them.</p><ul>{lines}</ul></div>' if rows else ""
