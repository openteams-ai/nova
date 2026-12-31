"""A change to a definition that somebody is still writing (issue #623, phase 5): a draft.

A definition runs by its version in force. A change to it was a proposal from its first word: whoever wrote it sent it to the policy
owners at once. A draft is a version nobody has been asked about yet. It is kept (``keep_draft``) and changed in place for as long as its
author likes, also while it has mistakes; sent (``send_draft``), it is checked as any proposal is and waits for a second policy owner
under the same version number; or it is dropped. It never runs: nothing reads a version that isn't in force, but to show it.

A draft may lie for weeks while others change the definition. It remembers the version that was in force when its author last kept it
(``begun_on``), and isn't sent once another one is: approving it would quietly undo what was approved since. Its author opens it, sees
what is in force now, and keeps it again.

Each draft is one person's (or agent's): somebody else begins one of their own from it. That one says which it was begun from (``based_on``), as
a proposal built on another does, so whoever wrote either text is no second person for it (``Hub.approval_refusal``).
"""

from __future__ import annotations

from . import actions, agent_writes, blocks, gates, remarks, schema, settings_forms
from .catalog import DEFINITIONS
from .db import utcnow
from .definition_records import type_of
from .store import DESC
from .workflows import ID, DefinitionError, no_comments

DRAFTED = ("workflow", "type", "screen", "skill", "gate", "block", "action", "setup", "settings")   # the kinds drafts are kept of
IDS = {"type": schema.TYPE_ID, "screen": schema.SCREEN_ID, "action": actions.ID, "settings": settings_forms.ID}   # what an id looks like, where it isn't a workflow's


class DefinitionDraftsMixin:
    def drafts(self, kind: str, did: str | None = None, author: str | None = None) -> list[dict]:
        """The drafts of a kind that are being written, the last one kept first: of one definition, by one member, or all."""
        if kind not in DRAFTED:
            return []
        table, col = self.KINDS[kind]
        return self.db[table].find({"status": "draft", **({col: did} if did else {}), **({"author": author} if author else {})},
                                   sort=[("kept_at", DESC), ("version", DESC)])

    def _draft_row(self, actor: dict, kind: str, did: str, version: int) -> dict:
        """A draft its author changes or sends."""
        from .hub import Denied, Invalid
        row = self.db[self.KINDS[kind][0]].get(f"{did}@{version}")
        if row is None or row["status"] != "draft":
            raise Invalid(f"version {version} of the {self._called_kind(kind)} {did} is no draft any more")
        if row["author"] != actor["id"]:
            raise Denied("a draft is changed and sent by who began it: begin one of your own from it")
        return row

    def _kept_by_nova(self, kind: str, did: str) -> bool:
        """Whether Nova keeps the id for a definition of its own: nobody writes one of these."""
        return bool(self._own_id_problems(did) if kind == "workflow" else did in gates.stock() if kind == "gate" else
                    did in map(type_of, self._kinds_kept()) if kind == "type" else False)

    @staticmethod
    def _called_kind(kind: str) -> str:
        return DEFINITIONS[kind][2] if kind in DEFINITIONS else kind

    def draft_behind(self, kind: str, row: dict) -> int | None:
        """The version that came into force since the draft was last kept, when there is one."""
        now = self._active_row(kind, row[self.KINDS[kind][1]])
        return now["version"] if now and now["version"] != row.get("begun_on") else None

    def keep_draft(self, actor: dict, kind: str, source: str, note: str = "", version: int | None = None,
                   begun_from: int | None = None) -> dict:
        """Keep a text that somebody is still writing: a new draft, or (``version``) the next text of their own one. It has to read as a
        definition with an id, and nothing more: what else is wrong with it is said where it is written, and stops it being sent.
        ``begun_from``: somebody else's draft whose text a new one carries on. Returns its id and version (another one than was given, when
        a version came into force in between: it is numbered after that one)."""
        from .hub import Denied, Invalid
        if kind not in DRAFTED:
            raise Invalid(f"no drafts are kept of {schema.a_an(self._called_kind(kind))}: propose the change")
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        try:
            no_comments(source)
            did = remarks.raw(schema.own_text(source) if kind in DEFINITIONS else source).get("id")
        except (remarks.TextError, DefinitionError, AttributeError) as exc:
            raise Invalid("a draft is kept once its text reads as a definition", list(getattr(exc, "problems", [str(exc)]))) from None
        if not isinstance(did, str) or not IDS.get(kind, ID).fullmatch(did) or did.lower() == "new" or self._kept_by_nova(kind, did):
            raise Invalid("a draft is kept once it has an id", [f"id: give the {self._called_kind(kind)} an id of its own, of "
                                                                f"{'' if kind == 'type' else 'lower-case '}letters, digits and dashes"])
        self._check_writer(kind, actor, did, source)
        table, col = self.KINDS[kind]
        with self.db:
            row = self._draft_row(actor, kind, did, version) if version is not None else None
            if row is None and (why := self.begin_refusal(actor, kind, did)):
                raise Denied(why)
            if row is None and (mine := self.drafts(kind, did, actor["id"])):
                raise Invalid(f"you have a draft of it already, version {mine[0]['version']}: carry that one on")
            carries = row.get("based_on") if row else begun_from
            if begun_from not in (None, carries):
                raise Invalid("a draft carries on the text of one other: drop yours first, then begin from that one")
            if row is None and carries is not None and self.db[table].get(f"{did}@{carries}") is None:
                raise Invalid(f"the {self._called_kind(kind)} {did} has no version {carries} to begin from")
            force, now = self._active_row(kind, did), utcnow()
            says = {"source": self._written(source), "note": note[:500], "kept_at": now, "begun_on": force["version"] if force else None}
            if row is not None and not (force and force["version"] > version):
                if not self.db[table].update({"_id": row["_id"], "status": "draft"}, {"$set": says}):
                    raise Invalid(f"version {version} of the {self._called_kind(kind)} {did} is no draft any more")
                return {f"{kind}_id": did, "version": version}
            if row is not None:   # numbered before what is in force now: it goes on after it
                self.db[table].update({"_id": row["_id"], "status": "draft"}, {"$set": {"status": "withdrawn"}})
            n = (self.db[table].max("version", {col: did}) or 0) + 1
            self.db[table].insert({"_id": f"{did}@{n}", col: did, "version": n, "status": "draft", "author": actor["id"], "created_at": now,
                                   "approved_by": None, "approved_at": None, "module": "",
                                   **({"based_on": carries} if carries is not None else {}),
                                   **({"lines": row["lines"]} if row and row.get("lines") is not None else {}), **says})
            self.track.append(actor, f"{kind}.drafted", f"{kind}:{did}", data={"version": n, **({"was": version} if row else {})})
        return {f"{kind}_id": did, "version": n}

    def send_draft(self, actor: dict, kind: str, did: str, version: int, note: str = "") -> dict:
        """Ask for the approval of a draft: it is checked as a proposal is, and waits for a second policy owner from now on."""
        from .hub import Denied, Invalid
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        with self.db:
            row = self._draft_row(actor, kind, did, version)
            self._check_writer(kind, actor, did, row["source"])
            if newer := self.draft_behind(kind, row):
                raise Invalid(f"version {newer} came into force since you last kept this draft: open it, see what changed, and keep it again")
            source = self.with_module_additions(kind, row["source"]) if kind in DEFINITIONS else row["source"]
            d = self._draft_checked(kind, actor, source)
            note = (note or row["note"])[:500]
            self._setup_sends(actor, kind, did, note, begun=True)
            lines = row.get("lines") if kind == "type" else None
            if lines is not None:
                self.check_type_lines(did, source, lines)
            if not self.db[self.KINDS[kind][0]].update(
                    {"_id": row["_id"], "status": "draft", "source": row["source"]},
                    {"$set": {"status": "proposed", "source": self._written(source), "note": note, "created_at": utcnow(), "drafted_at": row["created_at"],
                              **({"rules": self.rules_by_state()} if self._by_setup_flow(kind) else {})}}):
                raise Invalid("it was changed a moment ago: look at it again, then send it")
            unread = agent_writes.told(self, d) if kind == "workflow" else []   # told to those who approve it
            seq = self.track.append(actor, f"{kind}.proposed", f"{kind}:{did}",
                                    data={"version": version, "note": note, **({"unread": unread} if unread else {}),
                                          **({"lines": lines} if lines is not None else {})})
            self._tell_of_proposal(kind, actor, did, version, note, seq, row["source"])
        return {f"{kind}_id": did, "version": version}

    def _draft_checked(self, kind: str, actor: dict, source: str):
        """The definition read, once it passes every check one that is proposed at once passes (``propose_workflow``, ``propose`` and the others)."""
        from .hub import Invalid
        said = f"the {self._called_kind(kind)} has problems"
        try:
            if kind == "action":
                return self.check_action(source)
            d = self.check_workflow(source, member=actor) if kind == "workflow" else self.check_definition(kind, source)
        except Invalid:
            raise
        except DefinitionError as exc:
            raise Invalid(said, exc.problems) from None
        except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:   # a shape the parser missed
            raise Invalid(said, [f"it is not shaped as expected ({type(exc).__name__}: {exc})"]) from None
        if kind == "block" and (wrong := blocks.types(d).said):
            raise Invalid(said, wrong)
        if kind == "type":
            self._not_renamed_away([d.id])
        return d

    def drop_draft(self, actor: dict, kind: str, did: str, version: int) -> None:
        """Stop writing it. Its author does, or a policy owner, for one that somebody left behind."""
        from .hub import Denied, Invalid
        table, _ = self.KINDS[kind]
        with self.db:
            row = self.db[table].get(f"{did}@{version}")
            if row is None or row["status"] != "draft":
                raise Invalid(f"version {version} of the {self._called_kind(kind)} {did} is no draft any more")
            if row["author"] != actor["id"] and not (actor.get("kind") == "person" and self.is_policy_owner(actor)):
                raise Denied("a draft is dropped by who began it, or by a policy owner")
            self.db[table].update({"_id": row["_id"], "status": "draft"}, {"$set": {"status": "withdrawn"}})
            self.track.append(actor, f"{kind}.draft_dropped", f"{kind}:{did}", data={"version": version})
