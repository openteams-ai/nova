"""Whether a member may do something, and why: the one function that answers (#682). Mixed into Hub.

``Hub.may(member, action, what)`` is asked about one record (the record, or its ``Type/id``), or about a type. Its answer is true or
false, and says what was asked to reach it, in order (``Answer.steps``). An action is one of :data:`ACTIONS`.

* **About a record,** it asks everything there is to ask of who may do it: the lists that hold for that record, that the member
  changes records by hand, that the record is in their reach (``nova/reach.py``), and that they are on every limit that holds for it
  (``nova/limits.py``).
  ``Hub.listed`` is the same without reach, for the two places that must not mix them: a refusal whose words name who is on the
  list (reach is refused in words of its own), and who is named as having written something (they did, also once they are out of
  the space it is in).
* **About a type,** it says whether there is anywhere they may do it (by any specification a space follows, or by Standard): what a page
  asks before it offers New, a tool before it is listed, a search before it looks. ``may_read``, ``may_write``, ``may_create``, ``may_move`` and ``may_delete`` are that question.
  Never the answer about a record that is there: ask about the record (``tests/test_permissions_audit.py`` fails the build where
  code doesn't). ``at`` names the place a new record would be kept, and then it is asked of that place.

Which lists hold for a record is said in one place, :meth:`PermissionsMixin.lists_for`.

It says who may, and nothing of whether it can be done now: a locked state, a package that holds the record and the
rest are asked where the record is written. Nor does it say what a person asked to have withheld of their file
(``nova/restrictions.py``): that hides what a record says from someone who may open it, and ``Hub.kept_from`` asks both.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from . import acting, field_lines, field_schemes, limits, permission_lines, schema
from . import reach as reachmod
from .authz import LINE_RELATIONS, SCHEME_RELATIONS
from .permission_lines import relation_in

EVERYWHERE = "*"                     # in place of a record: it is not known which one, so every specification in use has to let them
ACTIONS = ("view", "create", "edit", "move", "comment", "delete", "limit")
READS = ("view", "comment")          # what changes nothing of the record: no agent is kept from it for having no direct writes
CHANGES = ("edit", "move", "delete", "limit")   # what a limit on changing the record is on
ALSO = {"limit": ("edit", "view")}   # whoever limits a record may change it and read it too

# what is asked, in the order it is asked
LIST = "list"                        # they are on the list for the action (``Hub.is_listed``: active, by a group they are in)
KEY = "the organization's key"       # in place of the list, which lets them not: they hold the key, and are here themselves (``nova/org_key.py``)
PERSON = "a person"                  # it is a person who asks, and no model for them: no agent and no automation limits a record
BY_HAND = "by hand"                  # they change records by hand (``writes_directly``)
KEPT = "kept by Nova"                # it is no record that Nova keeps itself (``Hub.kept_record_refusal``: a member's, a definition's)
MADE_BY_HAND = "made by hand"        # its type is not one that only a workflow makes
OWN_RULE = "a view's own rule"       # a view is changed, and limited, by who may edit the space it belongs to (``view_records.view_change_refusal``)
REACH = "reach"                      # the record, or the place, is in their reach
LIMIT = "limit"                      # they are on every limit on seeing at or above it (``nova/limits.py``)
CHANGE_LIMIT = "limit on changing"   # they are on its own limit on changing it, for what changes it


@dataclass(frozen=True)
class Step:
    """One thing that was asked: which (``rule``), whether it held, and what it was asked of (``of``: for the list, what the list is
    on, and so for the key; for reach, what the thing the record falls under is called, "space", never which one; for a limit, the record it is on, which
    may be one whoever is told may not open: ``Hub.limits_told`` says which may be named to them). ``why``: for reach that did not
    hold, by which rule (``Reach.kept_by``). ``act``: for the list, and the key, which act's it is."""
    rule: str
    ok: bool
    of: str = ""
    why: str = ""
    act: str = ""


@dataclass(frozen=True)
class Answer:
    """Whether they may, and what was asked. It is true when they may."""
    steps: tuple[Step, ...]

    def __bool__(self) -> bool:
        return all(s.ok for s in self.steps)

    @property
    def stopped(self) -> Step | None:
        """The first step that did not hold, or None: they may."""
        return next((s for s in self.steps if not s.ok), None)


def about(what) -> tuple[str, dict | str | None]:
    """The type a question is about, and the record, where it is about one."""
    if isinstance(what, dict):
        return what.get("resourceType") or "", what
    if not isinstance(what, str):
        return what.id, None   # a type itself (``schema.RecordType``)
    rtype, _, rid = what.partition("/")
    return rtype, what if rid else None


class PermissionsMixin:
    def may(self, member: dict, action: str, what, *, at=None, reach=None, by_hand: bool = True, every: bool = False) -> Answer:
        """Whether ``member`` may take ``action`` (:data:`ACTIONS`) on ``what``: a record, its ``Type/id``, or a type.

        ``at``: for a type, the record a new one would be kept under. ``reach``: the member's ``Hub.reach``, when the caller has it
        for the lot. ``by_hand``: False for what is done through work they were given (a workflow's step, an answer to a mention),
        which an agent may do without direct writes. ``every``: ask everything, also past the first that does not hold (to say why);
        else it stops there. A member's record says no to ``edit`` here: it is changed field by field, by rules of its own
        (``nova/people.py``) in place of a list."""
        rtype, rec = about(what)
        steps = []
        for step in self._asked(member, action, rtype, rec if rec is not None else at, reach, by_hand):
            steps.append(step)
            if not (step.ok or every):
                break
        return Answer(tuple(steps))

    def listed(self, member: dict, action: str, what, *, at=None, by_hand: bool = True, reach=None) -> bool:
        """Whether the lists that hold for ``what`` let the member take ``action``, whether or not they reach it (the module says when
        to ask this and not :meth:`may`). ``reach``: theirs, when the caller has it."""
        rtype, rec = about(what)
        return all(s.ok for s in self._by_list(member, action, rtype, rec if rec is not None else at, by_hand, reach))

    def those(self, member: dict, action: str, recs: list[dict], *, reach=None) -> set[str]:
        """Those of ``recs`` the member may take ``action`` on, by ``Type/id``: :meth:`may` for a page of them, with the lists asked
        once for all the records the same ones hold for."""
        reach, asked, out = reach or self._reach_now(member), {}, set()
        reach.ahead(recs)
        for rec in recs:
            t = rec["resourceType"]
            key = (t, self.lists_for(t, rec, reach), schema.ref_of(rec.get("space")) if t == self.view_type() else None,   # (a view goes by its space)
                   permission_lines.is_standard(rec))
            if key not in asked:
                asked[key] = all(s.ok for s in self._by_list(member, action, t, rec, True, reach))
            if asked[key] and not reach.keeps_from(rec) and not (action in CHANGES and reach.change_kept_from(rec)):
                out.add(f"{t}/{rec['id']}")
        return out

    def _asked(self, member: dict, action: str, rtype: str, where, reach, by_hand: bool) -> Iterator[Step]:
        reach = (reach or self._reach_now(member)) if where is not None else None
        yield from self._by_list(member, action, rtype, where, by_hand, reach)
        if where is None:
            return
        kept = reach.kept_by(where) or ""
        shut = kept if kept != LIMIT else ""
        yield Step(REACH, not shut, self._scope_label(about(where)[0]) if shut else "", shut)
        for ref, on in reach.limits_on(where):   # (each by itself, for whoever asks why: the first they are not on stops them)
            yield Step(LIMIT, on, ref)
        if action in CHANGES and (on := reach.on_change_limit(where)) is not None:
            yield Step(CHANGE_LIMIT, on, where if isinstance(where, str) else f"{where['resourceType']}/{where['id']}")

    def _by_list(self, member: dict, action: str, rtype: str, where, by_hand: bool, reach) -> Iterator[Step]:
        """What is asked of the member and the lists: the same for every record of a type that the same lists hold for. A change to a
        view is asked of its own rule in place of them (``Hub.may_change_view``)."""
        if action not in ACTIONS:
            raise ValueError(f"{action!r} is not an action on records ({', '.join(ACTIONS)})")
        every = [self.lists_for(rtype, where, reach)] if where is not None else self._lists_of_one(member, action, rtype)
        if action == "limit":
            for s in self.on_lists(member, action, rtype, every):
                yield Step(OWN_RULE, self.may_change_view(member, "edit", where), act=action) if s.rule == LIST and rtype == self.view_type() else s
        for act in ALSO.get(action, (action,)):
            if act not in READS and rtype == self.view_type():
                yield Step(OWN_RULE, self.may_change_view(member, act, where))
            else:
                yield from self.on_lists(member, act, rtype, every, by_hand)
                if act in ("edit", "move", "delete") and permission_lines.is_standard(where) \
                        and (act == "delete" or not permission_lines.written(self)):   # (what its type says of it is asked above)
                    yield Step(KEPT, False)

    def _lists_of_one(self, member: dict, action: str, rtype: str) -> list[str]:
        """``lists_anywhere``; for what more than one list has to let them (:data:`ALSO`), only those of one specification, as no record goes by the lists
        of two: of the first whose lists all do, or of the usual one."""
        every, asked = self.lists_anywhere(rtype), (action, *ALSO.get(action, ()))
        if len(asked) == 1:
            return every
        return [next((x for x in every if all(self.is_listed(member, relation_in(self, a, x, rtype), x) for a in asked)), every[0])]

    def on_lists(self, member: dict, action: str, rtype: str, every: list[str], by_hand: bool = True) -> Iterator[Step]:
        """Whether one of these lists (as the lists name themselves) lets them, or the organization's key does, and what is asked beside it."""
        lists = next((x for x in every if self.is_listed(member, relation_in(self, action, x, rtype), x)), None)
        by_view = action == "comment" and relation_in(self, action, lists or every[0], rtype) == LINE_RELATIONS["view"]
        by_key = lists is None and self.can(member, relation_in(self, action, every[0], rtype), every[0])
        yield Step(KEY if by_key else LIST, by_key or lists is not None, lists or every[0], act="view" if by_view else action)
        if action == "limit":
            yield Step(PERSON, member.get("kind") == "person" and not acting.is_model(member))
            yield Step(KEPT, not self.never_limited(self.record_type(rtype)))
            return
        if by_hand and action not in READS:
            yield Step(BY_HAND, self.writes_directly(member))
        if action == "edit":   # (a member's has fields people fill)
            yield Step(KEPT, not self._nova_writes(self.record_type(rtype)))
        if action in ("move", "delete"):
            yield Step(KEPT, not self.kept_record_refusal(self.record_type(rtype)))
        if action == "create":
            kinds = self._makeable(rtype)
            yield Step(KEPT, any(not self.kept_record_refusal(rt) for rt in kinds))
            yield Step(MADE_BY_HAND, any(not schema.made_only_by_workflow(rt) and not self.kept_record_refusal(rt) for rt in kinds))

    def lists_for(self, rtype: str, where=None, reach=None) -> str:
        """What holds the lists of who may do what to a record of ``rtype`` kept ``where`` (the record, its ``Type/id``, or the one a new
        one would be under; None: in no space), as the lists name it (``nova/authz.py``). The one place that says so: the line that names
        its type, in the permission specification its space follows (``nova/permission_lines.py``); a record in no space goes by the usual
        one, and a type that is not named by nobody's. ``reach``: a ``Hub.reach`` that has read where records are kept."""
        rt = self.record_type_for_reading(rtype)
        if rt is None:
            return f"scheme:{self.class_of(rtype)}"   # (which refuses a type that is not known)
        return self.lists_in(rt, permission_lines.usual_for(self, rt.id) if where is None else (reach or reachmod.Reach(self, None)).follows(where))

    def lists_in(self, rt, ref: str) -> str:
        """The lists that the permission specification ``ref`` gives the records of the type ``rt``."""
        if ref != permission_lines.STANDARD:
            return permission_lines.line_for(permission_lines.others(self).get(ref, {}), rt)
        named = self._permission_lines()
        return f"scheme:{rt.data_class}" if named is None else permission_lines.line_for(named, rt)

    def lists_anywhere(self, rtype: str) -> list[str]:
        """The lists of every permission specification that something here follows, for the type: those of records in no space first."""
        rt = self.record_type_for_reading(rtype)
        if rt is None:
            return [self.lists_for(rtype)]
        others = sorted(set(permission_lines.elsewhere(self).values()))
        others = others if others and rt.id in permission_lines.held(self) else []
        return list(dict.fromkeys(self.lists_in(rt, x) for x in (permission_lines.usual_for(self, rt.id), *others)))

    def _permission_lines(self) -> dict[str, str] | None:
        """``permission_lines.named``, worked out once until a definition or a list changes. None: a type goes by the scheme it names, before there
        is a specification, and, while Nova keeps it in step, during a change to a definition or a list, whose end puts it in step."""
        return None if self.changing_definitions() and not permission_lines.written(self) else self._worked_out(("permission lines",), lambda: permission_lines.named(self))

    def lists_or_none(self, rtype: str, where=None) -> str | None:
        """The id of the lists that hold for the records of a type (:meth:`lists_for`; those of one in no space when not told ``where``), for what is asked
        of lists and not of a record; None for a type this organization does not know."""
        return self.lists_for(rtype, where).partition(":")[2] if self.record_type_for_reading(rtype) is not None else None

    def context_class(self, rtype: str) -> str | None:
        """The access class a record of the type goes by where one is named: in a step's ``record:<class>``, and in a notice of what is
        withheld. Its scheme, where a line of Standard is what holds for it in no space; else the id of what does (:meth:`lists_or_none`)."""
        held = self.lists_or_none(rtype)
        if held is None or held == permission_lines.NOBODY.partition(":")[2] \
                or permission_lines.usual_for(self, self.record_type_for_reading(rtype).id) != permission_lines.STANDARD:
            return held
        return self.class_of(rtype)

    # ------------------------------------------------------------------ of an access class: words that were taken from a record
    def reads_class(self, member: dict, cls: str, where=None, reach=None, *, under: str | None = None) -> bool:
        """Whether the member may read words kept in the access class ``cls`` that were taken from the record ``where``, or from what is
        kept with it: what a step of the work on it read, a message about it (:meth:`class_lists`)."""
        if cls.startswith(field_lines.PREFIX):
            return field_lines.reads_class(self, member, cls, where, reach, under)
        if moved := field_schemes.classes(self, cls):   # (a list whose fields a specification says: who is on it is asked there)
            return all(field_lines.reads_class(self, member, c, where, reach, under) for c in moved)
        return all(self.can(member, SCHEME_RELATIONS["view"], x) for x in self.class_lists(cls, where, reach, under=under))

    def reads_given(self, member: dict, cls: str, of) -> bool:
        """:meth:`reads_class`, for what a step was given: ``of``, the step or its workflow, says where the record of the run is kept
        (``Hub.workflow_of``). Read by itself, for no run, it does not, and then every specification in use has to let them."""
        return self.reads_class(member, cls, under=of.under or EVERYWHERE)

    def class_lists(self, cls: str, where=None, reach=None, *, under: str | None = None) -> list[str]:
        """The lists that hold for such words, each of which has to let their reader: those of every type whose records are of the class (or
        had it when Standard was made from it), as it is not known which of them the words came from; and the class's own, where a field
        is kept in it (a specification names types, no fields) or no type is. While Nova keeps Standard in step with the schemes, by Standard
        that is the class's own. ``where`` None: from no record; ``under``: the specification itself, or, for :data:`EVERYWHERE`, each in
        use: it is not known from which record.

        A specification says nothing of a type that its spaces do not hold, and what no line names is nobody's. Where it is known under which
        specification the words were, such a type counts only while a record of it stands there (:meth:`_kinds_there`): else none of them came
        from one, and a space for some of the class's types would have closed every step that reads the class. Where none of them is
        named or stands there, it is nobody's still."""
        known = bool(under) or where is not None
        usual, standard = permission_lines.usual(self), permission_lines.STANDARD
        under = under or (usual if where is None else (reach or reachmod.Reach(self, None)).follows(where))
        refs = {usual, *permission_lines.elsewhere(self).values()} if under == EVERYWHERE else {under}
        own, written = f"scheme:{self.renamed_scheme(cls)}", permission_lines.written(self)
        if refs == {standard} and not written:
            return [own]
        types, fields, made = self._worked_out(("classes in use",), self._classes_in_use)
        mine = list({rt.id: rt for rt in (*types.get(cls, []), *made.get(self.renamed_scheme(cls), []))}.values())
        spaced = permission_lines.held(self)
        out = []
        for ref in sorted(refs):
            said = {rt.id: self.lists_in(rt, ref if rt.id in spaced else standard) for rt in mine}
            unnamed = [t for t, x in said.items() if x == permission_lines.NOBODY and t in spaced] if known else []
            absent = set(unnamed) - self._kinds_there(unnamed, ref) if unnamed else set()
            if under != EVERYWHERE and absent >= said.keys() & spaced:
                absent = set()
            out += [x for t, x in said.items() if t not in absent]
        if mine and not out:
            out = [permission_lines.NOBODY]
        return list(dict.fromkeys([*out, *([own] if cls in fields or not mine or standard in refs and not written else [])]))

    def _kinds_there(self, types: list[str], ref: str) -> set[str]:
        """Of ``types``, those with a record in a space that follows the permission specification ``ref`` (or in none, where that is the one
        such records go by); a deleted record is one too, and one of a type that spaces hold whose place is not written down
        counts for each. A type is asked about once in a request, however many specifications there are."""
        reach, out = None, set()
        for t in types:
            if (at := self._title_memo_get(f"kinds there:{t}")) is None:
                reach = reach or reachmod.Reach(self, None)
                scopes = self.db.records.distinct("scope", {"type": t})
                if other := [s for s in scopes if s and s.partition("/")[0] not in permission_lines.space_types(self) and s not in reach._homes]:
                    reach._find_homes(other)
                unsaid = self.db.records.find_one({"type": t, "scope": {"$exists": False}}, fields=["_id"]) is not None
                at = frozenset({*(reach._followed(s) for s in scopes), *([EVERYWHERE if t in reach.plan.scoped else reach._followed(None)] if unsaid else [])})
                self._title_memo_put(f"kinds there:{t}", at)
            if ref in at or EVERYWHERE in at:
                out.add(t)
        return out

    def _classes_in_use(self) -> tuple[dict, set, dict]:
        """The types of each class, the classes that fields are kept in, and the types that each version of Standard had in the lines made from one."""
        known = self.record_types_for_reading()
        types: dict[str, list] = {}
        for rt in known.values():
            if rt.data_class and not rt.abstract:
                types.setdefault(rt.data_class, []).append(rt)
        made: dict[str, list] = {}
        tid, _, rid = permission_lines.STANDARD.partition("/")
        for row in self.db.record_versions.find({"type": tid, "id": rid}, fields=["data"]):
            for line in row["data"].get("lines") or []:
                if line.get("from"):
                    made.setdefault(line["from"], []).extend(known[t] for t in line["types"] if t in known)
        return types, {f["data_class"] for rt in known.values() for f in rt.classed_fields}, made

    def closed_type(self, member: dict, rtype: str) -> bool:
        """Whether the member may read records of the type nowhere. False for a type this organization does not know."""
        return self.record_type_for_reading(rtype) is not None and not self.may_read(member, rtype)

    def closed_record(self, member: dict, ref: str, reach=None) -> bool:
        """Whether the View list that holds for the record ``ref`` (of the permission specification its space follows, ``standard`` as any
        other) is one the member is not on. ``closed_type`` is of every record of the type. False for a type this organization does not know."""
        rtype = ref.partition("/")[0]
        return self.record_type_for_reading(rtype) is not None and not self.may_everywhere(member, "view", rtype) \
            and not self.listed(member, "view", ref, reach=reach)

    def _makeable(self, rtype: str) -> list:
        """The types a new record of ``rtype`` would be: itself, or, for an abstract one, those under it."""
        rt = self._type(rtype)
        return [self.record_type(t) or rt for t in (self.concrete([rtype]) if rt.abstract else []) or [rtype]]

    # ------------------------------------------------------------------ of a type: whether there is anywhere they may
    def may_read(self, member: dict, rtype: str) -> bool:
        return bool(self.may(member, "view", rtype))

    def may_write(self, member: dict, rtype: str) -> bool:
        return bool(self.may(member, "edit", rtype))

    def may_everywhere(self, member: dict, action: str, rtype: str) -> bool:
        """Whether every specification in use lets them (``lists_anywhere``), and not one of them, and no record has a limit on changing it
        (when that is what is asked): a record of the type need not be looked at. A view always is: who changes it goes by the space it is of
        (``Hub.may_change_view``)."""
        return rtype != self.view_type() and bool(self.may(member, action, rtype)) and all(
            self.can(member, relation_in(self, action, x, rtype), x) for x in self.lists_anywhere(rtype)) \
            and not (action in CHANGES and limits.in_use(self, limits.CHANGE))

    def may_create(self, member: dict, rtype: str, at=None) -> bool:
        """Whether the member may make a record of the type by hand, so a page offers New for it and MCP a create
        tool, and ``create_record`` takes it: they are on its Create list, with or without Edit, and it (or, for an abstract type,
        one of the types under it) is not one only a workflow makes (``schema.made_only_by_workflow``: its check refuses every record
        a person could give). ``at``: under this record."""
        return bool(self.may(member, "create", rtype, at=at))

    def may_move(self, member: dict, rtype: str) -> bool:
        """Whether the member may move records of the type between states by hand: the scheme's Move list. Never a member's
        record: it has no states. Nor a definition's: its versions move it."""
        return bool(self.may(member, "move", rtype))

    def may_delete(self, member: dict, rtype: str) -> bool:
        """Whether the member may delete records of the type (``delete_record``; a move into a ``gone`` state is one): the
        Delete list. Never a member's or a definition's record: it stays, whatever became of the account or the definition."""
        return bool(self.may(member, "delete", rtype))

    # ------------------------------------------------------------------ what a write asks
    @staticmethod
    def writes_directly(member: dict) -> bool:
        """Whether the member may change records by hand (a page, the API, a tool), given the write grant. People and
        services may. An agent may only if its approved profile says so (``direct_writes``, off unless a second
        policy owner approved it): what bounds an agent (its skills, its highest risk, the sponsor's hold, who else
        must check its work) is checked on the work it is given, so a write outside any work would have none of it.
        An agent's answer to a step is written by the workflow."""
        return member.get("kind") != "agent" or bool((member.get("profile") or {}).get("direct_writes"))

    def require_listed(self, member: dict, action: str, what, words: str, *, at=None) -> None:
        """They are on the list for ``action`` that holds for ``what`` (as :meth:`may` has it), or Denied, naming who is, and the
        refusal is on the track. Reach is asked where the record is read, in words of its own; but who is on the lists of a space they
        are not in, or that does not let them see it, is not said: that is refused as reach is."""
        rtype, rec = about(what)
        where = rec if rec is not None else at
        every = [self.lists_for(rtype, where)] if where is not None else self.lists_anywhere(rtype)
        if any(self.is_listed(member, relation_in(self, action, x, rtype), x) for x in every):
            return
        lists, usual = every[0], self.lists_for(rtype)
        if lists != usual and self.closed_type(member, rtype):
            lists = usual   # (they read no record of the type anywhere: refused as for any of them)
        elif lists != usual and self.reach(member).keeps_from(where):
            ref = where if isinstance(where, str) else f"{where['resourceType']}/{where.get('id') or ''}"
            self._deny_reach(member, ref, rtype, next(iter(reachmod.plan_of(self).falls.get(rtype) or ()), ""), words)
        self.require(member, relation_in(self, action, lists, rtype), lists, words)

    def require_writer(self, member: dict, what, words: str, *, run_id: str | None = None, action: str = "edit", at=None) -> None:
        """They may change ``what`` (a record, its ``Type/id`` or a type, as :meth:`may` has it), by the list for ``action`` (Create, for
        a new one, which ``at`` is or is kept under; Move, for a move of the record between states) and, for a write outside any run,
        :meth:`writes_directly`. Else Denied, and the refusal is on the track. Reach is asked where the record is read, in words of its own."""
        from .hub import Denied
        self.require_listed(member, action, what, words, at=at)
        if run_id is None and not self.writes_directly(member):
            rtype, rec = about(what)
            lists = self.lists_for(rtype, rec if rec is not None else at)
            self.db.surviving(lambda: self.track.append(member, "access.denied", lists, data={
                "relation": SCHEME_RELATIONS[action], "what": words, "why": "an agent without direct writes"}))
            raise Denied(f"{member['name']} may not {words}: an agent changes records through the work it is given, "
                         f"not directly (its profile does not allow direct writes)")
