"""Another permission specification for a space that is there, or for records in no space (#682). Mixed into Hub.

Whoever makes a space picks an approved specification (``nova/specifications.py``). To give it another one later changes who may do what with all
that the space holds, so it is a change like any other to who may do what (``nova/policy.py``): a policy owner who may open the space proposes it,
a second one approves it, and Nova then writes it on the space. The approver may be one who may not open that space. They are told what changes
for whom, and that it is a space they may not open; no title, notice or line of the change names it. The open work of whoever may not finish it
any more goes to others in the same transaction (``Hub.lists_changed``, ``nova/limited_work.py``), and how much that is, is said before.

What records in no space go by, and whoever makes a space, is chosen the same way, for the whole organization (:data:`ORGANIZATION` in place
of a space; ``permission_lines.usual``).
"""
from __future__ import annotations

from . import approved, closed_spaces, flows, permission_lines, schema, specifications, state_moves
from .reach import Reach
from .setup_flow import RULES

KIND = "space_permissions"
ORGANIZATION = "organization"


class SpaceChoiceMixin:
    def permissions_followed(self, ref: str) -> str:
        """The permission specification that the space ``ref`` follows, or records in no space (:data:`ORGANIZATION`)."""
        if ref == ORGANIZATION:
            return permission_lines.usual(self)
        return specifications.followed(self, permission_lines.TYPE, self.records.read(*ref.split("/", 1)))

    def names_one(self, ref: str) -> bool:
        """Whether the space ``ref`` names a space specification, which is then what another is proposed for."""
        return ref != ORGANIZATION and (rt := self.record_type(ref.partition("/")[0])) is not None \
            and specifications.SPACE in specifications.fields_of(rt)

    def followed_choice(self, ref: str) -> str:
        """What a change for ``ref`` is another of: its space specification, else the permission specification it follows."""
        if not self.names_one(ref):
            return self.permissions_followed(ref)
        rtype, _, rid = ref.partition("/")
        return specifications.named(self.record_type(rtype), self.records.read(rtype, rid), specifications.SPACE) or ""

    def lines_of_choice(self, ref: str, to: str) -> str:
        """The permission specification that holds with the choice ``to``."""
        if not to.startswith(specifications.SPACE + "/"):
            return to
        rtype = ref.partition("/")[0]
        rt = self.record_type(rtype)
        data = schema.put({"resourceType": rtype}, specifications.fields_of(rt)[specifications.SPACE]["path"], {"reference": to})
        return specifications.through(self, rt, data, permission_lines.TYPE)

    def named_by_choice(self, ref: str) -> dict[str, str]:
        """What the space specification ``ref`` names now, by kind: a change that waits is of these, and of no others."""
        said = specifications.says(self, ref) or {}
        return {k: schema.ref_of(said.get(name)) or "" for k, name in specifications.NAMES.items()}

    def _space_to_change(self, ref: str) -> tuple:
        """The space, its type and the field that names its space or permission specification; Invalid for anything else."""
        from .hub import Invalid
        rtype, _, rid = ref.partition("/")
        rt, rec = self.record_type(rtype), self.records.read(rtype, rid) if rid else None
        fields = specifications.fields_of(rt) if rt is not None else {}
        f = fields.get(specifications.SPACE) or fields.get(permission_lines.TYPE)
        if f is None or rec is None or self.deleted_mark(rec) is not None:
            raise Invalid("there is no such space now")
        return rt, rec, f

    def space_setup(self, ref: str, to: str, also: dict | None = None) -> tuple[dict, dict]:
        """What the space ``ref`` says of how it works, by field, and what it would say with the permission specification ``to`` and, of the
        workflow and screen specifications, those of ``also`` (by kind; "": none). One that is not said stays, where ``to`` is written for
        the same record specification; else it is the one that is written for the new one, asked where there are several, none where there
        is none. Refused unless all of them are of one record specification."""
        from .hub import Invalid
        rt, rec, f = self._space_to_change(ref)
        fields = specifications.fields_of(rt)
        was = {"resourceType": rt.id, **{g["path"].split(".")[0]: rec[g["path"].split(".")[0]] for g in fields.values() if g["path"].split(".")[0] in rec}}
        now = schema.put(was, f["path"], {"reference": to})
        if specifications.SPACE in fields:
            if not to.startswith(specifications.SPACE + "/") or specifications.says(self, to) is None:
                raise Invalid(f"{f['label']}: choose one that is in force")
            if problems := specifications.fits(self, rt, now):
                raise Invalid("; ".join(problems))
            return was, now
        of = lambda data: specifications.followed(self, specifications.RECORDS, data)   # noqa: E731
        for kind in specifications.REPLACED if specifications.split(self) else ():
            if (g := fields.get(kind)) is None:
                continue
            said = (also or {}).get(kind)
            if said is None:
                if of(was) == of(now):
                    continue
                found = specifications.written_for.written_against(self, kind, of(now))
                if len(found) > 1:
                    raise Invalid(f"name the {schema.mid_sentence(specifications.KINDS[kind].label)}: several in force are written for that record specification")
                said = found[0] if found else ""
            if not said:
                now.pop(g["path"].split(".")[0], None)
                continue
            if said != specifications.named(rt, was, kind) and specifications.says(self, said) is None:
                raise Invalid(f"{g['label']}: choose one that is in force")
            now = schema.put(now, g["path"], {"reference": said})
        if problems := specifications.fits(self, rt, now):
            raise Invalid("; ".join(problems))
        return was, now

    def propose_space_permissions(self, actor: dict, ref: str, to: str, note: str = "", also: dict | None = None,
                                  move: bool | None = None, picked: dict | None = None) -> dict:
        """Propose that the space ``ref``, or records in no space (:data:`ORGANIZATION`), follow the permission specification ``to`` from now
        on; a space, with the workflow and screen specifications of ``also`` (:meth:`space_setup`), all in one change. ``move`` and
        ``picked``: what becomes of the records that would follow another workflow (``state_moves.rows_of_choice``). Another policy owner
        approves it."""
        payload = self.space_permissions_asked(actor, ref, to, also, move, picked)
        was, others, what = payload["was"], payload.get("also") or {}, _what(ref)
        one = self.names_one(ref)
        about = ("who may do what " if to != was else "how things work ") + what[0].removeprefix("who may do what ")
        sort = "space " if one else "permission " if to != was else ""
        return self._policy_propose(actor, KIND, ref, payload, note, f"A change to {about} waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed that {what[1]} another "
                                    f"{sort}specification. "
                                    f"{self.approver_of(RULES, True)} approves it, on that specification's page.", f"/records/{to}")

    def space_permissions_asked(self, actor: dict, ref: str, to: str, also: dict | None = None, move: bool | None = None,
                                picked: dict | None = None) -> dict:
        """What :meth:`propose_space_permissions` would propose, checked as it checks, with nothing written."""
        from .hub import Denied, Invalid
        self._may_propose(actor, KIND)
        if not permission_lines.holds(self, actor, "editor"):   # (a chat that acts for one too)
            raise Denied(f"which permission specification is followed is changed by {self.policy_owners_words()}, in person")
        closed = ref != ORGANIZATION and bool(closed_spaces.why(self, ref))
        if ref != ORGANIZATION and not closed:
            self.read_record(actor, ref, raw=True)   # refused as opening it is
        self._may_follow(ref, to)
        was, what = self.followed_choice(ref), _what(ref)
        one = self.names_one(ref)
        if one and self.kept_from(actor, to):
            raise Invalid("choose a space specification that is in force")
        payload, others = {"to": to, "was": was}, {}
        if one:
            payload["named"] = [self.named_by_choice(to), self.named_by_choice(was)]
        if ref != ORGANIZATION:
            before, after = self.space_setup(ref, to, also)
            rt = self._space_to_change(ref)[0]
            others = {} if one else {k: [specifications.named(rt, after, k) or "", specifications.named(rt, before, k) or ""]
                      for k in specifications.REPLACED if k in specifications.fields_of(rt)}
            others = {k: v for k, v in others.items() if v[0] != v[1]}
        if to == was and not others:
            raise Invalid("that is the one followed now: there is nothing to propose")
        if others:
            payload["also"] = others
        if ref != ORGANIZATION and (groups := state_moves.of_space(self, ref, before, after)):
            if closed:   # nothing of what is there is said to who may not open it, so it stays as it is
                move, picked = False, {}
            if move is None:
                raise Invalid("say what becomes of the records that are there: move them, or leave them as they are")
            if move:
                state_moves.refuse_unmapped(self, actor, groups, picked or {}, _key)
            payload["records"] = state_moves.rows_of_choice(groups, move, picked or {})
        return payload

    def _may_follow(self, ref: str, to: str) -> None:
        from .hub import Invalid
        if ref == ORGANIZATION:
            types, why = [self.record_type(t) for t in self.space_types()], "nobody could make a space that they may open"
        else:
            types, why = [self._space_to_change(ref)[0]], "nobody could open the space"
        if not types:
            raise Invalid("nothing is kept in a space here, so every record goes by Standard")
        one = self.names_one(ref)
        if to.partition("/")[0] != (specifications.SPACE if one else permission_lines.TYPE) or specifications.says(self, to) is None:
            raise Invalid(f"choose a {'space' if one else 'permission'} specification that is in force")
        if not any(permission_lines.opens(self, self.lines_of_choice(ref, to) if one else to, rt) for rt in types):
            raise Invalid(f"it lets nobody view {' or '.join(schema.a_an(schema.mid_sentence(rt.label)) for rt in types)}: {why}")

    def _space_permissions_words(self, row: dict) -> dict:
        name = lambda ref: (specifications.says(self, ref) or {}).get("name") or "one that is not in force"   # noqa: E731
        ref = row["key"]
        where, _, who = _what(ref)
        to, was, also = row["payload"]["to"], row["payload"]["was"], row["payload"].get("also") or {}
        lines = [f"{who} {name(to)} from then on (now {name(was)})"] if to != was else []
        lines += [f"{who} another {schema.mid_sentence(specifications.KINDS[k].label)}" if new else
                  f"{who} no {schema.mid_sentence(specifications.KINDS[k].label)}" for k, (new, _) in also.items()]
        return {"title": f"Change who may do what {where}" if to != was else f"Change what {'a space uses' if ref != ORGANIZATION else 'records in no space use'}", "lines": lines}

    @flows.watching
    def _apply_space_permissions(self, actor: dict, row: dict) -> None:
        from .hub import Denied, Invalid
        ref, to, was = row["key"], row["payload"]["to"], row["payload"]["was"]
        cause, also, before, after, groups = None, row["payload"].get("also") or {}, {}, {}, []
        if not permission_lines.holds(self, actor, "editor"):
            raise Denied(f"which permission specification is followed is approved by {self.policy_owners_words()}, in person")
        self._may_follow(ref, to)
        if self.followed_choice(ref) != was:
            raise Invalid("another specification is followed since this was proposed: propose it again")
        one, old_lines = self.names_one(ref), self.permissions_followed(ref)
        if one and row["payload"].get("named") != [self.named_by_choice(to), self.named_by_choice(was)]:
            raise Invalid("it names other specifications since this was proposed: propose it again")
        if ref != ORGANIZATION:
            rt = self._space_to_change(ref)[0]
            held = self.records.read(*ref.split("/", 1))
            if any((specifications.named(rt, held, k) or "") != old for k, (_, old) in also.items()):
                raise Invalid("the space is set up otherwise since this was proposed: propose it again")
            before, after = self.space_setup(ref, to, {k: new for k, (new, _) in also.items()})
            groups = state_moves.of_space(self, ref, before, after)
        choice = state_moves.choice_of_rows(row["payload"].get("records"))
        if groups and choice is None:
            raise Invalid("there are records now that this change says nothing of: propose it again")
        if ref == ORGANIZATION:
            self.db.set_setting(permission_lines.USUAL, to)
            self.db.data_classes.update({"_id": permission_lines.SCHEME}, {"$set": {"usual": to}})   # (a list: another process reads what holds anew)
        else:
            cause = self._give_space(actor, row, ref, after)
        self._defs_reset()
        self._request_forgets()
        if groups and choice["move"]:
            flows_ = specifications.followed(self, specifications.WORKFLOWS, after) if one \
                else specifications.named(rt, after, specifications.WORKFLOWS)
            state_moves.move(self, actor, groups, choice["map"], _key,
                             {"specification": flows_ or f"{specifications.WORKFLOWS}/none",
                              "version": row["version"]}, cause)
        self.reach_sweep(actor, f"who may do what {_what(ref)[0]} was changed")
        self.lists_changed(self.kept_there(ref), permission_lines.in_force(self, old_lines),
                           permission_lines.in_force(self, self.lines_of_choice(ref, to)), cause)

    def kept_there(self, ref: str) -> dict:
        """The rows of everything the space ``ref`` holds, or of the records in no space (:data:`ORGANIZATION`), as a filter."""
        reach = Reach(self, None)
        return reach.in_no_space() if ref == ORGANIZATION else {"scope": {"$in": reach.under(ref)}}

    def _give_space(self, actor: dict, row: dict, ref: str, after: dict) -> int:
        rt, rec, f = self._space_to_change(ref)
        changed, data = [], dict(rec)
        for g in specifications.fields_of(rt).values():
            name = g["path"].split(".")[0]
            if rec.get(name) != after.get(name):
                changed.append(name)
                data.pop(name, None) if after.get(name) is None else data.update({name: after[name]})
        now = self.records.update(rt.id, rec["id"], data)
        what = "Follows another permission specification" if f["path"].split(".")[0] in changed else "Uses another specification"
        self._write_version(rt, now, approved.HUB, None, comment=f"{what}: a policy owner proposed it, and another approved it")
        return self.track.append(approved.HUB, "record.updated", ref, data={"changed": changed, "asked_by": row["author"], "approved_by": actor["id"]})


def _key(g) -> tuple:
    """Where the state that the records of a group go to is said."""
    return g.type, g.key


def _what(ref: str) -> tuple[str, str, str]:
    """What a change is about, in words that name no space."""
    if ref == ORGANIZATION:
        return "with records in no space", "records in no space follow", "Records in no space, and whoever makes a space, follow"
    return "in a space", "a space follows", "The space follows"
