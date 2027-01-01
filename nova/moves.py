"""Moving a record on its own page: a lifecycle transition that checks what it needs, does the step it is for, and the
record's history in words.

A record type's lifecycle transitions say what a move needs (``asks``, ``requires``, ``sign``; see schema.py). One
call makes any move (``Hub.move_record``): whoever may make it, with the values its screen asked for and, for a signed
move, the mover's signature, written with the state in one transaction. While the type's workflow walks the record, the
open person's step of that run decides who may make the moves it governs (its role, and whoever holds it), and a
person's task on a state with one way out is done by that move: its form takes the transition's ``asks`` by field
name, so making the move is doing the task, and finishing the task on its item makes the same move through the same
transition.
``Hub.transition_screen`` lists the moves a member may make now and why the others are not theirs to make;
``Hub.record_timeline`` tells the record's history in words, oldest first.
"""
from __future__ import annotations

import re

from . import agent_writes, acting, approved
from . import setup_flow
from .drawings import DRAWING_TYPE
from . import expr, gates, notices, permission_lines, schema, specifications, state_moves, visibility
from . import fields as fieldmod
from .elsewhere import Elsewhere, why_of
from .journey import _Journey
from .states import ARRIVE
from .store import ASC, DESC, RUNS_NEWEST, utcnow


class MovesMixin:
    # ------------------------------------------------------------------ the open step and who may move
    def open_step(self, rt, ref: str):
        """The open person's step (a task or a decision) of the run of the type's own workflow walking ``ref``:
        (run, workflow, step, item), or None."""
        rt = self.type_at(rt, ref)  # with the workflow it follows
        owner = (rt.workflow or {}).get("id")
        if not owner:
            return None
        for run in self.db.runs.find({"workflow_id": owner, "record": ref, "status": "running"}):
            try:
                wf = self.workflow_of(run)[0]
            except Exception:  # noqa: BLE001 - a run whose workflow cannot be read holds no step
                continue
            for s in wf.steps:
                if s.kind not in ("task", "gate") or s.for_each \
                        or (run["steps"].get(s.id) or {}).get("state") != "active":
                    continue
                item = self.db.items.find_one({"run_id": run["id"], "step_id": s.id, "kind": {"$ne": "notice"},
                                               "status": {"$in": ["open", "claimed"]}})
                if item:
                    return run, wf, s, item
        return None

    @staticmethod
    def step_makes_move(step, to: str) -> bool:
        """A person's step is done by the move its ``state`` names: the transition is the step."""
        return step is not None and step.kind == "task" and bool(step.state) and step.state == to

    def _holder_name(self, item: dict) -> str | None:
        who = item.get("claimed_by") if item.get("status") == "claimed" else item.get("assignee")
        if not who:
            return None
        row = self.db.members.get(who) or {}
        return row.get("name") or "someone else"

    def goes_by_setup_into_force(self, tid: str) -> bool:
        """Whether the signature that puts a record of the type into force goes by Setup's workflow: a specification and a drawing."""
        return tid == DRAWING_TYPE or tid in self.specification_types()

    def keep_signing_rule(self, tid: str, ref: str) -> None:
        """When such a record is sent: whether a second person approves it, as Setup's workflow says now, for each state it may wait
        in, so that it stays as it was sent."""
        if tid in self.specification_types():
            rules = self.rules_by_state()
        else:   # a drawing waits in its own state for review, whatever states Setup's workflow has
            move = self.setup_flow().move(approved.REVIEW, approved.IN_FORCE)
            rules = {approved.REVIEW: list(setup_flow.rule(move)) if move else self.use_again_rule()}
        self.db.set_setting(f"sent_rule:{ref}", rules)

    def signing_rule(self, ref: str) -> tuple[bool, bool]:
        """``(a second person is asked, the organization's owner may approve alone)`` of the signature that puts the record into force:
        of a specification or a drawing, what it was sent under; of anything else a power signs, and of one that keeps nothing, both."""
        tid, _, rid = ref.partition("/")
        if not self.goes_by_setup_into_force(tid):
            return True, True
        kept = self.db.get_setting(f"sent_rule:{ref}") or {}
        rec = self.records.read(tid, rid) or {}
        return tuple(kept.get(rec.get(approved.STATUS), (True, True)))

    # ------------------------------------------------------------------ taking one out of force
    def retires(self, tid: str, t: dict) -> bool:
        """Whether ``t`` is the Retire move of a specification or a drawing, which goes by Setup's Retire move."""
        return t.get("to") == approved.RETIRED and self.goes_by_setup_into_force(tid)

    def retire_ask(self, ref: str) -> dict | None:
        """What was asked of the record and not yet agreed: ``{"by", "at", "reason", "rule"}``."""
        return self.db.get_setting(f"retire_ask:{ref}")

    def retire_rule_of(self, ref: str) -> list[bool]:
        """``[a second person is asked, the owner may approve alone]`` of retiring it now: what Setup's workflow says, and never less than
        what an ask that waits was made under."""
        ask = self.retire_ask(ref)
        return setup_flow.strictest([self.retire_rule(), *([ask["rule"]] if ask else [])])

    def retires_now(self, actor: dict, ref: str) -> bool:
        """Whether the Retire move by ``actor`` takes it out of force now (else it asks for that): a policy owner, where no second person
        is asked, or a second person to whoever asked. Never a model acting for one: it may ask, and a person takes it out."""
        if actor.get("kind") != "person" or acting.is_model(actor) or not self.is_policy_owner(actor):
            return False
        if not self.retire_rule_of(ref)[0]:
            return True
        ask = self.retire_ask(ref)
        return bool(ask) and not self.no_second_person(actor["id"], ask["by"])

    def retire_refusal(self, actor: dict, ref: str) -> str | None:
        """Why ``actor`` may not make the Retire move now, where it was asked for already, or None."""
        ask = self.retire_ask(ref)
        if not ask or self.retires_now(actor, ref):
            return None
        who = (self.db.members.get(ask["by"]) or {}).get("name") or "someone"
        if not self.is_policy_owner(actor):
            return f"{who} asked to retire it already: a policy owner agrees to it"
        if ask["by"] == actor["id"]:
            return "you asked to retire it: another policy owner agrees to it"
        return self.held_words(actor["id"], ask["by"]) or f"{who} asked to retire it: another policy owner agrees to it"

    def _ask_to_retire(self, actor: dict, rt, ref: str, reason: str) -> None:
        if rt.id in specifications.KINDS and (why := specifications.in_use_words(self, ref, actor)):   # nobody asks for what can't happen
            from .hub import Invalid
            raise Invalid(why, [why])
        self.db.set_setting(f"retire_ask:{ref}", {"by": actor["id"], "at": utcnow(), "reason": reason, "rule": list(self.retire_rule())})
        seq = self.track.append(actor, "record.retirement_asked", ref, data={"comment": reason, "version": self.record_version(ref)})
        label = schema.mid_sentence(rt.label)
        self._tell_approvers(actor, seq, set(), notices.when([f"{rt.label} to retire: ", notices.named(ref)], f"Something to retire: {notices.RECORD}", opens=[ref]),
                             [notices.who(actor), " asked to retire ", notices.when(schema.with_article(label), notices.RECORD, opens=[ref]),
                              ". It stays in force until a second policy owner agrees."], f"/records/{ref}/move?to={approved.RETIRED}", waits=f"retire:{ref}")

    def withdraw_retire_ask(self, actor: dict, ref: str) -> None:
        """Whoever asked, or a policy owner, takes the ask back."""
        from .hub import Invalid
        ask = self.retire_ask(ref)
        self.require_listed(actor, "view", ref, f"read {self.records_words(ref.partition('/')[0])}")
        if not ask:
            raise Invalid("nobody has asked to retire it")
        if actor["id"] != ask["by"]:
            self.require(actor, "policy_owner", "organization:main", "withdraw an ask to retire")
        with self.db:
            self.db.del_setting(f"retire_ask:{ref}")
            self._settle_approval(f"retire:{ref}")
            self.track.append(actor, "record.retirement_withdrawn", ref, data={"version": self.record_version(ref)})

    def power_refusal(self, actor: dict, sig: dict | None, ref: str) -> str | None:
        """Why ``actor`` may not give a signature that is a power's (a signature's ``power``: a policy owner's), in words, or None.
        It puts the record into force as an approval does a definition, by the same rules: a policy owner, and, where a second person
        is asked (``signing_rule``), never whoever wrote or changed what it says, nor anyone who could act as them
        (``approval_refusal``)."""
        if not (sig or {}).get("power"):
            return None
        if not self.is_policy_owner(actor):
            return f"it is signed by {self.policy_owners_words()}"
        if not self.signing_rule(ref)[0]:
            return None
        wrote = self.revision_authors(ref)
        return ("whoever wrote or changed it does not also approve it" if actor["id"] in wrote else
                next((w for w in (self.approval_refusal(actor, {"author": a}) for a in sorted(wrote)) if w), None))

    def approve_record(self, actor: dict, ref: str, to: str, comment: str = "", seen: str | None = None, alone: str = "") -> dict:
        """Make the move that a power signs (a signature's ``power``), which puts the record into force: an approval, as a
        definition's is, and so the one move the organization's owner may make ``alone``, with a reason, where only the rule of
        two people keeps it from them. ``seen``: the ``record_digest`` of what they read."""
        from .hub import Invalid
        rec = self.read_record(actor, ref, raw=True)
        rt = self.type_for(self._type(ref.partition("/")[0]), rec)
        t = rt.transition(rt.state_of(rec), to) if rt.lifecycle else None
        if t is not None and self.retires(rt.id, t):
            why, ask = self.retire_refusal(actor, ref), self.retire_ask(ref) or {}
            sole = self._alone_data(actor, alone, bool(why) and self.retire_rule_of(ref)[1]) if self.is_policy_owner(actor) else {}
            return self._move_record(actor, ref, to, None, None, comment=comment or ask.get("reason"), _sole=sole)
        t = next((t for t in self.power_moves(rt, rt.state_of(rec)) if t["to"] == to), None) if rt.lifecycle else None
        if t is None:
            raise Invalid(f"{schema.with_article(schema.mid_sentence(rt.label))} is not approved to {schema.mid_sentence(rt.state_label(to))} from where it is")
        why = self.power_refusal(actor, rt.signature(t["sign"]), ref)
        sole = self._alone_data(actor, alone, bool(why) and self.signing_rule(ref)[1]) if self.is_policy_owner(actor) else {}
        return self._move_record(actor, ref, to, None, {"meaning": t["sign"], "comment": comment, "seen": seen}, comment=comment if t["comment"] or self.asks_why(rt, t, rt.state_of(rec)) else None, _sole=sole)

    def power_moves(self, rt, state: str | None) -> list[dict]:
        """The moves out of ``state`` that a power signs: a record there waits for that approval."""
        return [t for t in (rt.lifecycle or {}).get("transition", []) if t.get("sign") and (rt.signature(t["sign"]) or {}).get("power")
                and schema.leaves(rt.lifecycle, t, state) and t["to"] != state] if any(g.get("power") for g in rt.signatures) else []

    def move_refusal(self, actor: dict, rt, ref: str, rec: dict, t: dict, opened=None, *, bare: bool = False,
                     _sole: bool = False) -> str | None:
        """Why ``actor`` may not make the move ``t`` of the record ``rec`` now, in words, or None. The transition's
        ``by``, a signature only a person gives, writing the record, the open step's role and its holder, and the
        workflow walking the record (``state_move_refusal``). ``bare``: a move's checks say only what does not hold,
        without the ``to move a job to done:`` that leads them (for a list that already names the move: the page's
        what may not be done, its dialog and strip), so no refusal reads as a chain of colons. ``_sole``: the organization's owner
        approves it alone (``approve_record``), so the rule of two people does not stop them."""
        rt = self.type_for(rt, rec)  # the moves of the workflow this record follows
        label, to = schema.mid_sentence(rt.label), t["to"]
        where = schema.mid_sentence(rt.state_label(to))
        if actor.get("status") != "active":
            return f"{actor.get('name') or 'this member'} is not active"
        pkg = self.package_of(rec, rt) if self.package_types() and not rt.package else None
        if pkg is not None and pkg.governs and actor.get("kind") != "automation" \
                and not (pkg.hold == "editable" and to in ((rt.lifecycle or {}).get("gone") or ())):   # put aside: a person's, while editable
            if to in ((rt.lifecycle or {}).get("gone") or ()) and pkg.hold in ("locked", "frozen"):   # a person's, once it is editable
                return self.package_lock_words(pkg, actor)
            if not self.package_told(pkg, actor):
                return f"it is moved by the workflow of {self.IN_A_PACKAGE}, not by a person"
            return (f"it is in {self._package_name(pkg, actor)}, which is {schema.mid_sentence(pkg.rt.state_label(pkg.state))}: that package's "
                    f"own workflow moves it, not a person")
        if t["by"] == "workflow":
            return f"Nova makes this move: {t.get('help') or f'only an automation moves it to {where}'}" if t.get("by_automation") else f"only its workflow moves it to {where}"
        if t.get("sign"):
            if actor.get("kind") != "person" or acting.is_model(actor):
                return f"moving it to {where} is signed {t['sign']!r}, and only a person signs (an agent never does)"
            kind = rt.signature(t["sign"])
            if kind is None and rt.signatures:   # never a pass: a signature its type does not carry has no roles to check
                return (f"moving it to {where} is signed {t['sign']!r}, which is not a signature "
                        f"{schema.a_an(label)} carries: it cannot be signed")
            if kind and kind["roles"] and not set(kind["roles"]) & set(actor.get("roles") or []) and not self.key_for(actor, kind["roles"]):
                return f"signing {t['sign']!r} needs the {self.role_name(kind['roles'])}"
            why = ((None if _sole and kind.get("power") and self.is_policy_owner(actor) else self.power_refusal(actor, kind, ref))
                   or self.not_by_refusal(kind.get("not_by"), actor, ref, rec)) if kind else None
            if why:
                return f"signing {t['sign']!r}: {why}"
        elif to in ((rt.lifecycle or {}).get("gone") or ()):
            # putting a record aside is deleting it: the Delete list's (and, below, the move's own ``only_by``), whether or not
            # who asks is on the Move list
            if not self.listed(actor, "delete", rec):
                return self._who_words("delete", self.lists_or_none(rt.id, rec), f"putting {schema.with_article(label)} aside")
        elif not self.listed(actor, "move", rec):
            return self._who_words("move", self.lists_or_none(rt.id, rec), f"moving {schema.with_article(label)}")
        if t.get("hand"):   # an edge taken by hand: its own list too, where the organization gives it one, and its condition
            wid = rt.workflow["id"]
            if self.exit_groups(wid, t["edge"]) and not self.may_take_exit(actor, wid, t["edge"]):
                return f"'{t['label']}' is for the {self.role_name(self.exit_groups(wid, t['edge']))}"
            if not self.way_offered(t, self.records.read(*ref.split("/", 1))):
                return f"'{t['label']}' is not offered now"
        why = (self.only_by_refusal(actor, rt, t, rec) or self.change_limit_refusal(actor, rec, f"move this {label}", reach=self._reach_now(actor))
               if actor.get("kind") != "automation" else None) or self.setup_record_refusal(actor, rt, ref, t) \
            or (self.retire_refusal(actor, ref) if not _sole and actor.get("kind") != "automation" and self.retires(rt.id, t) else None)
        if why:
            return why
        # a way out of its workflow with the same two ends: its gates are this move's too
        if any(wf is not None and gates.named_in(wf) for wf in (self._own_workflow(rt), opened[1] if opened else None)):
            no = self.move_gates(actor, rt, ref, self.records.read(*ref.split("/", 1)), rec, given=t["asks"], offer=True,
                                 signing=t.get("sign"))
            if no is not None:
                return no.words if bare else self.gate_words(rt, to, no)
        hidden, kept = visibility.hidden_keys(self, actor, rt.id, write=True, where=ref), self.move_kept(actor, rt, ref, t)
        locked = [rt.field(n)["label"] for n in t["asks"] if rt.field(n) and n in t["requires"]
                  and (rt.field(n)["path"].split(".")[0] in hidden
                       or kept(n) and self.move_requires_refusal(rt, {**t, "requires": [n]}, rec))]
        if locked:
            return f"it needs {', '.join(locked)}, which you may not fill in"
        opened = self.open_step(rt, ref) if opened is None else opened
        if opened and "*" not in t["from"]:
            run, wf, step, item = opened
            if to in step.moves and not self.step_makes_move(step, to) and acting.reads_as_model(actor):
                # ``moves`` are a person's by hand (a correction, stepping out): an agent doing the work makes only
                # the moves of its own edges, by its answer
                return f"moving it to {where} while '{step.title}' is open is a person's to do, by hand"
            # a move the step lets through that a signature by named roles makes is theirs, whoever holds the step
            # (a reviewer stopping work another holds); the step's own move stays its holder's
            signers = bool(t.get("sign") and (rt.signature(t["sign"]) or {}).get("roles")) \
                or (bool(t.get("only_by")) and to in ((rt.lifecycle or {}).get("gone") or ()))   # putting a record aside, by those its move names, is theirs whoever holds the step
            if to == step.state or (to in step.moves and not signers):
                holder = self._holder_name(item)
                held_by = item.get("claimed_by") if item.get("status") == "claimed" else item.get("assignee")
                if holder and held_by != actor.get("id"):
                    return f"'{step.title}' is assigned to {holder}"
                if not held_by and item.get("role") and not self.takes_move(actor, step, item, to):
                    return f"'{step.title}' is for the {self.role_name(self._move_groups(step, item, to))}"
                if self.step_makes_move(step, to):
                    ok, why = self.engine.eligibility(actor, item)
                    if not ok:
                        return why
        why = self._checks_now(actor, rt, ref, rec, t, bare=bare)
        if why:
            return why
        if rt.package:  # a package waits for the work open below it, and needs its signature before it settles
            why = self.package_move_refusal(actor, rt, ref, rec, to, signs=t.get("sign"))
            if why:
                return why
        return self.state_move_refusal(rt, ref, t, rec, None)

    @staticmethod
    def way_offered(t: dict, rec: dict) -> bool:
        """Whether the condition of an edge taken by hand (``when``) holds of the record as it is; a condition that cannot be asked
        offers nothing."""
        try:
            return not t.get("when") or bool(expr.holds(t["when"], {"record": rec}))
        except expr.ExprError:
            return False

    def takes_move(self, actor: dict, step, item: dict, to: str) -> bool:
        """Whether the actor holds what takes the open step's move to ``to``: the groups that take its exit, else (a move
        that is no exit's) those that take the work."""
        edge = step.on_edge if self.step_makes_move(step, to) else None
        if edge and self._is_work_role(step, item["role"]):
            return self.takes_exit(actor, step, item["role"], edge)
        return self.takes_work(actor, step, item["role"])

    def _move_groups(self, step, item: dict, to: str) -> list[str] | str:
        edge = step.on_edge if self.step_makes_move(step, to) else None
        if edge and self._is_work_role(step, item["role"]):
            return self.exit_takers(step.workflow, edge, under=step.under)
        return self.work_takers(step) if self._is_work_role(step, item["role"]) and self.work_takers(step) else item["role"]

    def _checks_now(self, actor: dict, rt, ref: str, rec: dict, t: dict, step=None, *, bare: bool = False) -> str | None:
        """Why the move's checks refuse it for the record as it is (``rec``: moved there), said before anyone tries,
        when nothing its screen asks for could make them hold; else None. ``step``: the person's step whose form
        makes the move: said as that form's dialog says it (``Engine.cant``: "Can't send it on: ...")."""
        asked = {f"record.{n}" for n in t["asks"]}
        # a check that is code may read any field: what the screen asks for might make it hold
        holds = lambda c: expr.holds(c.get("when"), schema.check_context(rt, rec, self.engine.now().date().isoformat()))  # noqa: E731
        if t.get("check") and not any(c.get("code") and asked and holds(c) for c in t["check"]) \
                and not any(p.split(".")[0:2] == q.split(".") for c in t["check"]
                            for src in (c.get("must"), c.get("when")) if src for p in expr.paths(src) for q in asked):
            moved = self.stamped(rt, t, schema.put(dict(rec), rt.lifecycle["path"], t["to"]), actor)  # made by them
            if step is not None and self.step_makes_move(step, t["to"]):
                why = self.move_check_refusal(rt, ref, t, moved, bare=True, member=actor)
                return self.engine.cant(step, why) if why else None
            return self.move_check_refusal(rt, ref, t, moved, bare=bare, member=actor)
        return None

    def edge_move_refusals(self, actor: dict, rt, ref: str, targets) -> dict[str, str]:
        """Why the move a workflow's edge makes of the record ``ref`` to each of ``targets`` (states) is refused by the
        record's own checks as it is now (a document with no file is not sent for review), in words: ``{state: why}``,
        only for those refused. It is the move the engine makes for the edge (``Engine._move_record``: the first of the
        type's moves to that state), and only its checks are asked: who may make it is the step's (the person is
        already doing it), and a refusal of a move made by hand, or one only the workflow makes, to the same state is
        no refusal of the edge. Nothing of the record is returned."""
        raw = self.records.read(*ref.split("/", 1)) if "/" in ref else None
        rt = self.type_for(rt, raw) if raw is not None else None
        lc = rt.lifecycle if rt is not None else None
        if not lc:
            return {}
        cur, out = schema.first(raw, lc["path"]), {}
        for to in targets:
            t = rt.transition(cur, to) if to and to != cur else None
            why = self._checks_now(actor, rt, ref, schema.put(dict(raw), lc["path"], to), t, bare=True) if t else None
            if why:
                out[to] = why
        return out

    def untold(self, member: dict, rec: dict, reach=None) -> str:
        """Why nothing ``rec`` (as it is kept) says is shown to ``member``, the state it is in among it, in words, or "": a restriction of
        its subject withholds it whole, or it is under a scope they are not in. (A state's field has no scheme of its own, so nothing
        less keeps a state from a reader of the type.) Whatever offers a record's moves asks it first: which ways lead on says where it
        is. ``reach``: the member's, when the caller asks of many."""
        gone = visibility.withheld(visibility.redact(self, member, rec, reach=reach)) or {}
        return gone["note"] if gone.get("whole") else ""

    def require_told(self, member: dict, rec: dict) -> None:
        """A move of a record withheld from ``member`` is refused for that, before anything about where it is. (One under a scope they are
        not in is refused where it is read or written, ``_require_reach``, and the track has that.)"""
        from .hub import Denied
        why = self.untold(member, rec)
        if why and not self.reach(member).keeps_from(rec):
            raise Denied(f"{member.get('name') or member.get('id')} may not move this {self._label_of(rec['resourceType'])}: {why[:1].lower()}{why[1:]}")

    def move_options(self, actor: dict, rt, ref: str, raw: dict, opened=None) -> list[dict]:
        """Each way out of where the record ``raw`` is now, as ``{"t", "why"}`` (``why``: in words, why ``actor`` may
        not make it now, else None), once per action: a move its workflow makes to one of several states along one
        edge is one, and so are the type's own move, in words no edge of its workflow has, and its workflow's edge to
        the same state, refused for the same reason; two edges are two actions, each in its own words, though they
        lead to the same state (a close, a close with a corrective action). A move only the workflow makes, while a
        person's step of it is open where the record is, is that step's to make: why ``actor`` may not do the step
        (each of ``Engine.bars``: the role, and what they did themselves), or else a check of the move that refuses
        it as the record is now; when nothing does, the step's own form makes it, and it is left out. Where ``abandoned`` sends it is no step's: cancelling its work
        makes that move. None while a package keeps it frozen (``_check_package_lock`` refuses every move). The record
        page's moves and a board's both read this."""
        rt = self.type_for(rt, raw)  # the moves of the workflow this record follows
        if self.deleted_mark(raw):
            return []   # deleted: it is restored first, and nothing of it moves until then
        lc = rt.lifecycle
        cur = rt.state_of(raw)
        pkg = self.package_of(raw, rt) if self.package_types() and not rt.package else None
        if pkg is not None and pkg.hold == "frozen":
            return []   # its package keeps it as it was (withdrawn): by no one moved, so no way on is offered at all
        opened = self.open_step(rt, ref) if opened is None else opened
        exits = [t for t in lc["transition"] if schema.leaves(lc, t, cur) and t["to"] != cur
                 and not t.get("entry")   # a workflow starting on the record again is no way on from here
                 and self.way_offered(t, raw)]
        out, seen = [], set()
        for t in exits:
            moved = schema.put(dict(raw), lc["path"], t["to"])
            if t["by"] != "workflow":
                out.append({"t": t, "why": self.move_refusal(actor, rt, ref, moved, t, opened, bare=True)})
                continue
            key = t.get("edge") or t["label"]
            if key in seen:
                continue
            seen.add(key)
            why = self._workflow_move_refusal(actor, rt, ref, moved, t, opened, cur)
            # the type's own move, in words no edge has, and its workflow's edge to the same state are one move,
            # refused once; two edges are two moves, though they lead to the same state
            if why and not any(o["t"]["by"] == "workflow" and not o["t"].get("edge") and o["t"]["to"] == t["to"]
                               and o["why"] == why for o in out):
                out.append({"t": t, "why": why})
        return out

    def _workflow_move_refusal(self, actor: dict, rt, ref: str, moved: dict, t: dict, opened, cur) -> str | None:
        """Why ``actor`` may not have a move only the workflow makes made (``move_options``), or None when the open
        step where the record is (theirs to do) makes it."""
        where = schema.mid_sentence(rt.state_label(t["to"]))
        if actor.get("status") != "active":
            return f"{actor.get('name') or 'this member'} is not active"
        if t.get("by_automation"):   # no step's and nobody's: an automation takes it, whatever is open
            return f"Nova makes this move: {t.get('help') or f'only an automation moves it to {where}'}"
        if t.get("abandon"):  # where ``abandoned`` sends it: cancelling its work makes this move, never a step
            return f"only its workflow moves it to {where}, if its work is cancelled"
        if not opened or opened[2].at_state != cur:
            return f"only its workflow moves it to {where}"
        run, wf, step, item = opened
        holder = self._holder_name(item)
        held_by = item.get("claimed_by") if item.get("status") == "claimed" else item.get("assignee")
        if holder and held_by != actor.get("id"):
            return f"'{step.title}' is assigned to {holder}"
        bars = self.engine.bars(actor, item)
        if bars:
            return "; ".join(bars)
        no = self.engine.ways_refused(actor, run, step).get(t.get("edge") if step.outcomes else "")
        if no is not None:
            return no.words
        return self._checks_now(actor, rt, ref, moved, t, step, bare=True)

    # ------------------------------------------------------------------ the move
    def move_assignments(self, ref: str, to: str, actor: dict | None = None, values: dict | None = None) -> list[dict]:
        """The people's work a move of the record to ``to`` sets going, each to be given to one person by whoever moves
        it (``Engine.assignable``): the work waiting in ``to`` in the record's own workflow and in the workflows of
        the runs walking it now, whose condition holds of the record as it would be there. With ``actor`` (who
        moves it) and ``values`` (what the move writes), only the people the work's ``not_by`` would let take it
        there are offered: the record as the move stamps it, the open step the move does done by ``actor``, and a
        run the move starts started by ``actor``.

        What the run has not made yet (the outputs of the move's own automations: a setting its edge reads, a check)
        is read as not there. Work whose condition reads it may go either way, so the same work written another way
        (same title and role, at ``to``, its condition reading it too) is asked in the same question: ``keys`` are
        both steps, the person chosen is given whichever one the move sets going, and only those both would let take
        it are offered."""
        rtype, _, rid = ref.partition("/")
        rt = self._type(rtype)
        rec = self.records.read(rtype, rid)
        rt = self.type_for(rt, rec) if rec else rt  # the moves of the workflow this record follows
        if not rt.lifecycle or not rec:
            return []
        runs = self.engine.runs(record=ref, limit=20, work=True)
        wids = [w for w in [self.record_workflow(rt), *(r["workflow_id"] for r in runs if r["status"] == "running")] if w]
        there = schema.put(dict(rec), rt.lifecycle["path"], to)
        t = rt.transition(schema.first(rec, rt.lifecycle["path"]), to)
        after = there
        for n, v in (values or {}).items():
            f = rt.field(n)
            if f and t and n in t["asks"]:
                after = schema.put(after, f["path"], v)
        after = self.stamped(rt, t, after, actor) if t and actor else after
        opened = self.open_step(rt, ref) if actor else None
        doing = opened[2].id if opened and self.step_makes_move(opened[2], to) else None
        out, seen = [], set()
        for wid in dict.fromkeys(wids):
            try:
                wf, row = self.workflow(wid)
            except Exception:  # noqa: BLE001 - a workflow not there (any more): nothing to ask about
                continue
            last = next((r for r in runs if r["workflow_id"] == wid), None)
            running = last if last and last["status"] == "running" else None
            made = {k for k, v in ((running or {}).get("steps") or {}).items()
                    if (v or {}).get("state") in ("done", "skipped", "failed")}
            unmade = {x.id for x in wf.steps if x.kind == "automation" and x.id not in made}
            stale = unmade if running else {x.id for x in wf.steps}  # an earlier run's outputs are not this one's
            ctx = {**{k: v for k, v in ((last or {}).get("ctx") or {}).items() if k not in stale}, "record": there}
            here = [x for x in wf.steps if x.at_state == to]
            unsure = {x.id for x in here if x.when and any(p.split(".")[0] in unmade for p in expr.paths(x.when))}
            # the run the work is set going in: the one walking the record, or the one the move starts (by its mover)
            walking = (running or {"id": "", "workflow_id": wid, "version": row["version"], "record": ref,
                                   "started_by": actor["id"], "steps": {}, "ctx": {}}) if actor else None
            how = {"run": walking, "mover": actor, "rec": after,
                   "doing": doing if opened and opened[0]["id"] == walking["id"] else None} if walking else \
                {"about": ref}
            for s in here:
                if s.when and not self.engine._holds_quietly(s.when, ctx):
                    continue
                n = self.engine.assignable(wf.id, wf.title, s, **how)
                if not n or n["key"] in seen:
                    continue
                if s.id in unsure:
                    n = _either_way(n, [self.engine.assignable(wf.id, wf.title, x, **how) for x in here
                                        if x is not s and x.id in unsure and (x.title, x.role) == (s.title, s.role)])
                    if n is None:
                        continue
                seen.update(n.get("keys") or [n["key"]])
                out.append(n)
        return out

    def move_record(self, actor: dict, ref: str, to: str, values: dict | None = None, signature=None, *,
                    comment: str | None = None, expected_version: str | None = None, assign: dict | None = None,
                    assign_required: bool = False, answer: dict | None = None, cause: int | None = None) -> dict:
        """``assign``: who does each piece of people's work the move sets going (``move_assignments``); with
        ``assign_required`` (a page's move) every one must be chosen. ``answer``: for a move that does the open step,
        what the person wrote for that step's own fields (``move_answers``), so one submit answers the task and moves
        the record. ``cause``: the track event that asked for it (an MCP call). Then ``_move_record``."""
        kept = self.records.read(*ref.split("/", 1)) if "/" in ref else None
        if kept:
            self._require_reach(actor, kept, f"move this {self._label_of(kept['resourceType'])}")
            self.require_told(actor, kept)
        picks = {}
        if assign is not None or assign_required:
            picks = self.engine.pick_problems(self.move_assignments(ref, to, actor, values), assign,
                                              required=assign_required)
        with self.engine.holding(picks), self.engine.answering(answer, ref):
            return self._move_record(actor, ref, to, values, signature, comment=comment,
                                     expected_version=expected_version, cause=cause)

    def move_fields(self, rt, t: dict, rec: dict) -> list[str]:
        """The fields the screen of the move ``t`` asks for now, of its ``asks``: those the type says to ask, and each it
        only requires (``fill``) while ``rec`` holds nothing there."""
        return [n for n in t["asks"] if n not in t.get("fill", ())
                or self.move_requires_refusal(rt, {**t, "requires": [n]}, rec)]

    def move_kept(self, actor: dict, rt, ref: str, t: dict):
        """Why whoever makes the move ``t`` by hand doesn't give a field it asks, as a function of the field's name (None: it is theirs to
        give). What the move itself asks is the mover's, by the Move list, where they may write the field; what a screen asks (``edits``:
        ``screens.row_asked``) is theirs only if they may edit the record (``Hub.asked_refusal``)."""
        edits = t.get("edits") or ()
        no = self.asked_refusal(actor, rt, ref, self.records.read(*ref.split("/", 1)) or {}) if edits and actor.get("kind") != "automation" else None

        def kept(n: str) -> str | None:
            f = rt.field(n)
            if f is None or not visibility.may_field(self, actor, rt, f, write=True, where=ref):
                return f"{actor.get('name') or actor['id']} may not change {f['label'] if f else n}"
            return no(f) if no and n in edits else None
        return kept

    def move_asks(self, actor: dict, rt, ref: str, rec: dict, t: dict, opened=None) -> bool:
        """Whether whoever makes the move ``t`` of the record ``rec`` by hand is asked for anything first: a field
        (``move_fields``), a comment, a signature, the fields or the warning of the step the move does, or who does the
        work it sets going; and why, for one that puts the record aside, which is deleting it. When not, a page makes it
        on the press or the drop, with no dialog: the record's page, a board and a list all ask this. What a move says
        before it is made (``confirm``) is no part of it: a page puts that as a question. What the move needs is checked
        as it is made, whatever a page showed. ``Engine.asks_first`` says the same of a workflow's edge."""
        kept = self.move_kept(actor, rt, ref, t)
        if any(not kept(n) for n in self.move_fields(rt, t, rec)) \
                or t["comment"] or t.get("sign") or t["to"] in rt.lifecycle["gone"] \
                or agent_writes.mark_of(rec) and rt.is_marked(t["to"], "in_force") or self.asks_why(rt, t, rt.state_of(rec)):
            return True
        opened = self.open_step(rt, ref) if opened is None else opened
        if opened and self.step_makes_move(opened[2], t["to"]) and (
                self.move_answers(actor, ref, t["to"], opened) or self.engine.warnings(actor, opened[0], opened[2])):
            return True
        return bool(self.move_assignments(ref, t["to"], actor))

    def move_answers(self, actor: dict, ref: str, to: str, opened=None) -> list[dict]:
        """The fields of the open step that a move to ``to`` does (``step_makes_move``), which the move itself does
        not ask: the task's own answer, asked in the move's dialog beside the picks for the next work, so the person
        answers and moves with one submit. Each is the field as the step's form shows it (``Engine.fields_for``),
        less ``outcome`` and what the move already asks. Empty when the move does no step or the step has no more."""
        rtype, _, rid = ref.partition("/")
        rt = self._type(rtype)
        raw = self.records.read(rtype, rid)
        rt = self.type_for(rt, raw) if raw else rt
        if not rt.lifecycle or not raw:
            return []
        opened = self.open_step(rt, ref) if opened is None else opened
        if not opened or not self.step_makes_move(opened[2], to):
            return []
        run, _, step, item = opened
        t = rt.transition(schema.first(raw, rt.lifecycle["path"]), to)
        asked = set((t or {}).get("asks") or [])
        return [f for f in self.engine.fields_for(step, run) if f["name"] != "outcome" and f["name"] not in asked
                and fieldmod.asked(f, "")]

    @staticmethod
    def needs_comment(rt, t: dict) -> bool:
        """Whether the move ``t``, made by hand, is refused without a comment: a workflow's edge taken by hand that says ``comment``.
        Not of one that puts the record aside, which asks why it is deleted, in words of its own (``_check_said_why``)."""
        return bool(t.get("hand") and t.get("comment") and t["to"] not in (rt.lifecycle.get("gone") or ()))

    def comment_refusal(self, rt, t: dict, said) -> str | None:
        """What is missing, when the move ``t`` needs a comment (``needs_comment``) and ``said`` says nothing."""
        return f"{t['label']} needs a comment: say why." if self.needs_comment(rt, t) and not str(said or "").strip() else None

    @permission_lines.counts_whole
    def _move_record(self, actor: dict, ref: str, to: str, values: dict | None = None, signature=None, *,
                     comment: str | None = None, expected_version: str | None = None, cause: int | None = None,
                     _sole: dict | None = None) -> dict:
        """Move the record to ``to`` through its lifecycle transition, writing ``values`` (the fields the move asks
        for) and the state in one transaction; refused, in words, unless ``actor`` may make that move now
        (``move_refusal``) and what it requires is filled in. ``signature``: for a transition with ``sign``, the
        mover's signature: its meaning (a string) or ``{"meaning", "comment", "seen"}`` (``seen``: the
        ``record_digest`` the mover read). A move that is what the open step of the record's own workflow is for
        (its ``state``) does that step, with the step's fields taken from the move's values. ``_sole``: what an approval the
        organization's owner makes alone carries (``approve_record``)."""
        from .hub import Conflict, Denied, Invalid, NotFound
        rtype, _, rid = ref.partition("/")
        rt = self._type(rtype)
        self.require_listed(actor, "view", ref, f"read {self.records_words(rtype)}")
        values = dict(values or {})
        with self.db:
            rec = self.records.read(rtype, rid)
            if not rec:
                raise NotFound(f"there is no {ref}")
            rt = self.type_for(rt, rec)  # the moves of the workflow this record follows
            if not rt.lifecycle:
                raise Invalid(f"{schema.with_article(schema.mid_sentence(rt.label))} has no states to move through")
            to = to.removeprefix(f"{(rec.get('meta') or {}).get('workflow')}/")  # a board's column names a workflow's own state by its key
            if "/" in to:
                raise Invalid(f"{schema.with_article(schema.mid_sentence(rt.label))} moves only along the states of its own workflow")
            old = rt.state_of(rec)
            t = rt.transition(old, to)
            if t is None or old == to or t.get("entry"):  # a workflow's entry is where a run puts it, not a person
                raise Invalid(f"{schema.with_article(schema.mid_sentence(rt.label))} does not move from "
                              f"{schema.mid_sentence(rt.state_label(old)) or 'nowhere'} "
                              f"to {schema.mid_sentence(rt.state_label(to))}")
            extra = [k for k in values if k not in t["asks"]]
            if extra:
                asked = ", ".join(rt.field(n)["label"] for n in t["asks"]) or "nothing"
                raise Invalid(f"moving it to {schema.mid_sentence(rt.state_label(to))} asks for {asked}, not "
                              + ", ".join(str(rt.field(k)["label"] if rt.field(k) else k) for k in extra))
            after = dict(self.put_in_setup(rt, rec))   # as it is written, so as it is signed
            for n, v in values.items():
                after = schema.put(after, rt.field(n)["path"], v)
            kept = self.move_kept(actor, rt, ref, t)
            if no := {rt.field(n)["label"]: why for n in t.get("edits") or () if n in values and (why := kept(n))
                      and schema.first(after, rt.field(n)["path"]) != schema.first(rec, rt.field(n)["path"])}:
                raise Denied(f"{', '.join(no)}: not yours to fill in here. {next(iter(no.values()))}")
            after = schema.put(after, rt.lifecycle["path"], to)
            for n, v in self.code_move_writes(rt, t, ref, after).items():  # what the move's code writes in its own write
                after = schema.put(after, rt.field(n)["path"], v)
            sig = signature if isinstance(signature, dict) else {"meaning": signature} if signature else None
            power = (rt.signature(t["sign"]) or {}).get("power") if t.get("sign") else None
            why = self.move_refusal(actor, rt, ref, after, t, _sole=bool(_sole))
            if why:
                self.track.append(actor, "access.denied", ref, data={"what": f"move to {to}", "why": why})
                raise Denied(why)
            said = comment or (sig or {}).get("comment") or (_sole or {}).get("alone_reason")
            if why := self.setup_comment_refusal(rt, t, said):
                raise Invalid(why)
            if actor.get("kind") != "automation" and (why := self.comment_refusal(rt, t, said)):   # (asked here too: a signed move may wait)
                raise Invalid(why)
            retiring = actor.get("kind") != "automation" and self.retires(rtype, t)
            if retiring and expected_version is not None and str(expected_version) != str((rec.get("meta") or {}).get("versionId", "")):
                retiring = False   # the write below refuses it
            if retiring and not _sole and not self.retires_now(actor, ref):
                self._ask_to_retire(actor, rt, ref, (comment or "").strip())
                return self.read_record(actor, ref)
            agreed = self.retire_ask(ref) if retiring else None
            if retiring and (agreed or _sole):   # a second person's agreement, or the owner's alone, is signed
                self.track.append(actor, "record.retirement_approved", ref,
                                  data={"asked_by": agreed["by"] if agreed else actor["id"], **(_sole or {})},
                                  signed={"retirement": ref, "version": self.record_version(ref), "meaning": "I retire it"})
            seq = at = None
            if t.get("sign"):
                if not sig or (sig.get("meaning") or t["sign"]) != t["sign"]:
                    raise Invalid(f"moving it to {schema.mid_sentence(rt.state_label(to))} is signed {t['sign']!r}: sign it "
                                  f"with that meaning")
                if sig.get("seen") is not None and sig["seen"] != self._record_digest(rec):
                    raise Invalid("the record changed since you read it: read it again, then sign what it says now")
                self.refuse_pins_behind(rt, rec, actor)
                at = self.engine.instant()  # the stamps the move writes are what the signature covers
                signed_rec = self.stamped(rt, t, {k: v for k, v in after.items() if v is not None}, actor, at)
                version = self.record_version(ref) + 1
                seq = self.track.append(actor, "record.signed", ref, data={"comment": sig.get("comment") or "", **({"version": version, **_sole} if _sole else {})},
                                        signed={"record": ref, "version": version,
                                                "record_sha256": self._record_digest(signed_rec),
                                                "meaning": self._alone_meaning(t["sign"]) if _sole else t["sign"], **({"power": power} if power else {}),
                                                **self._signed_extra(signed_rec)})
            elif sig:
                raise Invalid(f"moving it to {schema.mid_sentence(rt.state_label(to))} is not signed")
            opened = self.open_step(rt, ref) if actor.get("kind") != "automation" else None
            if opened and opened[2].held and self.step_makes_move(opened[2], to):   # the way's automations run first
                now = str((rec.get("meta") or {}).get("versionId", ""))
                if expected_version is not None and str(expected_version) != now:
                    raise Conflict(f"this record was changed while you were reading it (it is now version {now}). "
                                   + ("Nothing was signed: open it again, then sign what it says now" if seq else
                                      "Nothing was moved: open it again, then move it"))
                write = [[rt.lifecycle["path"], to], *[[rt.field(n)["path"], schema.first(after, rt.field(n)["path"])]
                                                       for n in {*values, *self.code_move_writes(rt, t, ref, after)}]]
                asked = {"by": actor["id"], "seq": seq, "version": self.record_version(ref) + 1, "write": write, "comment": comment,
                         "at": (at or self.engine.instant()).isoformat(), **({"sha": self._record_digest(signed_rec)} if seq else {})}
                self._hold_move(actor, rt, t, after, opened, asked, cause)
                return self.face_of(actor, self.records.read(rtype, rid))   # where the way's automations have left it
            going = None
            says_flows = rtype in (specifications.WORKFLOWS, specifications.RECORDS) \
                or rtype == specifications.SPACE and rt.field(state_moves.MOVES) is not None   # (not a type the organization changed)
            if says_flows:
                going = state_moves.of_line_change(self, actor, ref, after, old, to)
            # the first workflow or screen specification for its record specification is written into the spaces that have none (#785)
            takes = specifications.takes_on(self, ref, after) if to == approved.IN_FORCE and rtype in specifications.REPLACED else []
            out = self.update_record(actor, ref, after, _signature=seq, comment=comment or (said if self.needs_comment(rt, t) else None), cause=cause,
                                     expected_version=expected_version, _stamp_at=at if seq else None, _moved=True)
            if takes:
                specifications.take_on(self, actor, ref, takes)
            if says_flows and to == approved.DRAFT and out.get(state_moves.MOVES):
                out = self.update_record(actor, ref, {state_moves.MOVES: None}, comment="What was said of the records was said of the change before")
            if going:   # in the transaction that puts it in force: all of them, or it is not
                self._request_forgets()
                state_moves.move(self, actor, *going, lambda g: (g.type, g.key), {"specification": ref, "version": self.record_version(ref)},
                                 cause=seq)
            return out

    def _step_by_move(self, rt, ref: str, rec: dict, member: dict, t: dict, cause: int) -> bool:
        """The record moved to the state its open step makes (``state``): that move is the step, done by whoever
        moved it, with the step's fields taken from the record's fields the move asks for (by name). True if a step
        was done."""
        opened = self.open_step(rt, ref)
        if not opened or not self.step_makes_move(opened[2], t["to"]):
            return False
        names, answer = self._answer_by_move(rt, rec, t, opened)
        run, wf, step, item = opened
        run["steps"][step.id]["moved"] = True  # the record is where the step puts it: nothing more to move
        run["steps"][step.id]["moved_in"] = self.record_version(ref)  # the move's own write: not the mover's revision
        self.db.runs.set(run["id"], {"steps": run["steps"]})
        self.engine.complete(member, item["id"], answer)
        return True

    def _hold_move(self, member: dict, rt, t: dict, rec: dict, opened, asked: dict, cause) -> None:
        """A move of a task whose way has automations, signed or not: asking for it does the task now, and the run keeps the
        move (``asked``) to make once they have run (``Engine._make_asked_move``)."""
        _, answer = self._answer_by_move(rt, rec, t, opened)
        run, _, step, item = opened
        run["steps"][step.id]["held_move"] = asked
        self.db.runs.set(run["id"], {"steps": run["steps"]})
        self.engine.complete(member, item["id"], answer, cause=cause)

    def _answer_by_move(self, rt, rec: dict, t: dict, opened) -> tuple[set, dict]:
        """``(the names of the open step's fields, its answer)`` when the move ``t`` does it, ``rec`` being the record as moved."""
        run, wf, step, item = opened
        names = {f["name"] for f in self.engine.fields_for(step, run)}
        answer = {k: v for k, v in self.engine.answer_for(run).items() if k in names and k != "outcome"}  # what the dialog asked for the step
        for n in t["asks"]:
            f = rt.field(n)
            if n in names and f:
                v = schema.first(rec, f["path"])
                if v not in (None, "", [], {}):
                    answer[n] = v
        return names, answer

    def after_move(self, me: dict, run_id: str, sid: str) -> tuple[str, str, bool] | None:
        """Of the task ``sid`` that ``me`` has just done, whose record moves once the way's automations have run
        (``Step.held``): ``(the task's title, where the record is or goes, whether it is still to go there)``, in words they may
        read. None where there is nothing to say: the task is open again, an automation failed, or they may not read of it."""
        run = self.engine.run(run_id)
        ref = str(run.get("record") or "")
        if "/" not in ref or not self.may_read(me, ref):
            return None
        wf, viewer = self.workflow_of(run)[0], visibility.Viewer(self, me)
        step, state = wf.step(sid), lambda s: (run["steps"].get(s.id) or {}).get("state")
        way = [s for s in wf.steps if s.on_edge == step.on_edge and not s.at_state]
        if state(step) != "done" or any(state(s) == "failed" for s in way) or not viewer.step_visible(wf, sid)[0]:
            return None
        raw = self.records.read(*ref.split("/", 1))
        rec = self.read_record(me, ref, stored=True)
        rt = self.type_for(self.record_type(ref.split("/", 1)[0]), raw)
        now = rt.state_of(rec)
        if now is None:
            return step.title, "", False
        left = [s for s in way if state(s) not in ("done", "skipped")]
        if left and now != step.state:
            first = next((s for s in left if s.id != ARRIVE.format(edge=step.on_edge)), None)
            after = f"“{first.title}” has run" if first and viewer.step_visible(wf, first.id)[0] else "what follows has run"
            return step.title, f"“{self.title(rec)}” moves to {rt.state_label(step.state)} once {after}.", True
        return step.title, f"“{self.title(rec)}” is now {rt.state_label(now)}.", False

    # ------------------------------------------------------------------ the transition screen
    def transition_screen(self, actor: dict, ref: str) -> dict:
        """The moves ``actor`` may make of the record now, each with its label, the fields it asks for (their
        definitions and what they hold now) and the tabs its screens show them in (``tabs``, by their names; [] when no screen
        does), what it requires, the signature it asks for, whether it asks for anything
        at all before it is made (``asks_first``: ``move_asks``) and whether it is the forward move (the one the open
        step makes, else the first way on that is not a correction); and the moves out of where it is that they may
        not make, each with why in words. A record whose module was removed has none: it is only read. None of it of a record withheld
        from them, but why (``untold``)."""
        rtype, _, rid = ref.partition("/")
        gone = self.record_type(rtype) is None and self.record_type_for_reading(rtype)
        rt = gone or self._type(rtype)
        rec = self.read_record(actor, ref, stored=True)
        raw = self.records.read(rtype, rid)
        rt = self.type_for(rt, raw)  # the moves of the workflow this record follows
        if not rt.lifecycle:
            return {"state": None, "state_label": "", "may": [], "may_not": []}
        untold = self.untold(actor, raw)
        if untold:
            return {"state": None, "state_label": "", "may": [], "may_not": [], "untold": untold}
        cur = rt.state_of(raw)
        if gone:
            return {"state": cur, "state_label": rt.state_label(cur), "may": [], "may_not": []}
        opened = self.open_step(rt, ref) or False
        options = self.move_options(actor, rt, ref, raw, opened)
        made = opened[2].state if opened and opened[2].kind == "task" and opened[2].state else None
        forward = made or next((o["t"]["to"] for o in options if "*" not in o["t"]["from"]
                                and o["t"]["by"] != "workflow" and o["t"].get("main") is not False), None)
        may, may_not = [], []
        for o in options:
            t, why = o["t"], o["why"]
            entry = {"to": t["to"], "label": t["label"], "state_label": rt.state_label(t["to"])}
            if why:
                if not any(m["label"] == t["label"] and m["why"] == why for m in may_not):  # an action once
                    may_not.append({**entry, "why": why, **({"alone": True, "sign": t.get("sign")} if self._signs_alone(actor, rt, ref, raw, t, opened) else {})})
                continue
            asks, fields, kept = [], self.move_fields(rt, t, raw), self.move_kept(actor, rt, ref, t)
            for n in fields:
                f = rt.field(n)
                if not kept(n):
                    asks.append({**{k: v for k, v in f.items() if k not in ("path",)}, "value": schema.first(rec, f["path"]),
                                 "required": f.get("required") is True or n in t["requires"]})
            here = {a["name"] for a in asks}
            may.append({**entry, "asks": asks, "tabs": [schema.tab_of(tab, on) for tab in t.get("tabs") or ()
                                                        if (on := [n for n in tab["fields"] if n in here])],
                        "requires": [rt.field(n)["label"] for n in t["requires"] if n in fields and (n in here or n not in t.get("edits", ()))],
                        "asks_first": self.move_asks(actor, rt, ref, raw, t, opened),
                        "assign": self.move_assignments(ref, t["to"], actor),
                        "answers": (self.move_answers(actor, ref, t["to"], opened)
                                    if opened and self.step_makes_move(opened[2], t["to"]) else []),
                        "sign": t.get("sign"), "comment": t.get("comment", False), "needs_comment": self.needs_comment(rt, t), "why": self.asks_why(rt, t, cur), "forward": t["to"] == forward,
                        **({"does": opened[2].title} if opened and self.step_makes_move(opened[2], t["to"]) else {})})
        return {"state": cur, "state_label": rt.state_label(cur), "may": may, "may_not": may_not}

    def _signs_alone(self, actor: dict, rt, ref: str, raw: dict, t: dict, opened) -> bool:
        """Whether the organization's owner may make a move refused to them by signing it alone, with a reason: the rule of two
        people is all that stops them."""
        if self.retires(rt.id, t):
            return bool(self.retire_ask(ref) and self.retire_rule_of(ref)[1] and self.may_approve_alone(actor, self.retire_refusal(actor, ref))
                        and not self.move_refusal(actor, rt, ref, schema.put(dict(raw), rt.lifecycle["path"], t["to"]), t, opened, bare=True, _sole=True))
        sig = rt.signature(t["sign"]) if t.get("sign") else None
        return bool((sig or {}).get("power") and self.signing_rule(ref)[1]
                    and self.may_approve_alone(actor, self.power_refusal(actor, sig, ref)) and not self.move_refusal(
            actor, rt, ref, schema.put(dict(raw), rt.lifecycle["path"], t["to"]), t, opened, bare=True, _sole=True))

    # ------------------------------------------------------------------ what waits for a power's signature
    def _power_follows(self, member: dict, rt, ref: str, moved: tuple, rec: dict, cause: int) -> None:
        """A record moved to where a power signs it on: those who may are told, on their work; moved on, or deleted there
        (``moved[1]`` None), that notice is answered. Restored there (``moved[0]`` None), it waits again and they are told again."""
        from . import workflow_naming   # (which imports this)
        if moved[0] and self.power_moves(rt, moved[0]):
            self._settle_approval(f"record:{ref}")
        if moved[1] and self.power_moves(rt, moved[1]) and not workflow_naming.told_with_the_whole(ref):
            label = schema.mid_sentence(rt.label)
            did = "sent" if moved[0] else "restored"
            self._tell_approvers(member, cause, self.revision_authors(ref), notices.when([f"{rt.label} to approve: ", notices.named(ref)], f"Something to approve: {notices.RECORD}", opens=[ref]),
                                 [notices.who(member), f" {did} ", notices.when(schema.with_article(label), notices.RECORD, opens=[ref]),
                                  f" {'for approval' if moved[0] else 'that waits for approval'}. Read it, then approve it or send it back."], f"/records/{ref}", waits=f"record:{ref}")

    def _records_waiting(self, actor: dict, skip, alone: bool) -> list[dict]:
        """For ``waiting_approvals``: the records a policy owner's signature is waited for, as definitions are, and those asked to be retired."""
        from . import workflow_naming   # (which imports this)
        out = []
        for row in self.db.settings.find({"_id": {"$regex": "^retire_ask:"}}):
            ref, ask = row["_id"].removeprefix("retire_ask:"), row["value"] or {}
            tid, _, rid = ref.partition("/")
            rec = self.records.read(tid, rid)
            if not rec or self.deleted_mark(rec) or not self.may_read(actor, tid) or self.reach(actor).keeps_from(ref):
                continue
            if skip(bool(self.retire_refusal(actor, ref))) or alone and not self.retire_rule_of(ref)[1]:
                continue
            rt = self.record_type(tid)
            out.append({"what": f"Retiring the {schema.mid_sentence(rt.label)} {self.title(rec)}", "by": ask.get("by"),
                        "at": ask.get("at") or "", "href": f"/records/{ref}/move?to={approved.RETIRED}"})
        for tid in self.record_types():
            rt = self.record_type(tid)
            if rt is None or rt.abstract or not rt.lifecycle or not any(g.get("power") for g in rt.signatures) or not self.may_read(actor, tid):
                continue
            path = f"data.{rt.lifecycle['path']}"
            # the states of the type, and of each workflow with its own that records of it carry
            waits = dict.fromkeys(s for own in (rt, *self.states_by_workflow(rt)) for s in own.states() if self.power_moves(own, s))
            for row in self.db.records.find({"type": tid, path: {"$in": list(waits)}}):
                rec, ref = row["data"], f"{tid}/{row['data']['id']}"
                own = self.as_held(rt, rec)   # (a state of one workflow is not waited in for another's of the same name)
                t = next((t for t in self.power_moves(own, own.state_of(rec)) if not skip(bool(self.power_refusal(actor, own.signature(t["sign"]), ref)))), None)
                if t is None or self.deleted_mark(rec) or self.reach(actor).keeps_from(ref) or alone and not self.signing_rule(ref)[1] \
                        or workflow_naming.pending(self, ref):   # (listed once, with the workflow it was proposed with)
                    continue
                sent = self.db.events.find_one({"subject": {"$in": self.refs_of(ref)}, "action": "record.transitioned"}, sort=[("seq", -1)]) or {}
                out.append({"what": f"The {schema.mid_sentence(rt.label)} {self.title(rec)}", "by": sent.get("actor"), "at": sent.get("at") or "",
                            "href": f"/records/{ref}/move?to={t['to']}"})
        return out

    def has_stops(self, rt) -> bool:
        """Whether one of the type's own workflows has a state that is not a state of the type (a stop only the run
        keeps, or an outcome it ends at)."""
        if rt is None or not rt.lifecycle:
            return False
        for wid in self.own_workflows(rt):
            try:
                wf = self.workflow(wid)[0]
            except Exception:  # noqa: BLE001 - a workflow that cannot be read has no stop to show
                continue
            own = self._as_followed(rt, {"resourceType": rt.id, "meta": {"workflow": wid}})
            states = (own if own.states_by else rt).states()   # (where they are its own, none of them is a stop)
            if any(x["id"] not in states for x in (wf.shape or {}).get("states") or []):
                return True
        return False

    def stops_of(self, member: dict, recs) -> dict[str, dict]:
        """Where each of ``recs`` stands in its own workflow beyond its status, by reference: the stop its own
        workflow's newest run is at while its state field has no value for it (a decision stop: Draft · To keep or
        drop; ``ended`` False), or the end that work came to that is no status, while the record is still in the
        status the edge into it left (an outcome its work wrote down: Released · Accepted; ``ended`` True,
        ``states.resting_stops``). ``{ref: {"at", "ended", "status", "run", "wf"}}``; a record at a status of its own
        is not in it. What ``member`` reaches only; the types with no such stop are worked out once and only their
        records' runs are read, in one query. The one reading the record page's header, its strip, the lists, the
        boards and the trees take where a record is from, so none says a stop another has left."""
        from .states import resting_stops
        kinds: dict = {}
        refs: dict[str, tuple[dict, object]] = {}
        recs = list(recs)
        self.prefetch_run_versions(recs)  # the version each one's run began on, together: not one query for each row
        for r in recs:
            t = r.get("resourceType")
            if t not in kinds:
                rt = self.record_type(t) if t else None
                kinds[t] = rt if rt is not None and self.has_stops(rt) else None
            if kinds[t] is not None and r.get("id"):
                rt = self.type_for(kinds[t], r)
                refs[f"{t}/{r['id']}"] = (r, rt)
        if not refs:
            return {}
        reach = self.reach(member)
        flows: dict = {}  # each workflow version, read once
        out: dict[str, dict] = {}
        told: set[str] = set()  # each record by its newest work of its own workflows (cancelled work: nothing)
        for run in self.db.runs.find({"record": {"$in": list(refs)}}, sort=RUNS_NEWEST):
            ref = run.get("record")
            if ref not in refs or ref in told or (not reach.sees_all and reach.keeps_from(ref)):
                continue
            run = dict(run, id=run.get("id") or run.get("_id"))
            rec, rt = refs[ref]
            key = (run.get("workflow_id"), run.get("version"))
            if key not in flows:
                try:
                    flows[key] = self.workflow(*key)[0]
                except Exception:  # noqa: BLE001 - a run whose workflow cannot be read says no stop
                    flows[key] = None
            wf = self.workflow_at(flows[key], ref, reach)
            if wf is None or wf.id not in self.own_workflows(rt):
                continue
            told.add(ref)
            at, st = run.get("at"), schema.first(rec, rt.lifecycle["path"])
            if not at or at in rt.states():
                continue
            if run.get("status") == "running":
                out[ref] = {"at": at, "ended": False, "status": st, "run": run, "wf": wf}
            elif run.get("status") == "completed" and st is not None \
                    and resting_stops(wf.shape or {}, rt.states()).get(at) == st:
                out[ref] = {"at": at, "ended": True, "status": st, "run": run, "wf": wf}
        waits = [ref for ref, stop in out.items() if not stop["ended"]]
        if waits:   # nor where the work on a draft waits, to who is not shown that draft: their record is the revision in force
            for ref in self._faces_among(member, self.records.read_many(waits).values()):
                del out[ref]
        return out

    def marked(self, rec: dict | None, mark: str) -> bool:
        """Whether the record is what ``mark`` says (one of ``schema.MARKS``: finished, in_force, locked, put_aside): the state it
        is in, as the workflow and version it follows marks it, else as its type says (``RecordType.marked``). Whatever asks
        this of a record asks here, never by the name of a state. A record of a type that was retired is still what it was."""
        rt = self.record_type_for_reading(rec.get("resourceType")) if rec else None
        own = self.type_for(rt, rec) if rt is not None else None
        if own is None or not own.lifecycle:
            return False
        return own.is_marked(own.state_of(rec), mark)

    def moves_on(self, rec: dict | None) -> tuple:
        """The record's type as the workflow it follows has it, and the ways out from the state the record is in, each with where it
        leads (``to``), whether it is signed (``sign``) and who takes it. For what has to ask where a record can go from here."""
        rt = self.record_type_for_reading(rec.get("resourceType")) if rec else None
        own = self.type_for(rt, rec) if rt is not None else None
        if own is None or not own.lifecycle:
            return None, []
        st = own.state_of(rec)
        return own, [t for t in own.lifecycle.get("transition") or [] if schema.leaves(own.lifecycle, t, st)]

    def at_start(self, rec: dict | None) -> bool:
        """Whether the record is in the state it is made in (a document being written), as its type and workflow have it. No mark
        says this: it is where the workflow starts."""
        rt = self.record_type_for_reading(rec.get("resourceType")) if rec else None
        own = self.type_for(rt, rec) if rt is not None else None
        if own is None or not own.lifecycle:
            return False
        return own.state_of(rec) == own.lifecycle.get("initial")

    def finished(self, recs) -> set[str]:
        """Which of ``recs`` the work is finished on, by reference: ``RecordType.is_terminal`` asked of each where it is, by the
        workflow and the version it follows. A record at a stop its status has no value for is asked by that stop (``stops_of``): one
        that stays Released and whose own work ended at Accepted is finished by what Accepted says. For whatever waits for
        records to be done with, or counts them; it is asked for Nova itself, so it names what no reader may be told."""
        from .states import terminal_states
        recs = [r for r in recs if r.get("resourceType") and r.get("id")]
        out = set()
        with self.definitions_read_once():   # what the runs of all of them began on is read together
            stops = self.stops_of({"kind": "automation"}, recs)
            for r in recs:
                ref, rt = f"{r['resourceType']}/{r['id']}", self.record_type(r["resourceType"])
                own = self.type_for(rt, r) if rt is not None else None
                if own is None or not own.lifecycle:
                    continue
                stop = stops.get(ref)
                if own.is_terminal(stop["at"] if stop else own.state_of(r)) \
                        or stop and stop["at"] in terminal_states(stop["wf"].shape):   # an end only an earlier version has
                    out.add(ref)
        return out

    def stage_of(self, member: dict, recs) -> dict[str, str]:
        """Where each of ``recs`` is, in the words the workflow strip says it (``Draft · Collecting items``, ``Released ·
        Accepted``, or the status alone: ``Draft``), by reference: its status, after which the stop its own work is at
        or ended at (``stops_of``, the one reading). A record out of ``member``'s reach, or of a type with no lifecycle, is
        not in it. Every list, board and count that names where a record is reads it here."""
        recs = [r for r in recs if r.get("resourceType") and r.get("id")]
        stops = self.stops_of(member, recs)
        reach = self.reach(member)
        out: dict[str, str] = {}
        for r in recs:
            t, ref = r["resourceType"], f"{r['resourceType']}/{r['id']}"
            rt = self.record_type(t)
            rt = self.type_for(rt, r) if rt is not None else None
            if rt is None or not rt.lifecycle or reach.keeps_from(ref):
                continue
            st = schema.first(r, rt.lifecycle["path"])
            if rt.only_aside and not self.is_gone(r, rt):   # it goes through no stages: it is there, and nothing more is said
                continue
            status = rt.status_label(st) if st is not None and st in rt.states() else None
            stop = stops.get(ref)
            if stop:
                out[ref] = self.stop_words(rt, stop)
            elif status:
                out[ref] = status
        return out

    @staticmethod
    def stop_words(rt, stop: dict) -> str:
        """Where a record is at a stop (one of ``stops_of``'s), in the words the workflow strip says it: its status, after
        which the stop's own label (``Draft · Collecting items``, ``Released · Accepted``). ``rt``: the record's type."""
        st = stop["status"]
        status = rt.status_label(st) if st is not None and st in rt.states() else None
        here = next((x for x in (stop["wf"].shape or {}).get("states") or [] if x["id"] == stop["at"]), None)
        return schema.stage_words(status, (here or {}).get("label") or stop["at"])

    def came_from(self, viewer: dict, ref: str) -> str | None:
        """The state a record was in before the one it is in now: while its own work keeps it at a stop its status
        has no value for (``stops_of``: a decision stop, an outcome), the state or stop that work came to it from
        (``run.came``, else where every edge into the stop comes from); else, from its history, where its latest move
        into the state it holds came from. None for a record that has never moved, or that sits in a state no move
        brought it to. Read as the viewer may read the record (a record out of their reach is refused as everywhere)."""
        from .states import came_along
        rtype, _, rid = ref.partition("/")
        rt = self.type_for(self._type(rtype), self.records.read(rtype, rid))
        if not rt.lifecycle:
            return None
        self.require_reach(viewer, ref)  # a record out of their reach is refused, as reading it is
        raw = self.records.read(rtype, rid)
        if raw is None:
            return None
        stop = self.stops_of(viewer, [raw]).get(ref)
        if stop is not None:
            came = stop["run"].get("came") or came_along(stop["wf"].shape or {}, stop["at"])
            if came and came != stop["at"]:
                return came
        now = schema.first(raw, rt.lifecycle["path"])
        for ev in self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": "record.transitioned"},
                                      sort=[("seq", DESC)], limit=20, fields=["seq", "data.from", "data.to"]):
            data = ev.get("data") or {}
            if data.get("to") == now:
                before = data.get("from")
                return before if before and before != now else None
        return None

    def states_been(self, viewer: dict | None, rt, ref: str) -> list[dict] | None:
        """Every state the record came to, oldest first, each time it did: ``[{"state", "at"}]``. Its status from its own
        moves, and the stops only its own workflow keeps from the arrivals of that workflow's runs. The short reading
        of ``record_journey``, for what every page of a record draws. None where the way is not the viewer's to know (they
        may not read all its workflow reads, or have no part in the draft it is) or its history does not say. ``viewer`` None:
        read for no one, whole (a gate that asks where it has been)."""
        from .visibility import Viewer
        if not rt.lifecycle or viewer is not None and self._told_through(viewer, ref):
            return None
        view, own, found = Viewer(self, viewer), self.own_workflows(rt), []
        for ev in self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": "record.transitioned"},
                                      sort=[("seq", ASC)], fields=["seq", "at", "data.from", "data.to"]):
            data = ev.get("data") or {}
            if not found and data.get("from"):
                found.append((-1, data["from"], None))
            found.append((ev["seq"], data.get("to"), ev.get("at")))
        lands: dict = {}  # (run, step) -> the state that step takes the record to
        for run in self.db.runs.find({"record": ref, "workflow_id": {"$in": sorted(own)}}, fields=["id", "workflow_id", "version"]):
            wf = view.workflow_of_run(run["id"])
            if wf is None or viewer is not None and not view.full(wf):
                return None
            lands.update({(run["id"], s.id): s.state for s in wf.steps if s.state and s.on_edge})
        if lands:
            for ev in self.db.events.find({"run_id": {"$in": sorted({r for r, _ in lands})},
                                           "action": {"$in": ["action.ran", "item.completed", "gate.decided"]}},
                                          sort=[("seq", ASC)], fields=["seq", "at", "run_id", "data.step"]):
                to = lands.get((ev.get("run_id"), (ev.get("data") or {}).get("step")))
                if to:
                    found.append((ev["seq"], to, ev.get("at")))
        found.sort(key=lambda x: x[0])
        out: list[dict] = []
        for _, state, at in found:
            if state and (not out or out[-1]["state"] != state):  # a move the workflow made is told by both
                out.append({"state": state, "at": at})
        return out or None

    # ------------------------------------------------------------------ the record's history in words
    def _who(self, names: dict, mid) -> str:
        if mid not in names:
            row = self.db.members.get(mid) if mid else None
            names[mid] = (row or {}).get("name") or ("Nova" if not mid or ":" in str(mid) else "someone")
        return names[mid]

    def _record_changes(self, viewer: dict, rt, ref: str) -> list[dict]:
        """Each write of the record, oldest first, as the viewer may know it: ``{"seq", "at", "actor", "kind"}`` and,
        by kind: ``filed`` (a version seeded with no event; ``seq`` -1), ``created`` (``state``; ``run``: the run
        whose step made it, None when no run did), ``move`` (``from``,
        ``to``, ``run``: the run that made it, None by hand; ``moved``: the transition's seq; ``dropped``: the revision was dropped by it (``Hub.drop_revision``); ``cause``: what caused
        the write; ``said``: the values it wrote, ``[label, words]``; ``signed``: ``{"meaning", "actor"}`` of the
        signature that made the move, never one given over the version it wrote afterwards), ``edit``
        (``changed``: the labels of the fields changed; ``by_run``, ``via`` and ``authors``, as its version keeps them: the run whose
        step wrote it, the event that set the step going, and who wrote it), ``same`` (saved with no change) and ``signature`` (one that
        moved nothing: ``meaning``). ``paths``: the fields it changed that the viewer may read; ``placed``: a drag to a place in a manual order (the order's own field is not said changed); ``unread``: it
        also changed fields the viewer may not read (``unread_classes``: the schemes they are of); ``hide``: it changed
        only such fields (the data classes they are of, and nothing else is told); ``comment``; ``version``: the version
        the write made; ``converted``: ``(was, now)`` kind labels of a change of kind; a move's ``signed`` also has the
        signature's ``seq``. The one reading of a
        record's versions against its events, for the history in words and for its journey."""
        from .export import _item_words
        self.require_reach(viewer, ref)  # the versions of a record out of their reach are not read
        rtype, _, rid = ref.partition("/")
        gone = visibility.hidden_keys(self, viewer, rtype, where=ref)
        lc = rt.lifecycle
        top = lambda f: f["path"].split(".")[0]
        fields = [f for f in rt.fields if "*" not in f["path"] and not (lc and f["path"] == lc["path"])]
        where = schema.place_paths(rt)
        versions = self.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", ASC)])
        events = self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {"$in": ["record.created", "record.updated",
                                                                          "record.transitioned", "record.signed",
                                                                          "record.converted"]}},
                                     sort=[("seq", ASC)])
        events = [e for e in events if e["action"] != "record.converted" or (e.get("data") or {}).get("kind_change")]
        # a record being revised that the viewer has no part in: what happened up to the revision in force, and nothing of the draft
        cut = self._told_through(viewer, ref) if versions else None
        if cut:
            versions = [v for v in versions if v["version"] <= cut[0]]
            events = [e for e in events if cut[1] is None or e["seq"] < cut[1]]
        # a version written in a place that is not open to them (a private space it was taken out of since) says that it was written, and
        # nothing of what it holds, whatever place the record is in now
        with self.db.reads_once(), self.definitions_read_once():
            reach = self.reach(viewer)
            away = {v["version"] for v in versions if reach.keeps_from(v["data"])}
        # what a restriction of its subject withholds from this viewer is not read here either: the whole record's
        # fields, or the ones it names
        last = next((v for v in reversed(versions) if v["version"] not in away), None)
        kept = visibility.withheld(self.redact(viewer, last["data"])) if last else None
        if kept and kept.get("whole"):
            gone = gone | {top(f) for f in fields}
        elif kept:
            gone = gone | {top(f) for f in fields if f["label"] in (kept.get("fields") or [])}

        def words(f, v) -> str:
            text = _item_words(self, viewer, f, v)
            return re.sub(r" \([A-Z][A-Za-z]*/[^)]+\)", "", text)

        writes = [e for e in events if e["action"] in ("record.created", "record.updated", "record.converted")]
        # each version is written by the event of its write; versions written without one (seeded) come first
        lead = len(versions) - len(writes)
        at_seq = {e["seq"]: v for e, v in zip(writes[max(0, -lead):], versions[max(0, lead):])}
        moves = {e["cause"]: e for e in events if e["action"] == "record.transitioned"}
        signed = [e for e in events if e["action"] == "record.signed" and e.get("signature")]
        out: list[dict] = []
        prev = None
        for v in versions[:max(0, lead)]:
            out.append({"seq": -1, "at": v["at"], "actor": v["actor"], "kind": "filed", "version": v["version"],
                        "state": schema.first(v["data"], lc["path"]) if lc else None})
            prev = v["data"]
        for e in writes:
            v = at_seq.get(e["seq"])
            if v is None:
                continue
            data = v["data"]
            mv = moves.get(e["seq"])
            # nothing for nothing (none, "", [] or {} for another of them) is no change
            same = lambda a, b: a == b or (a in (None, "", [], {}) and b in (None, "", [], {}))  # noqa: E731
            changed = [f for f in fields if prev is not None
                       and not same(schema.first(data, f["path"]), schema.first(prev, f["path"]))]
            wrote = (e.get("data") or {}).get("changed")
            if e["action"] == "record.updated" and wrote is not None:   # where it is may have changed since the version before, by no version
                changed = [f for f in changed if f["path"] not in where or top(f) in wrote]
            elif e["action"] != "record.updated":
                wrote = None
            unseen = {f["name"] for f in changed if v["version"] in away or top(f) in gone}
            seen_ = [f for f in changed if f["name"] not in unseen]
            row = {"seq": e["seq"], "at": v["at"], "actor": v["actor"], "cause": e.get("cause"), "version": v["version"], "wrote": wrote,
                   "unread": len(seen_) < len(changed), "hide": None, "paths": [f["path"] for f in seen_],
                   "unread_classes": sorted({f.get("data_class") or rt.data_class for f in changed if f["name"] in unseen}),
                   "by_run": v.get("run_id"), "via": v.get("via"), "authors": v.get("authors") or [],
                   **({"comment": None, "comment_links": None} if v["version"] in away else
                      {"comment": v.get("comment") or None, "comment_links": v.get("comment_links") or None})}
            if e["action"] == "record.converted":  # its kind changed: said first, then any field it changed with it
                was = self.record_type_for_reading(str((e.get("data") or {}).get("from") or "").split("/", 1)[0])
                row.update(kind="edit", comment=(e.get("data") or {}).get("comment") or row["comment"], comment_links=None,
                           converted=(was.label if was else None, rt.label),
                           changed=[f"its kind (from {schema.mid_sentence(was.label) if was else 'another kind'} to {schema.mid_sentence(rt.label)})",
                                    *[f["label"] for f in seen_]])
                out.append(row)
                prev = data
                continue
            if prev is None:
                row.update(kind="created", state=schema.first(data, lc["path"]) if lc else None, unread=False,
                           run=e.get("run_id"))
            elif mv:
                # the signature that made this move: given just before its write, over the version it wrote. One given
                # over that version afterwards (a reader's, on the record's page) moved nothing: it is a line of its own
                sg = next((s for s in signed if s["seq"] < e["seq"]
                           and (s["data"].get("signed") or {}).get("version") == v["version"]), None)
                if sg is not None:
                    signed.remove(sg)
                row.update(kind="move", **{"from": mv["data"].get("from")}, to=mv["data"].get("to"),
                           run=mv.get("run_id"), moved=mv["seq"], by_kind=mv.get("actor_kind"), dropped=bool(mv["data"].get("dropped")),
                           said=[[f["label"], words(f, schema.first(data, f["path"]))] for f in seen_
                                 if schema.first(data, f["path"]) not in (None, "", [], {})],
                           signed={"meaning": sg["data"]["signed"].get("meaning"), "actor": sg["actor"], "seq": sg["seq"]} if sg
                           else None)
            elif changed and not seen_:
                row.update(kind="edit", changed=[], hide=self._classes_of(rt, changed), comment=None)
            elif (e.get("data") or {}).get("placed"):  # a drag to a place: the order's own field is not "changed"
                row.update(kind="edit", placed=True,
                           changed=[f["label"] for f in seen_ if not f.get("rank")])
            elif changed:
                row.update(kind="edit", changed=[f["label"] for f in seen_])
            elif e.get("run_id") and not row["comment"]:  # a workflow's write of nothing new says nothing
                prev = data
                continue
            else:
                row.update(kind="same")
            out.append(row)
            prev = data
        for e in signed:  # a signature that moved nothing
            out.append({"seq": e["seq"], "at": e["at"], "actor": e["actor"], "kind": "signature",
                        "meaning": (e["data"].get("signed") or {}).get("meaning")})
        out += self._relocations(viewer, ref, cut)
        out += self._assignments(ref, cut)
        out += self._listings(viewer, ref, cut)
        out += self._deletions(ref, cut)
        return out

    def _deletions(self, ref: str, cut) -> list[dict]:
        """Each time the record was deleted by its mark (``Hub.delete_record``) and restored, as ``{"seq", "at", "actor", "kind": "deleted"
        or "restored", "comment"}`` (why). Neither makes a version; for a record its lifecycle put aside, both are its moves."""
        events = self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {"$in": ["record.deleted", "record.restored"]},
                                      "data.to": None}, sort=[("seq", ASC)])
        return [{"seq": e["seq"], "at": e["at"], "actor": e["actor"], "kind": e["action"].removeprefix("record."), "version": None,
                 "comment": (e.get("data") or {}).get("why") or None, "unread": False, "hide": None}
                for e in events if not (cut and cut[1] is not None and e["seq"] >= cut[1])]

    def _relocations(self, viewer: dict, ref: str, cut) -> list[dict]:
        """Each move of the record to another place (``Hub.place``, ``record.moved``) as ``{"seq", "at", "actor", "kind":
        "relocated", "from", "to", "from_label", "to_label"}``: the places named by where they are, as the viewer may read
        them; and each time it was put in order where it is, or in a list (``record.placed``), an ``edit`` that is ``placed`` (``sections``:
        the fields that say which section it is in, each ``(field, from, to)``); and each key it was given in place of another, of the
        kind ``rekeyed``, the two keys as its labels. None makes a version, so they have none."""
        events = self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {"$in": ["record.moved", "record.placed", "record.rekeyed"]}},
                                     sort=[("seq", ASC)])
        if cut and cut[1] is not None:
            events = [e for e in events if e["seq"] < cut[1]]
        rt = self.record_type_for_reading(ref.split("/", 1)[0])
        gone = visibility.hidden_keys(self, viewer, ref.split("/", 1)[0], where=ref)
        ordered = []
        for e in (e for e in events if e["action"] == "record.placed"):
            put = [(f, *e["data"]["listed"][f["name"]]) for f in (rt.fields if rt else ()) if f.get("section") and f["name"] in (e["data"].get("listed") or {})]
            seen_ = [x for x in put if x[0]["path"].split(".")[0] not in gone]
            ordered.append({"seq": e["seq"], "at": e["at"], "actor": e["actor"], "kind": "edit", "placed": True, "version": None,
                            "changed": [f["label"] for f, _, _ in seen_], "sections": seen_, "unread": len(seen_) < len(put), "hide": None, "comment": None})
        keyed = [{"seq": e["seq"], "at": e["at"], "actor": e["actor"], "kind": "rekeyed", "version": None, "from_label": e["data"]["from_key"],
                  "to_label": e["data"]["key"], "unread": False, "hide": None, "comment": None} for e in events if (e.get("data") or {}).get("from_key")]
        events = [e for e in events if e["action"] == "record.moved"]
        if not events:
            return [*ordered, *keyed]
        idx = self.places(viewer)
        word = lambda r: idx.label(r) if r and idx.get(r) is not None and idx.reaches(r) else "a place you may not read"  # noqa: E731
        return [*ordered, *({"seq": e["seq"], "at": e["at"], "actor": e["actor"], "kind": "relocated", "version": None,
                 "from": (e.get("data") or {}).get("from"), "to": (e.get("data") or {}).get("to"),
                 "from_label": word((e.get("data") or {}).get("from")), "to_label": word((e.get("data") or {}).get("to")),
                 "unread": False, "hide": None, "comment": None}
                for e in events), *keyed]   # (where it went, then its key there)

    def _assignments(self, ref: str, cut) -> list[dict]:
        """Each change of who has the record (``Hub.assign``, ``record.assigned``), as ``_relocations`` tells a move to another
        place: ``{"kind": "assigned", "from_label", "to_label"}``, the people by name. ``run``: the run whose step gave it. And each
        correction of who asked for it (``Hub.set_reporter``), of the kind ``reported``. And each time a workflow meant to give it to
        someone who can't have it (``Hub.stays_with``), of the kind ``stayed``: the line's words (``text``), and ``why``. And each agent
        asked to write a draft of it (``Hub.ask_agent``), of the kind ``drafts``, with its ``text``."""
        events = self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {"$in": ["record.assigned", "record.reported", "record.stayed", "record.drafts"]}},
                                     sort=[("seq", ASC)])
        name = lambda m: (self.db.members.get(m) or {}).get("name") or m if m else ""  # noqa: E731
        said = {"record.stayed": lambda d: {"text": f"Stayed with {name(d.get('with')) or 'nobody'}", "why": d.get("why") or ""},
                "record.drafts": lambda d: {"text": f"{name(d['to'])} was asked to write a draft" if d.get("to") else
                                            f"{name(d.get('from'))} writes no draft of it any more"}}
        return [{"seq": e["seq"], "at": e["at"], "actor": e["actor"], "kind": e["action"].split(".")[1], "version": None, "run": e.get("run_id"),
                 "from": e["data"].get("from"), "to": e["data"].get("to"), "from_label": name(e["data"].get("from")),
                 "to_label": name(e["data"].get("to")), "unread": False, "hide": None, "comment": None,
                 **(said[e["action"]](e["data"]) if e["action"] in said else {})}
                for e in events if not (cut and cut[1] is not None and e["seq"] >= cut[1])]

    def record_timeline(self, viewer: dict, ref: str, *, activity: list[dict] | None = None) -> list[dict]:
        """The record's history as one list in words, oldest first: its edits (which fields changed), its moves (who,
        when, the values the move wrote, the signature it carried) and the steps of the runs about it (started, done
        by whom, decided, skipped, waiting). What the viewer may not read is folded, one line per hidden stretch
        ("3 restricted steps"). Each entry is ``{"at", "who", "text"}`` (``hidden``: the count it folds; ``ran``: what a
        move ran). ``activity``: ``record_activity(viewer, ref)`` when the caller has it already. The record's page
        tells the same history nested by stage (``Hub.record_journey``)."""
        rtype, _, rid = ref.partition("/")
        rt = self._type(rtype)
        self.require_listed(viewer, "view", ref, f"read {self.records_words(rtype)}")
        view = visibility.Viewer(self, viewer)
        names: dict = {}
        who = lambda mid: self._who(names, mid)
        rows: list[tuple[int, dict]] = []
        for c in self._record_changes(viewer, rt, ref):
            kind = c["kind"]
            if kind == "filed":
                text = f"{rt.label} filed"
            elif kind == "created":
                text = f"{rt.label} created"
                if rt.lifecycle:
                    text += f" ({schema.mid_sentence(rt.state_label(c['state']))})"
            elif kind == "move":
                text = f"Moved from {schema.mid_sentence(rt.state_label(c['from']))} to {schema.mid_sentence(rt.state_label(c['to']))}"
                if c["said"]:
                    text += ", with " + "; ".join(f"{label}: {said}" for label, said in c["said"])
                if c["unread"]:
                    text += " (and fields you may not read)"
                if c["signed"]:
                    text += f"; signed {c['signed']['meaning']!r} by {who(c['signed']['actor'])}"
            elif kind == "relocated":
                text = f"Moved from {c['from_label']} to {c['to_label']}"
            elif kind == "rekeyed":
                text = f"Key changed from {c['from_label']} to {c['to_label']}"
            elif kind == "assigned":
                if c["run"]:   # a step gave it to them: the run's own account says so
                    continue
                text = f"Given to {c['to_label']}"
            elif kind == "reported":
                text = f"Reporter changed to {c['to_label']}"
            elif kind == "stayed":
                text = f"{c['text']}: {c['why']}"
            elif kind == "listed":
                text = self.listing_words(c)
            elif kind == "drafts":
                text = c["text"]
            elif kind in ("deleted", "restored"):
                text = kind.capitalize()
            elif kind == "edit" and c.get("placed"):
                text = "Placed" + (", changing " + ", ".join(c["changed"]) if c["changed"] else "")
                if c["unread"]:
                    text += " and fields you may not read"
            elif kind == "edit":
                text = "Changed " + ", ".join(c["changed"])
                if c["unread"]:
                    text += " and fields you may not read"
            elif kind == "signature":
                text = f"Signed {c['meaning']!r} by {who(c['actor'])}"
            else:
                text = "Saved with no change to what it says"
            if c.get("hide"):
                rows.append((c["seq"], {"at": c["at"], "who": "", "text": "", "fold": ("change", c["hide"])}))
                continue
            if c.get("comment"):
                text += f": {c['comment']}"
            row = {"at": c["at"], "who": who(c["actor"]), "text": text}
            if kind == "edit" and c.get("placed") and not c["changed"] and not c["unread"] and not c.get("comment"):
                row["_placed"] = 1  # a drag that changed nothing else: a stretch of them is one line (``_fold``)
            if kind == "move":  # a move a run made merges with the run's own account of it (``_move_rows``)
                row["_move"] = (c["run"], c["to"])
            rows.append((c["seq"], row))
        rows += self._run_rows(viewer, view, ref, who)
        rows += self._move_rows(viewer, rt, ref, rows, who, activity)
        rows.sort(key=lambda r: r[0])
        for _, r in rows:
            r.pop("_move", None)
        return _fold([r for _, r in rows])

    def _classes_of(self, rt, fields) -> str:
        classes = sorted({f.get("data_class") or rt.data_class for f in fields})
        return " and ".join(classes)

    def _move_rows(self, viewer, rt, ref: str, rows: list, who, activity: list[dict] | None = None
                   ) -> list[tuple[int, dict]]:
        """Each move along a workflow's edge (``Hub.record_activity``) as a row carrying ``ran``, what it ran and
        started. A move is told in the record's own "Moved from X to Y" row when that row is the same run's move to the
        same state (or a person's move by hand, which the run then follows); otherwise, a move to a stop the record's
        state field has no value for, or one that ran something, is a row of its own: "Moved on by “<edge>”"."""
        out: list[tuple[int, dict]] = []
        moved = [(seq, r) for seq, r in rows if r.get("_move")]
        states = set(rt.states()) if rt.lifecycle else set()
        for m in (self.record_activity(viewer, ref) if activity is None else activity):
            ran = m.get("ran") or []
            run_id, to, seq = m.get("run"), m.get("to"), m.get("seq") or 0
            same = [(s, r) for s, r in moved if r["_move"][1] == to and r["_move"][0] in (run_id, None)
                    and "ran" not in r]
            if same:
                _, row = min(same, key=lambda x: abs(x[0] - seq))
                if ran:
                    row["ran"] = ran
                continue
            if not ran and to in states:
                continue  # the record was already there (its first state): nothing to tell
            label = m.get("label") or rt.state_label(to)
            if any(a.get("state") in ("queued", "running") for a in ran) \
                    and not any(a.get("state") == "failed" for a in ran):
                text = f"Moving on by “{label}”, under way"
            elif any(a.get("state") in ("failed", "held") for a in ran):
                text = f"Moving on by “{label}” did not go through"
                if any(a.get("state") == "failed" for a in ran) and not m.get("settled", True):
                    run = self.db.runs.find_one({"_id": m.get("run")})
                    if run is None or self.engine.stands_at(run) != to:   # (a version that moves the record first has moved it)
                        text += ", so the record did not move"
            else:
                text = f"Moved on by “{label}”"
            out.append((seq, {"at": m.get("at"), "who": who(m.get("who")) if m.get("after_person", True) else "",
                              "text": text, **({"ran": ran} if ran else {})}))
        return out

    def _run_rows(self, viewer, view, ref: str, who) -> list[tuple[int, dict]]:
        runs = {r["id"]: r for r in self.db.runs.find({"record": ref})}
        cut = self._told_through(viewer, ref) if runs else None
        before = cut[1] if cut else None  # the first event of a draft the viewer has no part in
        if not runs:
            return []
        acts = ["run.started", "run.completed", "run.cancelled", "run.stopped", "step.activated", "step.done",
                "step.skipped", "step.waiting", "step.failed", "step.refused", "item.completed", "gate.decided", "action.ran",
                "item.claimed", "item.released", "item.escalated", "item.taken_over", "item.passed_on", "item.overdue"]
        out, events = [], self.db.events.find({"run_id": {"$in": list(runs)}, "action": {"$in": acts}}, sort=[("seq", ASC)])
        apart = Elsewhere(self, viewer, ref).set_apart([e for e in events if e["action"].startswith("run.")])   # nobody is named there, nor why
        for e in events:
            if before is not None and e["seq"] >= before:
                continue
            run = runs[e["run_id"]]
            wf = view.workflow_of_run(run["id"])
            title = str(run.get("title") or "").split(": ", 1)[0] or "the work"
            act = e["action"]
            if act.startswith("run."):
                done = {"run.started": "started", "run.completed": "finished", "run.cancelled": "cancelled",
                        "run.stopped": "stopped"}[act]
                why = None if e["seq"] in apart else why_of(e)
                out.append((e["seq"], {"at": e["at"], "who": who(e["actor"]) if act != "run.completed" and e["seq"] not in apart else "",
                                       "text": f"'{title}' {done}" + (f": {why}" if why else "")}))
                continue
            sid = (e.get("data") or {}).get("step")
            step = None
            if wf is not None and sid:
                try:
                    step = wf.step(sid)
                except KeyError:
                    step = None
            if step is None:
                continue
            if step.on_edge and not step.at_state and act != "step.refused":
                continue  # an edge's automation: the move it belongs to tells it (``_move_rows``)
            if act == "action.ran" and not step.state and not step.at_state:
                continue  # an automation's inner workings: its move shows as the record's own
            ok, missing = view.step_visible(wf, sid)
            if not ok:
                out.append((e["seq"], {"at": e["at"], "who": "", "text": "",
                                       "fold": ("step", " and ".join(missing))}))
                continue
            name = f"'{step.title}'"
            data = e.get("data") or {}
            handover = _Journey.handover_of(e)
            if handover:  # who has the work: taken, given back, given to someone, passed up, switched off, late
                actor, then = who(e["actor"]), who(data.get("to")) if data.get("to") else "the queue"
                text = {"claimed": f"{name} taken by {actor}", "released": f"{name} given back by {actor}",
                        "passed": f"{name} passed up to people",
                        "reassigned": f"{name} given to {then} by {actor}",
                        "switched-off": f"{name} went to {then} when {who(data.get('from')) if data.get('from') else 'its holder'} "
                                        f"was switched off",
                        "passed-on": f"{name} passed on to {then}", "late": f"{name} missed its deadline"}[handover]
                note = data.get("note")
                if isinstance(note, str) and note and handover in ("released", "reassigned", "passed") \
                        and self.engine.may_read_handoff_note(viewer, e):
                    text += f": {note}"  # (a hand-off's note is for its parties; a switch-off's reason, for no one)
                out.append((e["seq"], {"at": e["at"], "who": "" if handover in ("late", "switched-off") else actor,
                                       "text": text}))
                continue
            if act.startswith("item.") and act != "item.completed":
                continue  # (taking it by finishing it is not told: the answer says it)
            if act == "step.activated":
                text = f"{name} started" + (f", for the {self.role_name(step.role)}" if step.role else "")
                actor = ""
            elif act == "step.waiting":
                text, actor = f"{name} waiting", ""
            elif act == "step.skipped":
                text, actor = f"{name} skipped", ""
            elif act == "step.failed":
                text, actor = f"{name} did not go through", ""
            elif act == "step.refused":
                text, actor = f"{name} refused: the work before it is open again", ""
            elif act == "gate.decided":
                outcome = (data.get("output") or {}).get("outcome")
                text = f"{name} decided" + (f": {schema.state_words(outcome).lower()}" if outcome else "")
                text += " (signed)" if e.get("signature") else (" (an agent's decision)" if e.get("actor_kind") == "agent"
                                                                 else "")
                actor = who(e["actor"])
            elif act == "item.completed":
                text, actor = f"{name} done", who(e["actor"])
            elif act == "action.ran":
                text, actor = f"{name} done", ""
            else:  # step.done: a wait that ended
                text, actor = f"{name} done", ""
            out.append((e["seq"], {"at": e["at"], "who": actor, "text": text + (f" by {actor}" if actor and
                                                                                act in ("item.completed", "gate.decided")
                                                                                else "")}))
        return out

    def role_name(self, rid) -> str:
        """A group as a sentence names it, never by its id, as the organization wrote its name: "the Quality manager
        group"; several (a list), any one of them: "the Manager (reviewer) or Partner (CPA) groups". A group since removed
        is said by its id."""
        rids = [rid] if isinstance(rid, str) else list(rid)
        return self.group_words(rids) + (" group" if len(rids) == 1 else " groups")

    def _who_words(self, action: str, sid: str, what: str) -> str:
        """``what`` (the act, as "moving a record") with whom the lists ``sid`` (``lists_or_none``) let take ``action`` on its records, in words for a
        refusal: "moving a record is for the Document author or Document controller groups"; "no group may move records"
        where its list names none."""
        if sid == permission_lines.SCHEME:   # who says who may do what is no list of groups
            return f"{what} is for {self.policy_owners_words()}, in person"
        groups = self.scheme_lists(sid).get(action) or []
        if not groups:
            return f"{what}: no group's list lets anyone do it"
        return f"{what} is for the {self.group_words(groups)}" + (" group" if len(groups) == 1 else " groups")

    def group_words(self, rid) -> str:
        """Groups named as the organization wrote them, for a sentence that already says what they are: "Director",
        "Director or Document controller", "Author, Editor or Reviewer". A group since removed is said by its id."""
        rids = [rid] if isinstance(rid, str) else list(rid)
        names = [(self.db.roles.get(r) or {}).get("name") or r for r in rids]
        if not names:
            return "no group"
        return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]


def _either_way(n: dict, others: list[dict | None]) -> dict | None:
    """``n`` (an ``Engine.assignable``) asked for together with ``others``, the same work written another way, one of
    which the move sets going: ``keys`` are all of them, the people those all would let take it, the barred anyone
    is barred from. None when no one is left. An other no one could be given waits for its role, and says so."""
    others = [o for o in others if o]
    if not others:
        return n
    allowed = set.intersection(*({m["id"] for m in o["people"]} for o in others))
    people = [m for m in n["people"] if m["id"] in allowed]
    if not people:
        return None
    barred: dict = {}
    for o in [n, *others]:
        for b in o["barred"]:
            barred.setdefault(b["id"], b)
    return {**n, "keys": [n["key"], *(o["key"] for o in others)], "people": people, "barred": list(barred.values())}


def _fold(rows: list[dict]) -> list[dict]:
    """One line per stretch of what the viewer may not read: "3 restricted steps", "2 changes to restricted fields"."""
    out: list[dict] = []
    for r in rows:
        fold = r.pop("fold", None)
        if r.get("_placed") and out and out[-1].get("_placed") and out[-1]["who"] == r["who"]:
            out[-1]["_placed"] += 1  # the same one placed it again, straight after: one line
            out[-1]["at"] = r["at"]
            out[-1]["text"] = f"Placed {out[-1]['_placed']} times"
            continue
        if not fold:
            out.append(r)
            continue
        last = out[-1] if out else None
        if last is not None and last.get("_fold") == fold:
            last["hidden"] += 1
        else:
            last = {"at": r["at"], "who": "", "text": "", "hidden": 1, "_fold": fold}
            out.append(last)
        kind, cls = fold
        n = last["hidden"]
        last["text"] = (f"{n} {cls} step{'s' if n != 1 else ''}" if kind == "step"
                        else f"{n} change{'s' if n != 1 else ''} to {cls} fields")
    for r in out:
        r.pop("_fold", None)
        r.pop("_placed", None)
    return out
