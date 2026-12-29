"""Whether a member may do something, and why: the one function that answers (#682). Mixed into Hub.

``Hub.may(member, action, what)`` is asked about one record (the record, or its ``Type/id``), or about a type. Its answer is true or
false, and says what was asked to reach it, in order (``Answer.steps``). An action is one of :data:`ACTIONS`.

* **About a record,** it asks everything there is to ask of who may do it: the lists that hold for that record, that the member
  changes records by hand, and that the record is in their reach (``nova/reach.py``).
  ``Hub.listed`` is the same without reach, for the two places that must not mix them: a refusal whose words name who is on the
  list (reach is refused in words of its own), and who is named as having written something (they did, also once they are out of
  the space it is in).
* **About a type,** it says whether there is anywhere they may do it: what a page asks before it offers New, a tool before it is
  listed, a search before it looks. ``may_read``, ``may_write``, ``may_create``, ``may_move`` and ``may_delete`` are that question.
  Never the answer about a record that is there: ask about the record (``tests/test_permissions_audit.py`` fails the build where
  code doesn't). ``at`` names the place a new record would be kept, and then it is asked of that place.

Which lists hold for a record is said in one place, :meth:`PermissionsMixin.lists_for`.

It says who may, and nothing of whether it can be done now: a locked state, a closed period, a package that holds the record and the
rest are asked where the record is written. Nor does it say what a person asked to have withheld of their file
(``nova/restrictions.py``): that hides what a record says from someone who may open it, and ``Hub.kept_from`` asks both.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from . import permission_lines, schema
from .authz import SCHEME_RELATIONS

ACTIONS = ("view", "create", "edit", "move", "comment", "delete")
LIST_OF = {"comment": "view"}        # an action with no list of its own, and the one it goes by: whoever may read a record may comment on it
READS = ("view", "comment")          # what changes nothing of the record: no agent is kept from it for having no direct writes

# what is asked, in the order it is asked
LIST = "list"                        # they are on the list for the action (``Hub.can``: active, by a group they are in)
BY_HAND = "by hand"                  # they change records by hand (``writes_directly``)
KEPT = "kept by Nova"                # it is no record that Nova keeps itself (``Hub.kept_record_refusal``: a member's, a definition's)
MADE_BY_HAND = "made by hand"        # its type is not one that only a workflow makes
OWN_RULE = "a view's own rule"       # a view is changed by who may edit the space it belongs to (``view_records.view_change_refusal``)
REACH = "reach"                      # the record, or the place, is in their reach


@dataclass(frozen=True)
class Step:
    """One thing that was asked: which (``rule``), whether it held, and what it was asked of (``of``: for the list, what the list is
    on; for reach, what the thing the record falls under is called, "space", never which one)."""
    rule: str
    ok: bool
    of: str = ""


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

    def listed(self, member: dict, action: str, what, *, at=None, by_hand: bool = True) -> bool:
        """Whether the lists that hold for ``what`` let the member take ``action``, whether or not they reach it (the module says when
        to ask this and not :meth:`may`)."""
        rtype, rec = about(what)
        return all(s.ok for s in self._by_list(member, action, rtype, rec if rec is not None else at, by_hand))

    def those(self, member: dict, action: str, recs: list[dict], *, reach=None) -> set[str]:
        """Those of ``recs`` the member may take ``action`` on, by ``Type/id``: :meth:`may` for a page of them, with the lists asked
        once for all the records the same ones hold for."""
        reach, asked, out = reach or self._reach_now(member), {}, set()
        for rec in recs:
            t = rec["resourceType"]
            key = (t, self.lists_for(t, rec), schema.ref_of(rec.get("space")) if t == self.view_type() else None)   # (a view goes by its space)
            if key not in asked:
                asked[key] = self.listed(member, action, rec)
            if asked[key] and not reach.keeps_from(rec):
                out.add(f"{t}/{rec['id']}")
        return out

    def _asked(self, member: dict, action: str, rtype: str, where, reach, by_hand: bool) -> Iterator[Step]:
        yield from self._by_list(member, action, rtype, where, by_hand)
        if where is not None:
            kept = (reach or self._reach_now(member)).keeps_from(where)
            yield Step(REACH, not kept, self._scope_label(about(where)[0]) if kept else "")

    def _by_list(self, member: dict, action: str, rtype: str, where, by_hand: bool) -> Iterator[Step]:
        """What is asked of the member and the lists: the same for every record of a type that the same lists hold for. A change to a
        view is asked of its own rule in place of them (``Hub.may_change_view``)."""
        if action not in ACTIONS:
            raise ValueError(f"{action!r} is not an action on records ({', '.join(ACTIONS)})")
        if action not in READS and rtype == self.view_type():
            yield Step(OWN_RULE, self.may_change_view(member, action, where))
        else:
            yield from self.type_lists(member, action, rtype, where, by_hand)

    def type_lists(self, member: dict, action: str, rtype: str, where=None, by_hand: bool = True) -> Iterator[Step]:
        """What the lists say, and what is asked beside them."""
        lists = self.lists_for(rtype, where)
        yield Step(LIST, self.can(member, SCHEME_RELATIONS[LIST_OF.get(action, action)], lists), lists)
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

    def lists_for(self, rtype: str, where=None) -> str:
        """What holds the lists of who may do what to a record of ``rtype`` kept ``where`` (the record, or the one a new one would be
        under; None: anywhere), as the lists name it (``nova/authz.py``). The one place that says so: the line of the standard permission
        specification that names its type (``nova/permission_lines.py``), wherever it is kept; for a type that is not named, nobody's."""
        rt = self.record_type_for_reading(rtype)
        return self._lists_of(rt) if rt is not None else f"scheme:{self.class_of(rtype)}"   # (which refuses a type that is not known)

    def _lists_of(self, rt) -> str:
        named = self._permission_lines()
        return f"scheme:{rt.data_class}" if named is None else permission_lines.line_for(named, rt)

    def _permission_lines(self) -> dict[str, str] | None:
        """``permission_lines.named``, worked out once until a definition or a list changes. None: a type goes by the scheme it names, before there
        is a specification, and while a definition or a list is being changed, whose end puts the specification in step."""
        return None if self.changing_definitions() else self._worked_out(("permission lines",), lambda: permission_lines.named(self))

    def lists_or_none(self, rtype: str) -> str | None:
        """The id of the lists that hold for the records of a type (:meth:`lists_for`), for what is asked of lists and not of a record; None for a
        type this organization does not know."""
        rt = self.record_type_for_reading(rtype)
        return self._lists_of(rt).partition(":")[2] if rt is not None else None

    def _makeable(self, rtype: str) -> list:
        """The types a new record of ``rtype`` would be: itself, or, for an abstract one, those under it."""
        rt = self._type(rtype)
        return [self.record_type(t) or rt for t in (self.concrete([rtype]) if rt.abstract else []) or [rtype]]

    # ------------------------------------------------------------------ of a type: whether there is anywhere they may
    def may_read(self, member: dict, rtype: str) -> bool:
        return bool(self.may(member, "view", rtype))

    def may_write(self, member: dict, rtype: str) -> bool:
        return bool(self.may(member, "edit", rtype))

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
        refusal is on the track. Reach is asked where the record is read, in words of its own."""
        rtype, rec = about(what)
        self.require(member, SCHEME_RELATIONS[LIST_OF.get(action, action)], self.lists_for(rtype, rec if rec is not None else at), words)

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
