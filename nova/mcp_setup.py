"""The ``setup`` MCP server: read, check and propose changes to definitions from a chat.

Every kind is a row of :data:`KINDS`: JSON definitions, and agents' profiles. A block and an action may hold code: it is read for faults
and proposed, and nothing here runs it. Setup's workflow (``nova/setup_flow.py``), of which there is one, is changed by its own few
operations or as text, and proposed by itself. Scripts and the values of settings are refused by name: they are changed in Nova. Nothing here approves, signs, withdraws, retires or rolls back; a change proposed from
a chat waits for a second policy owner on its page (``docs/plans`` of issue #82). A view is a record that nobody approves (#554): the
change of one is saved, by the person whose chat it is and as that person may (``Hub.save_view``). Definitions that need each other (a new
record type and the workflow that moves it) are given in one call (``together_with``), checked as if all were in force
(``Hub.check_together``) and proposed as one change with one page (``Hub.propose_together``, issue #448).

The server is switched on like every other (``mcp.ask_access``, a second policy owner approves), so an organization can
open its data servers to everyone and this one to a few.
"""
from __future__ import annotations

import dataclasses
import difflib
import urllib.parse

from . import acting, approved, blocks, chat_asks, config_ops, gates, mcp, mcp_names, mcp_shapes, remarks, schema, schema_export, screen_widgets, setup_flow, specification_set, specifications
from .catalog import DefinitionError
from .hub import Denied, HubError, Invalid, NotFound, _and
from .view_records import OUTSIDE_ITS_SPACE, data_of, groups_of

REFUSED_KIND = ("the chat reads and proposes record types, workflows, views, screens, skills, gates, settings pages, agent profiles, blocks, actions and specifications, and Setup's workflow; "
                "scripts and the values of settings are changed in Nova")


def _kind(a: dict) -> str:
    """The kind asked for, if it is one of these; anything else (a block, a skill, a word of nothing) is refused in
    words, before anything is read."""
    kind = str(a.get("kind") or "").strip().lower()
    if kind not in KINDS:
        raise Denied(f"{REFUSED_KIND}" + (f" (asked for {kind!r})" if kind else ""))
    return kind


KIND_PROP = {"type": "string", "description": "one of type, workflow, view, screen, space-specification, record-specification, permission-specification, workflow-specification, screen-specification (records; a new one has the id new), skill, gate, settings (a settings page), block, action (both may hold code: proposed only, and nothing runs it before it is approved), agent (what an agent may do; an id that is new prepares the form that adds one, from {id, name, title, sponsor, groups, model, skills}) or setup (Setup's own workflow, whose id is setup, and those of what is asked for, such as people. "
                                                "A workflow says how something is approved)"}
ID_PROP = {"type": "string", "pattern": "^([A-Za-z0-9_.-]+|new:[A-Za-z0-9_-]+)$", "description": "the definition's id"}


CHANGE_PROPS = {"kind": KIND_PROP, "id": ID_PROP,
                "ops": {"type": "array", "items": {"type": "object"},
                        "description": "structural operations, each {op, ...}: add_field|set_field {name, type, label, required, "
                                       "help, choices}, remove_field {name}, add_choice|remove_choice {name, value}, add_state "
                                       "{id, label, tone, work: {title, instructions, assign_to, due}}, set_state {id, label, "
                                       "tone}, remove_state {id}, add_work {id, title, instructions, assign_to, due}, "
                                       "add_edge|set_edge {id, label, from, to}, remove_edge {id}, add_move {from, to, label}, "
                                       "set_key {set}. "
                                       "A state in which the work on a record is finished says terminal: true. Of Setup's workflow: "
                                       "add_state {label, after}, rename_state {state, label}, move_state {state, after}, remove_state {state}, "
                                       "add_move {from, to, label}, remove_move {from, to}, set_move {from, to, label, groups, comment, sign, gates}, "
                                       "and nothing else"},
                "edits": {"type": "array", "items": mcp._obj({"old": {"type": "string"}, "new": {"type": "string"}}, ["old", "new"]),
                          "description": "instead of ops: passages of its text to replace, in order, each old written there once"},
                "text": {"type": "string", "description": "the whole definition as JSON, instead of ops or edits"},
                "based_on": {"type": "integer", "minimum": 1,
                             "description": "a version still waiting for approval, to build on instead of the one in force"}}
MORE = 5  # the definitions ``together_with`` may add to the one given: what one approver can read as one change
SET_PROPS = {**CHANGE_PROPS,
             "space": {"type": "string", "description": "for a new view: the space (its key, its name or Type/id) it is a tab of, where it lists what is "
                                                        "kept there. Left out, it is the whole organization's"},
             "together_with": {"type": "array", "items": mcp._obj(CHANGE_PROPS, ["kind", "id"]),
                               "description": f"up to {MORE} more definitions of the same change, each {{kind, id, ops or "
                                              f"text, based_on}} as above: checked, approved and in force all together, or "
                                              f"none of them. A new record type and its workflow go together, and a new space specification with the new "
                                              f"specifications it names (ids like new:records, named as {{\"reference\": \"new:records\"}}, with no type before)."}}
CHANGE_SCHEMA = mcp._obj({**SET_PROPS, "note": {"type": "string", "maxLength": 300}}, ["kind", "id"])   # (checked as it is proposed)


def tools(hub, member: dict) -> list[dict]:
    """The tools this member sees on ``setup``."""
    return [
        {"name": "list_definitions", "title": "List definitions",
         "description": "The record types, workflows, views or screens of this organization in force: each one's id, label, "
                        "the version in force, and any version waiting for approval.",
         "inputSchema": mcp._obj({"kind": KIND_PROP}, ["kind"]),
         "annotations": {**mcp.READ, "title": "List definitions"}, "_call": ("setup_list", None)},
        {"name": "read_definition", "title": "Read a definition",
         "description": "One definition as its JSON text (remarks included): the version in force, or the version you "
                        "name (a waiting one, an earlier one). Without an id: how one of the kind is written (its keys, what goes in them, an example). "
                        "Read that before writing a new one.",
         "inputSchema": mcp._obj({"kind": KIND_PROP, "id": ID_PROP,
                                  "version": {"type": "integer", "minimum": 1,
                                              "description": "a version (left out: the one in force)"}},
                                 ["kind"]),
         "annotations": {**mcp.READ, "title": "Read a definition"}, "_call": ("setup_read", None)},
        {"name": "check_change", "title": "Check a change",
         "description": "Check a change to a definition before proposing it, and see what it "
                        "would do. Give ops (a list of structural operations: add_field, add_choice, add_state, "
                        "add_edge, set_key...), edits (passages of its text to replace) or text (the whole JSON definition, for a new one), and optionally "
                        "based_on (a waiting version to build on). Nothing is stored. Gives problems, diff (against "
                        "what is in force), impact (what approving it changes) and refused_at_approval (workflows "
                        "it would break). Check definitions that need each other in one call, the others in "
                        "together_with: a new record type and its workflow, or a field renamed in both (a view is "
                        "made once the record types it shows are in force, by itself). Each is then checked as if all were in force, and the answer lists them in definitions; "
                        "when one cannot be read, only that is said.",
         "inputSchema": CHANGE_SCHEMA, "annotations": {**mcp.READ, "title": "Check a change"},
         "_call": ("setup_check", None)},
        {"name": "propose_change", "title": "Propose a change",
         "description": "Propose a change to a definition, made as check_change checks it. Call "
                        "check_change first, so the person sees the diff before this runs. Nothing changes in Nova "
                        "until a second policy owner, not the person who proposed it, approves it on its page; the "
                        "answer gives the link to that page: give it to the person exactly as it is. Give ops, edits or text, and optionally based_on and a short "
                        "note. A view needs no approval: this saves it, and it is in force at once, so show the person the diff and ask "
                        "them first. A new view of one space (a project's tab) takes its space. Propose a new record type and its workflow together, in one call: one of them as the "
                        "change, the other in together_with. A type never names a workflow: records follow one in the spaces whose "
                        "workflow specification names it, so change that once both are in force. They are stored all or none, wait on one page, whose "
                        "link the answer gives, and are approved once.",
         "inputSchema": mcp._obj({**SET_PROPS, "note": {"type": "string", "maxLength": 300,
                                                         "description": "why, in a sentence (shown to the approvers)"}},
                                 ["kind", "id"]),
         "annotations": {**mcp.WRITE, "title": "Propose a change"}, "_call": ("setup_propose", None)},
        {"name": "list_my_proposals", "title": "My proposals",
         "description": "The changes you proposed: each one's status, waiting for "
                        "approval, approved or declined, and the link to its page. Those proposed together are one entry, "
                        "with its definitions and one link. Give a person a link exactly as it is here.",
         "inputSchema": mcp._obj({"kind": {"type": "string", "description": "only this kind"}}),
         "annotations": {**mcp.READ, "title": "My proposals"}, "_call": ("setup_mine", None)},
    ]


class Kind:
    """One kind of definition the chat builds, as the tools need it: how it is listed, read, checked and proposed, what
    it is called and on which page it is approved. This one is a kind of the catalog (``Hub.KINDS``)."""
    together = ""  # why it is not proposed with others ("" when it is)
    builds = ""    # why a change is not built on a waiting version ("" when it may be)

    def __init__(self, id: str, words: str, page: str, *, ops: bool = True) -> None:
        self.id, self.words, self.page, self.ops = id, words, page, ops

    def table(self, hub) -> tuple:
        return hub.KINDS[self.id]

    def ids(self, hub, member: dict) -> list[str]:
        """The definitions in force, and those that wait to be."""
        table, col = self.table(hub)
        return sorted(hub.db[table].distinct(col, {"status": {"$in": ["active", "proposed"]}}))

    def row(self, hub, member: dict, did: str, version: int | None = None) -> dict | None:
        """The version in force of a definition, or the one named."""
        table, col = self.table(hub)
        return hub._active_row(self.id, did) if version is None else hub.db[table].find_one({col: did, "version": version})

    def proposed(self, hub, did: str) -> list[dict]:
        """The versions waiting for approval, the oldest first."""
        table, col = self.table(hub)
        return list(hub.db[table].find({col: did, "status": "proposed"}, sort=[("version", 1)]))

    def listed(self, hub, member: dict) -> list[dict]:
        out = []
        for did in self.ids(hub, member):
            row = self.row(hub, member, did)
            shown = row or self.proposed(hub, did)[0]
            out.append({"id": did, "label": _name(hub, self.id, did, shown["source"]),
                        "version": row["version"] if row else None, "waiting": _waiting(hub, self.id, did)})
        return out

    def apply_ops(self, source: str, ops: list, notes: list[str]) -> str:
        if not self.ops:
            raise config_ops.OpError(f"{schema.a_an(self.words)} has no ops: give edits or text")
        return config_ops.apply_ops(self.id, source, ops, notes)

    def parse(self, hub, member: dict, written: str, problems: list[str]) -> tuple:
        """The text as it would be stored, and what it reads as."""
        written = hub.with_module_additions(self.id, written)
        return written, hub.check_definition(self.id, written)

    def consequences(self, hub, member: dict, got: dict, parsed) -> None:
        """What approving it would change and break."""
        got["impact"] = hub.impact_of(self.id, got["id"], hub._def_get(self.id, got["id"]), hub._def_parse(self.id, got["text"]))
        got["refused_at_approval"] = hub.broken_by_text(self.id, got["id"], got["text"])

    def checked(self, hub, member: dict, got: dict) -> None:
        """What else is wrong with it, beyond its text."""

    def propose(self, hub, member: dict, got: dict, note: str, extra: dict, seq: int | None) -> dict:
        # never the same-meaning shortcut, even for a policy owner: whatever a chat proposes waits for a second one
        out = hub.propose(self.id, member, got["text"], note, based_on=got["based_on"], shortcut=False, extra=extra)
        return _proposed(hub, member, got, out["version"])

    def mine(self, hub, member: dict) -> list[dict]:
        """The versions this member wrote, the newest first."""
        table, col = self.table(hub)
        return [{**r, "id": r[col]} for r in hub.db[table].find({"author": member["id"]}, sort=[("created_at", -1)])]


class ScreenKind(Kind):
    """A screen's text is told as its pages tell it: a picture on it that the member may not open is not named (``screen_widgets.told``)."""
    def row(self, hub, member: dict, did: str, version: int | None = None) -> dict | None:
        row = super().row(hub, member, did, version)
        return row and {**row, "source": screen_widgets.told(hub, member, did, row["source"])}

    def checked(self, hub, member: dict, got: dict) -> None:
        try:
            screen_widgets.kept(hub, member, got["id"], got["text"])
        except Invalid as exc:
            got["problems"] += exc.problems


class WorkflowKind(Kind):
    def parse(self, hub, member: dict, written: str, problems: list[str]) -> tuple:
        parsed = hub.check_workflow(written, member=member)
        # a block counts only when it is approved (the check at approval), never one that is only proposed
        problems += [p for p in hub._block_problems(parsed, approving=True) if p not in problems]
        return written, parsed

    def consequences(self, hub, member: dict, got: dict, parsed) -> None:
        try:
            before = hub.workflow(got["id"])[0]
        except (NotFound, HubError):
            before = None
        got["impact"] = hub.agent_impact_of(before, parsed)
        got["refused_at_approval"] = hub.broken_by_text(self.id, got["id"], got["text"])

    def propose(self, hub, member: dict, got: dict, note: str, extra: dict, seq: int | None) -> dict:
        out = hub.propose_workflow(member, got["text"], note, shortcut=False, extra=extra, based_on=got["based_on"])
        return _proposed(hub, member, got, out["version"])


class SetupKind(Kind):
    together = "everything else goes by Setup's workflow, so a change of it is proposed by itself, not together with others"

    def apply_ops(self, source: str, ops: list, notes: list[str]) -> str:
        return _setup_ops(source, ops)


class GateKind(Kind):
    """With the organization's gates, Nova's own: listed and read, and nobody changes one."""
    def listed(self, hub, member: dict) -> list[dict]:
        return super().listed(hub, member) + [{"id": g.id, "label": g.title, "version": None, "waiting": [], "novas": True}
                                              for g in gates.stock().values()]

    def row(self, hub, member: dict, did: str, version: int | None = None) -> dict | None:
        if version is None and (own := gates.stock().get(did)):
            return {"source": own.source, "version": None, "status": "active"}
        return super().row(hub, member, did, version)


class CodeKind(Kind):
    """A block or an own action, which may hold code: read for its faults and proposed, and never run from here. With the
    organization's actions, those Nova and its modules bring: listed and read, and nobody changes one."""
    def listed(self, hub, member: dict) -> list[dict]:
        own = super().listed(hub, member)
        if self.id != "action":
            return own
        return own + [mcp_shapes.action_line(hub, aid, fn) for aid, fn in mcp_shapes.step_actions(hub).items()
                      if aid not in {d["id"] for d in own}]

    def parse(self, hub, member: dict, written: str, problems: list[str]) -> tuple:
        if self.id == "action":
            return written, hub.check_action(written)
        parsed = hub.check_definition("block", written)
        problems += blocks.types(parsed).said
        return written, parsed

    def consequences(self, hub, member: dict, got: dict, parsed) -> None:
        try:
            before = (hub.block if self.id == "block" else hub.action)(got["id"])[0]
        except (NotFound, DefinitionError):
            before = None
        got["impact"] = (hub.block_impact_of if self.id == "block" else hub.action_impact_of)(before, parsed)
        got["refused_at_approval"] = hub.broken_by_text(self.id, got["id"], got["text"])

    def propose(self, hub, member: dict, got: dict, note: str, extra: dict, seq: int | None) -> dict:
        out = (hub.propose_block if self.id == "block" else hub.propose_action)(member, got["text"], note, based_on=got["based_on"],
                                                                               shortcut=False, extra=extra)
        return _proposed(hub, member, got, out["version"])


class ViewKind(Kind):
    """Views are records nobody approves (#554): only those the member may be told of, and a change is saved."""
    together = ("a view is not proposed with others: it is saved by itself, once the record types it shows are in force "
                "(leave the view {} out, and propose it when the rest is approved)")
    builds = "a view's change is in force once it is saved, and none is built on another: leave based_on out"

    def table(self, hub) -> tuple:
        return "view_versions", "view_id"   # (what was proposed before views were records)

    def ids(self, hub, member: dict) -> list[str]:
        return sorted(hub.view_ids_in_sight(member, {*hub._def_ids("view"), *(w["view_id"] for w in hub.waiting_view_changes())}))

    def row(self, hub, member: dict, did: str, version: int | None = None) -> dict | None:
        """A view only for whoever may open its space and is on its limit."""
        if hub.view_id_out_of_sight(member, did):
            return None
        row = hub._view_row(did, version)
        return row and {**row, "source": hub.view_told(member, did, row["source"])}

    def proposed(self, hub, did: str) -> list[dict]:
        return hub.waiting_view_changes(did)

    def listed(self, hub, member: dict) -> list[dict]:
        out = super().listed(hub, member)
        for r in hub.search_records(member, hub.view_type(), limit=500) if hub.view_type() else ():   # those of the spaces they may open, each with its space
            if (space := schema.ref_of(r.get("space"))) and self.row(hub, member, r["id"]):
                out.append({"id": r["id"], "label": r["name"], "version": int(r["meta"]["versionId"]), "waiting": [], "space": space})
        return out

    def consequences(self, hub, member: dict, got: dict, parsed) -> None:
        # (a view of a space the person may not open is, to them, not there)
        now = hub._def_parse(self.id, got["active"]["source"]) if got["active"] else None
        new = hub._def_parse(self.id, got["text"])
        if now:   # (whom it is for doesn't change from here: ``view_roles_refusal``)
            now = dataclasses.replace(now, roles=new.roles)
        got["impact"] = hub.impact_of(self.id, got["id"], now, new) if now or not got.get("space") else \
            [f"A new tab on the page of {hub.title(hub.records.read(*got['space'].split('/', 1)))}, for whoever may open it."]
        got["refused_at_approval"] = hub.broken_by_text(self.id, got["id"], got["text"])

    def checked(self, hub, member: dict, got: dict) -> None:
        did, written = got["id"], got["text"]
        got["outside"] = not got["active"] and hub.view_kept_outside(member, got["space"], {**data_of(written), "id": did})
        if got["outside"]:
            got["impact"] = ["Saving it keeps it outside the space, so it isn't in the left panel: only people may put views there. Only its "
                             "person sees it, until they open it and choose the space."]
        why = (None if got["outside"] else hub.view_change_refusal(member, got["space"], "edit" if got["active"] else "create")) \
            or hub.view_roles_refusal(member, hub.records.read(hub.view_type(), did), got["space"], groups_of(data_of(written)))
        got["problems"] += [why] if why else \
            hub.view_problems({**data_of(written), "sidebar": None, "id": did, "space": {"reference": got["space"]}}, member) if got["space"] \
            else hub.state_word_problems(member, data_of(written).get("widgets"))

    def propose(self, hub, member: dict, got: dict, note: str, extra: dict, seq: int | None) -> dict:
        did = got["id"]
        outside = got.get("outside")
        with hub.db:
            out = hub.save_view(member, got["text"], f"From the {extra['client']} chat, written by a model" + (f": {note}" if note else ""), cause=seq,
                                expected_version=got["active"]["version"] if got["active"] else None, space=None if outside else got["space"])
            if outside:
                hub.keep_to_one(member, out["ref"])
        said = OUTSIDE_ITS_SPACE.format(VIEW_PAGE.format(did)) if outside else f" ({VIEW_PAGE.format(did)})"
        return {"kind": self.id, "id": did, "version": out["version"], "status": "active", "link": VIEW_PAGE.format(did), "diff": got["diff"],
                "impact": got["impact"], "_text": f"saved the view {did}, version {out['version']}: it is in force{said}"}

    def mine(self, hub, member: dict) -> list[dict]:
        waits = {w["_id"] for w in hub.waiting_view_changes()}
        # (a change taken or dropped since, on the view's page, is left out)
        return [r for r in super().mine(hub, member) if r.get("together") or r["status"] != "proposed" or r["_id"] in waits]


class AgentKind(Kind):
    """What an agent may do: the profile on its page, without what is chosen there from what the person may open (what it reads to
    answer a mention) and without its Frames."""
    HELD = ("model", "vision_model", "reading_model", "max_risk", "skills", "direct_writes", "thinking", "settle")
    together = "an agent's profile is not proposed with others: it is approved on the agent's page (leave the agent {} out, and propose it by itself)"
    builds = "a change of an agent's profile is made on the one in force, and replaces one that waits: leave based_on out"

    def _text(self, did: str, profile: dict) -> str:
        return remarks.dumps({"id": did, **{k: profile[k] for k in self.HELD if k in profile}})

    def _agent(self, hub, did: str) -> dict | None:
        return next((m for m in hub.members("agent") if m["id"] == did), None)

    NEW = ("id", "name", "title", "sponsor", "groups", "model", "skills")

    def prepared(self, hub, member: dict, did: str, a: dict) -> dict | None:
        """A new agent asked of the chat: what the add form would refuse, and the form filled in. Nothing is stored: a person adds
        it there. None: the agent is there already."""
        if self._agent(hub, did):
            return None
        if a.get("text") is None:
            raise NotFound(f"there is no agent {did!r}: give its whole text to prepare adding one")
        try:
            doc = remarks.raw(str(a["text"]))
        except remarks.TextError as exc:
            raise Invalid(f"the text is not a JSON definition: {exc}") from None
        groups, skills = doc.get("groups") or [], doc.get("skills") or []
        if doc.get("id") != did or set(doc) - set(self.NEW) or not all(isinstance(x, list) and all(isinstance(y, str) for y in x) for x in (groups, skills)):
            raise Invalid(f"a new agent is given as {{{', '.join(self.NEW)}}}, its id {did!r}, groups and skills lists of ids")
        said = {k: str(doc.get(k) or "").strip() for k in ("name", "title", "sponsor", "model")}
        people = [p["id"] for p in hub.members("person") if said["sponsor"].casefold() in (p["id"], p["name"].casefold())]
        said["sponsor"] = people[0] if len(people) == 1 else said["sponsor"]
        profile = {**({"model": said["model"]} if said["model"] else {}), **({"skills": skills} if skills else {})}
        problems = []
        if said["sponsor"] and said["sponsor"] not in people:
            problems.append(f"there is no one person {said['sponsor']!r} to sponsor it")
        elif why := hub.new_member_refusal(member, {"id": did, "kind": "agent", "name": said["name"], "sponsor": said["sponsor"] or None,
                                                    "roles": groups, "profile": profile}):
            problems.append(why)
        if said["model"] and said["model"] not in {r["spec"] for r in hub.models.offered()["models"]}:
            problems.append(f"the model {said['model']!r} is not among those Nova can reach now")
        form = {"from": "chat", "kind": "agent", "id": did, **said, "roles": ",".join(groups), "skills": ",".join(skills)}
        return {"kind": self.id, "id": did, "status": "prepared", "problems": problems,
                "link": "/team/new?" + urllib.parse.urlencode({k: v for k, v in form.items() if v})}

    def row(self, hub, member: dict, did: str, version: int | None = None) -> dict | None:
        if not (agent := self._agent(hub, did)):
            return None
        rows = hub.agent_profile_versions(did)
        row = next((r for r in rows if (r["status"] == "active" if version is None else r["version"] == version)), None)
        if row is None and version is not None:
            return None
        return {"source": self._text(did, (row or agent)["profile"]), "version": row and row["version"], "status": row["status"] if row else "active"}

    def proposed(self, hub, did: str) -> list[dict]:
        return [{k: v for k, v in r.items() if k != "based_on"} for r in reversed(hub.agent_profile_versions(did)) if r["status"] == "proposed"]

    def listed(self, hub, member: dict) -> list[dict]:
        return [{"id": m["id"], "label": m["name"], "version": self.row(hub, member, m["id"])["version"], "waiting": _waiting(hub, self.id, m["id"])}
                for m in hub.members("agent")]

    def parse(self, hub, member: dict, written: str, problems: list[str]) -> tuple:
        doc = remarks.raw(written)
        said = {k: v for k, v in doc.items() if k not in ("id", "remark")}
        if other := sorted(set(said) - set(self.HELD)):
            raise Invalid(f"the chat changes {', '.join(self.HELD)} of an agent, not {', '.join(other)}: that is changed on the agent's page, if at all")
        held = self._agent(hub, doc["id"])
        now = {"max_risk": "low", "skills": [], **held["profile"]}
        profile = hub._check_profile({**now, **said}, held["id"], frozenset(now["skills"]))
        if profile == hub._check_profile(now, None, frozenset(now["skills"])):
            problems.append("that is the profile in force: there is nothing to propose")
        return written, said

    def consequences(self, hub, member: dict, got: dict, parsed) -> None:
        now = self._agent(hub, got["id"])["profile"]
        got["impact"] = [f"{k}: {now.get(k)!r} becomes {v!r}" for k, v in parsed.items() if now.get(k) != v]

    def propose(self, hub, member: dict, got: dict, note: str, extra: dict, seq: int | None) -> dict:
        changes = {k: v for k, v in remarks.raw(got["text"]).items() if k not in ("id", "remark")}
        out = hub.propose_agent_profile(member, got["id"], changes, note, shortcut=False, extra=extra)
        return {**_proposed(hub, member, got, out["version"]), "waits_for": "a policy owner, who approves it on the agent's page"}

    def mine(self, hub, member: dict) -> list[dict]:
        rows = hub.db.agent_profile_versions.find({"author": member["id"]}, sort=[("created_at", -1)])
        return [{**r, "id": r["agent_id"]} for r in rows]


class _Undone(Exception):
    """A write that was only tried: raised so that its transaction is undone."""

    def __init__(self, got) -> None:
        self.got = got


# the state of a record that counts once approved, as a proposal's status
RECORD_STANDS = {approved.IN_FORCE: "active", approved.RETIRED: "retired", approved.DRAFT: "withdrawn"}


class SpecificationKind(Kind):
    """A kind of specification (``specifications.KINDS``): records that count once approved. A change is written and sent for review
    by the record's own moves, as the person as a model holds them (``acting``), so what is written only in person (who may do what) is
    refused here. Approving is theirs, on its page. To check one is to do the same and undo it."""
    together = ("specifications go together only as a new space specification with the new ones it names; else one at a time, "
                "each after what it names (leave {} out)")
    builds = "a specification that waits is approved or sent back on its page before it is changed: leave based_on out"

    def __init__(self, spec) -> None:
        super().__init__(spec.label.lower().replace(" ", "-"), spec.label.lower(), "/records/" + spec.type + "/{}", ops=False)
        self.spec = spec

    def _record(self, hub, member: dict, did: str) -> dict | None:
        """The stored record, for whoever may open it."""
        rec = hub.records.read(self.spec.type, did) if hub.record_type(self.spec.type) else None
        return rec if rec and hub.may(member, "view", rec) else None

    def _said(self, hub, did: str, rec: dict) -> dict:
        rt = hub.record_type(self.spec.type)
        names = ("name", "about", *(f["name"] for f in self.spec.fields))
        return {"id": did, **{n: v for n in names if rt.field(n) and (v := rec.get(rt.field(n)["path"])) not in (None, "", [])}}

    def row(self, hub, member: dict, did: str, version: int | None = None) -> dict | None:
        if not (stored := self._record(hub, member, did)):
            return None
        rec = hub.face_of(member, stored)
        now = int(rec["meta"]["versionId"])
        if version not in (None, now):
            return None
        return {"source": remarks.dumps(self._said(hub, did, rec)), "version": now, "status": rec.get(approved.STATUS)}

    def proposed(self, hub, did: str) -> list[dict]:
        rec = hub.records.read(self.spec.type, did)
        if not rec or rec.get(approved.STATUS) in (approved.DRAFT, approved.IN_FORCE, approved.RETIRED):
            return []
        sent = hub.db.events.find_one({"subject": f"{self.spec.type}/{did}", "action": "record.transitioned"}, sort=[("seq", -1)])
        return [{"version": int(rec["meta"]["versionId"]), "author": sent and sent["actor"], "note": ""}]

    def listed(self, hub, member: dict) -> list[dict]:
        if not hub.record_type(self.spec.type):
            return []
        return [{"id": r["id"], "label": r.get("name") or r["id"], "version": int(r["meta"]["versionId"]), "status": r.get(approved.STATUS),
                 "waiting": _waiting(hub, self.id, r["id"])} for r in hub.search_records(member, self.spec.type, limit=500)]

    def _move(self, hub, rec: dict, frm: str, to=None) -> str:
        """The state the record's own unsigned move leads to from ``frm``."""
        lc = hub.record_type(self.spec.type).lifecycle
        for t in lc["transition"]:
            if schema.leaves(lc, t, frm) and not t.get("sign") and (t["to"] == to if to else t["to"] not in (frm, approved.RETIRED)):
                return t["to"]
        raise Invalid(f"{schema.a_an(self.words)} that is {frm!r} is not changed or sent from here: see its page")

    def _write(self, hub, member: dict, doc: dict, note: str, seq: int | None) -> str:
        """Make or change the record and send it for review, as the person, by the hub's own checks."""
        did = doc["id"]
        data = {k: v for k, v in doc.items() if k not in ("id", "remark")}
        if did == "new":
            rec = hub.create_record(member, self.spec.type, data, cause=seq)
        else:
            if not (rec := self._record(hub, member, did)):
                raise NotFound(f"there is no {self.words} {did!r}")
            data = {k: v for k, v in data.items() if v != self._said(hub, did, rec).get(k)}
        ref = f"{self.spec.type}/{rec['id']}"
        state = rec.get(approved.STATUS) or approved.DRAFT
        if state != approved.DRAFT:
            if state != approved.IN_FORCE:
                raise Invalid(f"it is {state!r}: it is approved or sent back on its page before it is changed")
            if not data:
                raise Invalid("that is what it says: there is nothing to propose")
            rec = hub.move_record(member, ref, self._move(hub, rec, state, approved.DRAFT), cause=seq)
        if data and did != "new":
            hub.update_record(member, ref, data, cause=seq)
        hub.move_record(member, ref, self._move(hub, rec, approved.DRAFT), comment=note or None, cause=seq)
        return rec["id"]

    def parse(self, hub, member: dict, written: str, problems: list[str]) -> tuple:
        if not hub.record_type(self.spec.type):
            raise Invalid(f"this organization keeps no {self.words}s")
        doc = remarks.raw(written)
        known = {"id", "remark", "name", "about", *(f["name"] for f in self.spec.fields)}
        if other := sorted(set(doc) - known):
            raise Invalid(f"{schema.a_an(self.words)} says {', '.join(sorted(known - {'id', 'remark'}))}, not {', '.join(other)}")
        return written, doc

    def consequences(self, hub, member: dict, got: dict, parsed) -> None:
        def tried():
            with acting.acting_for(hub, member, _client(hub, member, None)) as held:
                rid = self._write(hub, held, parsed, "", None)
            rec = hub.records.read(self.spec.type, rid)
            raise _Undone(specifications.in_words(hub, self.spec.type, rec))
        try:
            with gates.quietly(not_asked=True):   # nothing of it is kept, so no action is run for it
                hub.db.atomic(tried)
        except _Undone as done:
            got["impact"] = [f"It would say: {w}" for w in done.got]
        except HubError as exc:
            got["problems"] += [str(exc), *(p for p in getattr(exc, "problems", None) or [] if p != str(exc))]

    def propose(self, hub, member: dict, got: dict, note: str, extra: dict, seq: int | None) -> dict:
        def write():
            with acting.acting_for(hub, member, extra["client"]) as held:   # the history says it came through the chat
                return self._write(hub, held, remarks.raw(got["text"]), note, seq)
        rid = hub.db.atomic(write)
        rec = hub.records.read(self.spec.type, rid)
        out = _proposed(hub, member, {**got, "id": rid}, int(rec["meta"]["versionId"]))
        return {**out, "waits_for": "approval on its page, by whoever may approve it",
                "_text": f"sent {self.words} {rid} for review: it waits for approval ({out['link']})"}

    def mine(self, hub, member: dict) -> list[dict]:
        sent = hub.db.events.find({"actor": member["id"], "data.via": "model", "action": "record.transitioned",
                                   "subject": {"$regex": f"^{self.spec.type}/"}}, sort=[("seq", -1)])
        out = {}
        for ev in sent:
            did = ev["subject"].partition("/")[2]
            if did not in out and (rec := self._record(hub, member, did)):
                out[did] = {"id": did, "version": int(rec["meta"]["versionId"]), "status": RECORD_STANDS.get(rec.get(approved.STATUS), "proposed"),
                            "note": "", "created_at": ev["at"]}
        return list(out.values())


KINDS = {k.id: k for k in (Kind("type", "record type", "/define/types/{}#v{}"), WorkflowKind("workflow", "workflow", "/workflows/{}#v{}"),
                           ViewKind("view", "view", "/define/views/{}#v{}"),
                           ScreenKind("screen", "screen", "/define/screens/{}#v{}", ops=False),
                           Kind("skill", "skill", "/define/skills/{}#v{}", ops=False),
                           GateKind("gate", "gate", "/define/gates/{}#v{}", ops=False),
                           Kind("settings", "settings page", "/define/settings/{}#v{}", ops=False),
                           CodeKind("block", "block", "/blocks/{}#v{}", ops=False), CodeKind("action", "action", "/actions/{}#v{}", ops=False),
                           AgentKind("agent", "agent profile", "/team/{}#proposed-profile", ops=False),
                           SetupKind(setup_flow.KIND, "Setup's workflow", "/define/setup/{}#v{}"),
                           *(SpecificationKind(k) for k in specifications.KINDS.values()))}
VIEW_PAGE = "/views/{}"
SET_PAGE = "/specification-sets/{}"
KIND_OF = {k.spec.type: k.id for k in KINDS.values() if isinstance(k, SpecificationKind)}
TOGETHER_PAGE = "/define/together/{}"  # the one page of what was proposed together


def _name(hub, kind: str, did: str, source: str) -> str:
    try:
        return hub._definition_name(kind, did, source)
    except Exception:  # noqa: BLE001 - a text that does not read is listed by its id
        return did


def _waiting(hub, kind: str, did: str) -> list[dict]:
    out = []
    for r in KINDS[kind].proposed(hub, did):
        who = hub.db.members.get(r["author"]) or {}
        out.append({"version": r["version"], "by": who.get("name") or r["author"], "note": r.get("note") or "",
                    **({"based_on": r["based_on"]} if r.get("based_on") is not None else {})})
    return out


def _list(hub, member: dict, a: dict) -> dict:
    kind = _kind(a)
    out = KINDS[kind].listed(hub, member)
    if kind == "type":   # Nova's own, which nobody changes
        novas = hub.fixed_types()
        out = [d for d in out if d["id"] not in novas]
    return {"kind": kind, "definitions": out, "_text": f"{len(out)} {KINDS[kind].words}(s)"}


def _read(hub, member: dict, a: dict) -> dict:
    kind = _kind(a)
    did = str(a.get("id") or "")
    if not did:
        shape = schema_export.schemas().get(f"{kind}.json")
        if kind == "type" and shape:   # who may read a field is a permission specification's to say (#782): not offered
            shape["properties"]["field"]["items"]["properties"].pop("scheme", None)
        of = KINDS[kind]
        how = mcp_shapes.of_specification(hub, of.spec) if isinstance(of, SpecificationKind) else mcp_shapes.of(hub, kind)
        return {"kind": kind, **(how or {}), "shape": shape, "has_ops": of.ops,   # (the words before the schema: a long answer is cut at its end)
                "_text": f"how {schema.a_an(of.words)} is written" if how else f"the keys {schema.a_an(of.words)} takes" if shape else
                f"{of.words} is changed by its {'ops' if of.ops else 'text'}"}
    row = KINDS[kind].row(hub, member, did, None if a.get("version") is None else int(a["version"]))
    if not row and kind == "action" and a.get("version") is None and (fn := mcp_shapes.step_actions(hub).get(did)):
        out = mcp_shapes.of_action(hub, did, fn)
        return {**out, "_text": f"{did} of {out['from']}: {out['does'][:200]}"}
    if not row:
        raise NotFound(f"there is no {KINDS[kind].words} {did!r}" + (f" version {a['version']}" if a.get("version") else
                                                                      " in force"))
    return {"kind": kind, "id": did, "version": row["version"], "status": row["status"], "text": row["source"],
            **(mcp_shapes.of_own_action(hub, did, row) if kind == "action" else {}),
            "waiting": _waiting(hub, kind, did), "_text": f"{KINDS[kind].words} {did}" + (f", version {row['version']}" if row["version"] else ", one of Nova's own")}


def _normal(source: str) -> str:
    try:
        return remarks.dumps(remarks.raw(source))
    except remarks.TextError:
        return source


def _called(x: dict) -> str:
    """A definition as the chat's answers name it: ``workflow equipment-loan``."""
    if x["kind"] == setup_flow.KIND:
        return f"the {setup_flow.title_of(x['id'])} workflow" if x.get("id") in setup_flow.ASKS else KINDS[x["kind"]].words
    return f"{KINDS[x['kind']].words} {x['id']}"


def _untaken(hub, did: str, before: str | None, after: str) -> list[str]:
    """Said of each work step a change adds that no group may take: none on any way out of its state, nor to move the records."""
    def worked(doc: dict) -> dict:
        return {s.get("id"): s for s in doc.get("state") or [] if isinstance(s, dict) and s.get("work")}
    try:
        doc = remarks.raw(after)
        had = worked(remarks.raw(before)) if before else {}
    except remarks.TextError:
        return []
    out = []
    for sid, state in worked(doc).items():
        if sid in had:
            continue
        ways = [x.get("id") for x in doc.get("edge") or [] if isinstance(x, dict) and x.get("from") == sid]
        if not any(hub.exit_takers(did, way, doc.get("record")) for way in ways):
            out.append(f"Nobody may take the work of {state.get('label') or sid} yet: say who on the Access tab "
                       f"(/workflows/{did}/access), or by move in the permission specification of the space")
    return out


def _worked_out(hub, member: dict, a: dict) -> dict:
    """The text a change comes to, not yet checked against the organization: its ops made on what is in force (or on the
    waiting version it is based on), or the text given, with what is wrong with either. ``active`` and ``under``: the
    versions in force and built on."""
    kind = _kind(a)
    did = str(a.get("id") or "")
    ops, edits, text, based_on = a.get("ops"), a.get("edits"), a.get("text"), a.get("based_on")
    if sum(x is not None for x in (ops, edits, text)) != 1:
        raise Invalid("give ops (structural operations on what is in force), edits (passages of its text to replace) or text "
                      "(the whole definition), one of them")
    active, under = KINDS[kind].row(hub, member, did), None
    if isinstance(KINDS[kind], SpecificationKind) and active is None and did != "new":
        raise NotFound(f"there is no {KINDS[kind].words} {did!r}: a new one is given the id new")
    if kind == "agent" and active is None:
        raise NotFound(f"there is no agent {did!r}")
    space = _space(hub, member, kind, a.get("space"), active)
    if based_on is not None:
        if KINDS[kind].builds:
            raise Invalid(KINDS[kind].builds)
        under = KINDS[kind].row(hub, member, did, int(based_on))
        if not under or under["status"] != "proposed":
            raise Invalid(f"version {based_on} is not waiting for approval, so a change cannot be built on it: leave "
                          f"based_on out to change what is in force")
    base = under or active
    notes: list[str] = []
    problems: list[str] = []
    written = None
    if text is None and base is None:
        raise NotFound(f"there is no {KINDS[kind].words} {did!r} in force to change: give its whole text instead")
    if edits is not None:
        try:
            text = _edited(base["source"], edits)
        except config_ops.OpError as exc:
            problems.append(str(exc))
    if ops is not None:
        try:
            written = KINDS[kind].apply_ops(base["source"], ops, notes)
        except (config_ops.OpError, setup_flow.NotDone) as exc:
            problems.append(str(exc))
    elif text is not None:
        try:
            said = remarks.raw(str(text)).get("id")
            written = _normal(str(text))
            if said != did:
                problems.append(f"the text's id is {said!r}, not {did!r}")
        except (remarks.TextError, AttributeError) as exc:
            problems.append(f"the text is not a JSON definition: {exc}")
    if kind == "workflow" and written and not problems:
        notes += _untaken(hub, did, base and base["source"], written)
    return {"kind": kind, "id": did, "text": written, "problems": problems, "impact": [], "refused_at_approval": [],
            "notes": notes, "based_on": based_on, "ops": ops, "active": active, "under": under, "space": space}


def _edited(source: str, edits: list) -> str:
    """The text with each passage replaced, in order; each must be written there once."""
    if not isinstance(edits, list) or not edits or not all(isinstance(x, dict) and isinstance(x.get("old"), str) and isinstance(x.get("new"), str) for x in edits):
        raise config_ops.OpError("edits is a list of {old, new}, each a text")
    for i, x in enumerate(edits, 1):
        if (n := source.count(x["old"]) if x["old"] else 0) != 1:
            raise config_ops.OpError(f"edit {i}: its old passage is in the text {n} times, not once: give more of what is around it")
        source = source.replace(x["old"], x["new"])
    return source


def _space(hub, member: dict, kind: str, said, active: dict | None) -> str | None:
    """The space a view is, or is to be, a view of; None: of the whole organization."""
    if said and (kind != "view" or active):
        raise Invalid("space is for a new view, the space it is a tab of: leave it out")
    if not said:
        return (active or {}).get("space")
    names = mcp_names.Names(hub, member, None)
    ref = names.record("space", str(said), hub.space_types())
    names.done()
    if ref.partition("/")[0] not in hub.space_types() or not hub._may_open_space(member, ref):   # (an address is taken as it is given)
        raise NotFound(f"there is no space {said!r}")
    return ref


def _setup_ops(source: str, ops: list) -> str:
    """Setup's workflow with the operations made, in order: its editor's own, and no other."""
    if not isinstance(ops, list) or not ops or not all(isinstance(op, dict) for op in ops):
        raise config_ops.OpError("ops is a list of operations, each an object with op and its arguments")
    for i, op in enumerate(ops, 1):
        try:
            source = setup_flow.changed(source, str(op.get("op")), {k: v for k, v in op.items() if k != "op"})
        except setup_flow.NotDone as exc:
            raise config_ops.OpError(f"op {i}: {exc}") from None
    return source


def _diff(got: dict) -> str:
    if got["text"] is None:
        return ""
    old = _normal(got["active"]["source"]) if got["active"] else ""
    return "\n".join(difflib.unified_diff(old.splitlines(), got["text"].splitlines(), "in force", "proposed",
                                          lineterm="", n=2))


def _whole_sets(hub, changes: list[dict]) -> None:
    """A version proposed together with others is built on only by a change that builds on each of them
    (``Hub.propose_together`` refuses it otherwise): said here, before it is proposed, with what is left out."""
    built_on = {(g["kind"], g["id"], g["based_on"]) for g in changes}
    for g in changes:
        if not (g["under"] or {}).get("together"):
            continue
        rows = [(k, r[hub.KINDS[k][1]], r["version"]) for k, r in hub.rows_together(g["under"]["together"])]
        if left := [f"{_called({'kind': k, 'id': i})} (version {v})" for k, i, v in rows if (k, i, v) not in built_on]:
            g["problems"].insert(0, f"version {g['based_on']} was proposed together with {_and(left)}: a change built on "
                                    f"it is proposed together with one built on each of them (together_with, each with "
                                    f"its based_on)")


def _prepare(hub, member: dict, a: dict) -> dict:
    """A change as asked, worked out and checked, with nothing stored: the text it comes to, and what is wrong with
    it, what it would do, and what approving it would break."""
    got = _worked_out(hub, member, a)
    kind, written, problems, parsed = KINDS[got["kind"]], got["text"], got["problems"], None
    if written is not None and not problems:
        try:
            written, parsed = kind.parse(hub, member, written, problems)
        except DefinitionError as exc:
            problems += list(exc.problems)
        except Invalid as exc:
            problems += [str(exc), *(p for p in exc.problems if p != str(exc))]
        except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:
            problems.append(f"it is not shaped as expected ({type(exc).__name__}: {exc})")
        written = got["text"] = hub._written(written)
    if parsed is not None and not problems:
        kind.consequences(hub, member, got, parsed)
    if not problems:
        kind.checked(hub, member, got)
    _whole_sets(hub, [got])
    return {**got, "diff": _diff(got)}


def _prepare_together(hub, member: dict, a: dict) -> list[dict]:
    """The change given and those in its ``together_with``, each as ``_prepare`` gives one, checked as if all of them
    were in force (``Hub.check_together``)."""
    asked = [a, *a["together_with"]]
    if len(asked) > MORE + 1:
        raise Invalid(f"one change holds at most {MORE + 1} definitions, the one given and {MORE} in together_with; this "
                      f"has {len(asked)}: keep together those that need each other, and propose the rest apart")
    for x in asked:  # a kind the chat does not change is refused before any of them is read
        if why := KINDS[_kind(x)].together:
            raise Invalid(why.format(x.get("id")))
    out = []
    for x in asked:
        try:
            out.append(_worked_out(hub, member, x))
        except (Invalid, NotFound) as exc:
            raise type(exc)(f"{_called({'kind': _kind(x), 'id': x.get('id')})}: {exc}") from None
    if not any(got["problems"] for got in out):  # one that cannot be read: only that is said
        checked = hub.check_together([{"kind": got["kind"], "id": got["id"], "source": got["text"]} for got in out], member=member)
        for got, x in zip(out, checked, strict=True):
            got.update(text=x["source"], problems=x["problems"], impact=x["impact"], refused_at_approval=x["broken"])
    _whole_sets(hub, out)
    return [{**got, "diff": _diff(got)} for got in out]


CHECKED = ("kind", "id", "problems", "diff", "impact", "refused_at_approval", "notes")


def _said(hub, member: dict, got: dict, keys=CHECKED) -> dict:
    """What was worked out of a change, as ``member`` is told it."""
    return {k: specifications.told(hub, got[k], member) if k in ("problems", "impact", "refused_at_approval") else got[k] for k in keys}


def _new_agent(hub, member: dict, a: dict) -> dict | None:
    """What a change that adds an agent comes to, or None when it is no such change."""
    if _kind(a) != "agent" or a.get("together_with"):
        return None
    out = KINDS["agent"].prepared(hub, member, str(a.get("id") or ""), a)
    if out is None:
        return None
    n = len(out["problems"])
    return {**out, "ok": not n, "_text": f"{n} problem(s)" if n else
            f"nothing exists yet: a person opens {out['link']} and presses Add"}


def _set_asked(hub, member: dict, a: dict) -> dict | None:
    """What a new space specification, with any of the new ones it names, comes to as the ask a person says yes to, or None
    when the change is no such set. Nothing is written."""
    items = [a, *(a.get("together_with") or [])]
    kinds = [KINDS[_kind(x)] for x in items]
    if not any(isinstance(k, SpecificationKind) and k.spec.type == specifications.SPACE for k in kinds) \
            or not specification_set.is_new(str(a.get("id") or "")):
        return None
    parts = []
    for x, kind in zip(items, kinds, strict=True):
        did = str(x.get("id") or "")
        if not isinstance(kind, SpecificationKind) or not specification_set.is_new(did):
            raise Invalid(f"a set is one space specification and the new specifications it names: propose {did} apart")
        if not x.get("text") or x.get("ops") or x.get("edits"):
            raise Invalid(f"{did}: a new specification is given as its whole text")
        try:
            data = remarks.raw(str(x["text"]))
        except remarks.TextError as exc:
            raise Invalid(f"{did}: the text is not JSON: {exc}") from None
        if data.pop("id", did) != did:
            raise Invalid(f"{did}: the text's id is another")
        data.pop("remark", None)
        parts.append({"type": kind.spec.type, "id": did, "data": data})

    def refs(value):   # the chat opens each that is there itself, before anything is asked with the person's standing
        if isinstance(value, dict):
            if set(value) == {"reference"} and "/" in str(value["reference"]):
                if specification_set.is_new(str(value["reference"]).partition("/")[2]):
                    raise Invalid(f"name a new specification of this change as {{\"reference\": \"{str(value['reference']).partition('/')[2]}\"}}, "
                                  "with no type before it")
                hub.read_record(member, str(value["reference"]))
            for v in value.values():
                refs(v)
        elif isinstance(value, list):
            for v in value:
                refs(v)
    refs([p["data"] for p in parts])
    return {"parts": parts, "chat_of": member["id"], "why": _note(a)[:300]}


def _set_problems(hub, member: dict, exc: HubError) -> list[str]:
    """What is wrong with a set, each fault and not only how many there are, as ``member`` is told it (their page lists the same)."""
    return specifications.told(hub, getattr(exc, "problems", None) or [str(exc)], member)


def _check(hub, member: dict, a: dict) -> dict:
    if args := _set_asked(hub, member, a):
        with acting.asking_for_themselves(hub, member) as who:
            try:
                chat_asks.tried(hub, who, args["parts"])
                problems = []
            except HubError as exc:
                problems = _set_problems(hub, member, exc)
        return {"ok": not problems, "problems": problems, "_text": "no problems" if not problems else problems[0]}
    if got := _new_agent(hub, member, a):
        return got
    if a.get("together_with"):
        got = _prepare_together(hub, member, a)
        wrong = [g for g in got if g["problems"] or g["refused_at_approval"]]
        n = sum(len(g["problems"]) + len(g["refused_at_approval"]) for g in wrong)
        return {"ok": not wrong, "definitions": [_said(hub, member, g) for g in got],
                "_text": f"{n} problem(s), in {_and([_called(g) for g in wrong])}" if wrong else "no problems"}
    out = _said(hub, member, _prepare(hub, member, a))
    out["ok"] = not out["problems"] and not out["refused_at_approval"]
    out["_text"] = ("no problems" if out["ok"] else f"{len(out['problems']) + len(out['refused_at_approval'])} problem(s)")
    return out


def link(kind: str, did: str, version: int) -> str:
    """The page in Nova where a version is read and approved."""
    return KINDS[kind].page.format(did, version)


def _client(hub, member: dict, seq: int | None) -> str:
    """The chat client that made the call: the model client acting for the person, else the client the credential names."""
    got = acting.client_for(member.get("id"))
    if got:
        return got
    ev = hub.track.get(seq) if seq else None
    return str(((ev or {}).get("data") or {}).get("client", {}).get("name") or "chat")


def _refuse_problems(problems: list[str], broken: list[str]) -> None:
    if problems:
        raise Invalid("the change has problems: nothing was proposed", problems)
    if broken:
        raise Invalid("approving this change would break workflows the organization runs: nothing was proposed", broken)


def _note(a: dict) -> str:
    return " ".join(str(a.get("note") or "").split())[:300]


def _extra(hub, member: dict, got: dict, seq: int | None) -> dict:
    """What a proposal's event says besides its version and note: a model wrote it, through which client, by which ops."""
    return {"via": "model", "client": _client(hub, member, seq), **({"ops": got["ops"]} if got["ops"] else {})}


def _propose(hub, member: dict, a: dict, seq: int | None) -> dict:
    if args := _set_asked(hub, member, a):
        with acting.acting_for(hub, member, _client(hub, member, seq)) as held:
            if not (tried := _check(hub, member, a))["ok"]:
                raise Invalid("nothing was proposed", tried["problems"])
            where = chat_asks.make(hub, held, "specset", args)
        return {"status": "asked", "link": where, "waits_for": "your yes on that page, which writes them and sends them for approval",
                "_text": f"nothing is written yet: press Yes on {where}; they then wait for approval"}
    if got := _new_agent(hub, member, a):
        _refuse_problems(got["problems"], [])
        return got
    if a.get("together_with"):
        return _propose_together(hub, member, a, seq)
    got = _prepare(hub, member, a)
    _refuse_problems(got["problems"], got["refused_at_approval"])
    return KINDS[got["kind"]].propose(hub, member, got, _note(a), _extra(hub, member, got, seq), seq)


def _proposed(hub, member: dict, got: dict, version: int) -> dict:
    """The answer to a change that now waits on its page."""
    kind, did = got["kind"], got["id"]
    return {"kind": kind, "id": did, "version": version, "status": "proposed", "link": link(kind, did, version),
            "waits_for": "a second policy owner, not the person who proposed it, who approves it on its page",
            **_said(hub, member, got, ("diff", "impact")), **({"notes": got["notes"]} if got.get("notes") else {}),
            "_text": f"proposed version {version} of {_called({'kind': kind, 'id': did})}: it waits for a second policy owner "
                     f"({link(kind, did, version)})"}


def _propose_together(hub, member: dict, a: dict, seq: int | None) -> dict:
    """The change and its ``together_with`` as one proposal, which never takes the same-meaning shortcut either."""
    got = _prepare_together(hub, member, a)
    _refuse_problems([specifications.reason(f"{_called(g)}: ", p) for g in got for p in g["problems"]],
                     [specifications.reason(f"{_called(g)}: ", p) for g in got for p in g["refused_at_approval"]])
    out = hub.propose_together(member, [{"kind": g["kind"], "id": g["id"], "source": g["text"], "based_on": g["based_on"],
                                         "extra": _extra(hub, member, g, seq)} for g in got], _note(a))
    version = {(d["kind"], d["id"]): d["version"] for d in out["definitions"]}
    where = TOGETHER_PAGE.format(out["together"])
    return {"together": out["together"], "status": "proposed", "link": where,
            "waits_for": "a second policy owner, not the person who proposed them, who approves them all at once on "
                         "their page",
            "definitions": [{**_said(hub, member, g, ("kind", "id", "diff", "impact", "notes")), "version": version[g["kind"], g["id"]]} for g in got],
            "_text": f"proposed {_and([_called(g) for g in got])} together: they wait for a second policy owner ({where})"}


STATUS_WORDS = {"proposed": "waiting for approval", "active": "approved, in force", "retired": "approved, replaced since",
                "withdrawn": "declined or withdrawn"}


def _status(row: dict) -> str:
    return STATUS_WORDS.get(row["status"], row["status"])


def _set_entry(hub, entry: dict) -> dict:
    """What was proposed together, as one entry of ``list_my_proposals``: every definition of it, whatever kind was asked
    for. They wait, and are approved or declined, as one; only what came since can tell them apart."""
    definitions = [{"kind": k, "id": r[hub.KINDS[k][1]], "version": r["version"], "status": _status(r)}
                   for k, r in hub.rows_together(entry["together"])]
    said = {d["status"] for d in definitions}
    return {"together": entry["together"], "definitions": definitions,
            "status": said.pop() if len(said) == 1 else "approved, some replaced since",
            "note": entry["note"], "link": TOGETHER_PAGE.format(entry["together"]), "created_at": entry["created_at"]}


def _sets_said_yes_to(hub, member: dict, kinds: tuple) -> list[dict]:
    """The sets this member's chat asked for that they said Yes to, one entry each, with where the space specification stands. What a
    member may no longer open is not listed."""
    said: dict[str, dict] = {}   # the space specification -> the note, when, and the parts
    for ev in hub.db.events.find({"action": chat_asks.WRITTEN, "data.by_chat_of": member["id"]}, sort=[("seq", 1)]):
        if ref := ev["data"].get("set"):
            said.setdefault(ref, {"note": ev["data"].get("why") or "", "at": ev["at"], "parts": []})["parts"].append(ev["subject"])
    out = []
    for ref, got in said.items():
        definitions, status = [], None
        for part in got["parts"]:
            kind, did = KIND_OF[part.partition("/")[0]], part.partition("/")[2]
            if not (rec := KINDS[kind]._record(hub, member, did)):
                continue
            here = _status({"status": RECORD_STANDS.get(rec.get(approved.STATUS), "proposed")})
            definitions.append({"kind": kind, "id": did, "version": int(rec["meta"]["versionId"]), "status": here})
            status = here if part == ref else status
        if status and {d["kind"] for d in definitions} & set(kinds):
            out.append({"set": ref, "definitions": definitions, "status": status, "note": got["note"],
                        "link": SET_PAGE.format(ref.partition("/")[2]), "created_at": str(got["at"])})
    return out


def _mine(hub, member: dict, a: dict) -> dict:
    kinds = (_kind(a),) if a.get("kind") else tuple(KINDS)
    out, sets = [], set()
    for kind in kinds:
        for r in KINDS[kind].mine(hub, member):
            said = {"note": r.get("note") or "", "created_at": str(r.get("created_at") or "")}
            if tid := r.get("together"):
                if tid not in sets:
                    sets.add(tid)
                    out.append({"together": tid, **said})
                continue
            out.append({"kind": kind, "id": r["id"], "version": r["version"], "status": _status(r),
                        "note": said["note"], "link": link(kind, r["id"], r["version"]), "created_at": said["created_at"]})
    out += _sets_said_yes_to(hub, member, kinds)
    out.sort(key=lambda x: x["created_at"], reverse=True)
    out = [_set_entry(hub, x) if "together" in x else x for x in out[:50]]
    return {"proposals": out, "_text": f"{len(out)} proposal(s)"}


CALLS = {"setup_list": _list, "setup_read": _read, "setup_check": _check, "setup_mine": _mine}


def run(hub, member: dict, what: str, a: dict, seq: int | None = None) -> dict:
    if what == "setup_propose":
        return _propose(hub, member, a, seq)
    if what not in CALLS:
        raise Invalid(f"there is no setup tool {what!r}")
    return CALLS[what](hub, member, a)
