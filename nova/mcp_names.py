"""Plain names in an MCP call's arguments (#510): "give ENG-12 to Sarah" instead of ids looked up first. Before a tool runs,
:func:`settled` puts the id of the one record or person meant in place of each name (``nova/naming.py`` says who and what
a name finds). Where several are meant, or none, nothing is written and the call is answered with all of it at once
(:class:`Unsettled`): the two Sarahs, each with the id to call again with.

A record is looked for among those the caller may read, a person among those the page's picker offers for the same field.
Anything else is answered as a name nobody has, in the same words whether or not somebody has it."""

from __future__ import annotations

import re

from . import acting, agent_screens, limits, mcp_address, naming, schema
from .hub import Invalid, NotFound

RECORD = {"type": "string", "maxLength": 300, "pattern": r"\S"}
PERSON = {**RECORD, "description": "a person: their name, their id, or me"}
ID = {**RECORD, "description": "the record: its key (ENG-12), its name or its id"}
MADE = re.compile(r"\$([0-9]{1,3})")  # the record of an earlier change of the same call
IDENT = re.compile(r"[A-Za-z0-9_.-]+")
SHOWN = 10          # of the people or records that fit, how many are named
OFFERED = 12        # so few who may be picked are all named when none of them was


class Unsettled(Invalid):
    """Names that mean several, or nobody: ``problems`` in words, and ``more`` (``matches``), the same as data."""

    def __init__(self, problems: list[str], matches: list[dict]):
        super().__init__("a name here may mean more than one: ask which is meant, then call again with its id" if matches
                         else "a name here is not one that can be used", problems)
        self.kind = "which" if matches else "invalid"
        self.more = {"matches": matches} if matches else {}


def record_prop(hub, targets) -> dict:
    """The JSON Schema of an argument that names a record of one of ``targets``."""
    kinds = [t for t in hub.concrete(targets) if t != "*"]
    return {**RECORD, "description": f"a record: its key, its name or Type/id ({' or '.join(kinds) or 'of any type'})"}


def form_schema(hub, js: dict, fs: list[dict]) -> dict:
    """The JSON Schema of a form's answers, its people and records described as names."""
    props = dict(js["properties"])
    for f in fs:
        if f["type"] in ("member", "reference") and "enum" not in props[f["name"]]:
            t = f.get("target") or ["*"]
            how = PERSON["description"] if f["type"] == "member" else record_prop(hub, [t] if isinstance(t, str) else t)["description"]
            props[f["name"]] = {**props[f["name"]], "description": " ".join(x for x in (props[f["name"]].get("description"), f"({how})") if x)}
    return {**js, "properties": props}


def settled(hub, member: dict, what: str, target: str | None, a: dict, batch=None) -> dict:
    """The arguments of a call (``what`` it does, to which type, workflow or view) with every name in them settled.
    ``batch``: the changes made before it in the same call (``mcp_several.Batch``), whose records go by ``$1``, ``$2``."""
    if member.get("kind") == "service":  # a program sends ids, and is answered as before
        return a
    names = Names(hub, member, batch)
    out = names.call(what, target, dict(a))
    names.done()
    return out


class Names:
    """One call's names: what each means, and all that could not be settled."""

    def __init__(self, hub, member, batch=None):
        self.hub, self.member, self.batch = hub, member, batch
        self.problems: list[str] = []
        self.matches: list[dict] = []

    def done(self) -> None:
        """Every name was settled, or Unsettled with all that were not."""
        if self.problems:
            raise Unsettled(self.problems, self.matches)

    # ------------------------------------------------------------------------ each tool's arguments
    def call(self, what, target, a) -> dict:
        hub = self.hub
        if what == "search" and a.get("about"):
            rt = hub.record_type(target)
            a["about"] = self.record("about", a["about"], [t for f in rt.references if f["rel"] == "subject" for t in f["target"]])
        elif what in ("read", "update", "move", "delete", "change_kind"):
            a["id"] = self.own_id(target, a["id"], under=what == "read")
            if self.problems or what in ("read", "delete"):
                return a
            before = self.before(f"{target}/{a['id']}")
            if before is not None and what == "change_kind" and isinstance(a.get("fields"), dict):
                a["fields"] = self.fields(hub.record_type(a["to"]), a["fields"], {})
            elif before is not None and what != "change_kind":
                a = self.fields(hub.record_type(target), a, before)
        elif what == "create":
            a = self.fields(hub.record_type(target), a, None)
        elif what == "move_to_place":
            a["ref"] = self.record("ref", a["ref"], ["*"])
            rt = hub.record_type(str(a["ref"]).split("/", 1)[0])
            if rt is not None and rt.owner:
                up = rt.field(rt.parent) if rt.parent else None
                a["to"] = self.record("to", a["to"], [*rt.owner["target"], *((up or {}).get("target") or [])])
            a.update({k: self.record(k, a[k], ["*"]) for k in ("after", "before") if a.get(k)})
        elif what == "start":
            wf = hub.workflow(target)[0]
            if a.get("record"):
                a["record"] = self.record("record", a["record"], hub.engine.start_on(wf))
            if isinstance(a.get("input"), dict):
                a["input"] = self.answers(wf.inputs, a["input"])
        elif what == "complete" and isinstance(a.get("output"), dict):
            a["output"] = self.answers(self.asked(str(a["item"])), a["output"])
        elif what == "assign":
            from . import mcp_assign
            a = mcp_assign.settled(self, a)
        elif what in ("add_to_space", "take_out_of_space"):
            from . import mcp_lists
            a = mcp_lists.settled(self, a)
        elif what == "attach":
            a["record"] = self.record("record", a["record"], ["*"])
        elif what in ("comment", "comments"):
            a["record"] = self.record("record", a["record"], ["*"])
            if not self.problems and self.before(a["record"]) is None:
                raise NotFound(f"there is no {a['record']}")
            if not self.problems and what == "comment":
                from . import mcp_comments
                a = mcp_comments.told(self, a)
        elif what in ("drawable", "draw", "redraw"):
            from . import mcp_pictures
            a = mcp_pictures.settled(self, what, a)
        elif what == "view" and a.get("of"):
            a["of"] = self.record("of", a["of"], [hub.view(target).of])
        return a

    def before(self, ref: str) -> dict | None:
        """The record a change is to, as the caller reads it; None where they are not told of it: the call is refused for
        that, with nothing said of who may be named in it."""
        return naming.told(self.hub, self.member, ref)

    def own_id(self, tid: str, said: str, *, under: bool) -> str:
        """The id of the record of type ``tid`` a call is about (with ``under``, or of a type under it)."""
        hub, said = self.hub, mcp_address.record_of(str(said).strip())
        kinds = hub.family(tid) if under else [tid]
        t, _, rid = said.partition("/")
        if rid and t in {tid, *kinds}:
            return rid
        if IDENT.fullmatch(said) and any(naming.told(hub, self.member, f"{k}/{said}") for k in kinds):
            return said
        ref = self.record("id", said, kinds, bare=IDENT.fullmatch(said) is not None)
        return ref.split("/", 1)[1] if "/" in ref else ref

    def fields(self, rt, a: dict, before: dict | None) -> dict:
        """The arguments that are fields of a record: its references first, for the people it may name go by the record it
        is under once they are changed."""
        from . import mcp
        a, fs = dict(a), [f for f in mcp.editable(rt) if a.get(f["name"]) not in (None, "")]
        for f in fs:
            if f["type"] == "reference":
                a[f["name"]] = self.each(a[f["name"]], lambda v, f=f: self.record(f["name"], v, f["target"]))
            elif f["type"] == "table":
                a[f["name"]] = self.rows(f, a[f["name"]], "reference", lambda c, v, w: self.record(w, v, c["target"]))
        people = [f for f in fs if f["type"] == "member" or f["type"] == "table" and any(c["type"] == "member" for c in f["columns"])]
        if not people or self.problems:
            return a
        rec = mcp._values(rt, a, {k: v for k, v in (before or {}).items() if k != "meta"})
        scope = self.hub.scope_to_name_in(rt, rec)
        if scope and not naming.may_be_told(self.hub, self.member, scope):  # who is in it is not theirs to be told either
            raise NotFound(f"there is no {scope}")

        def bound(f):
            return {**f, **({"_team_of": scope} if scope and f.get("form_default") != "me" else {}),   # (who raised it is given no work)
                    **({"_opens": {**rec, "resourceType": rt.id}} if limits.in_use(self.hub) else {})}
        for f in people:
            now = [x for v in schema.get(before or {}, f["path"]) for x in (v if isinstance(v, list) else [v])]
            if f["type"] == "member":
                a[f["name"]] = self.each(a[f["name"]], lambda v, f=f, now=now: self.person(f["name"], v, bound(f), now))
            else:
                a[f["name"]] = self.rows(f, a[f["name"]], "member", lambda c, v, w, now=now: self.person(
                    w, v, bound(c), [r.get(c["name"]) for r in now if isinstance(r, dict)]))
        return a

    def asked(self, item_id: str) -> list[dict]:
        """The fields a task asks its answer in, as its form offers them; none where the item is not the caller's to finish:
        the call is refused for that."""
        eng, item = self.hub.engine, self.hub.db.items.get(item_id)
        if not item or item["kind"] != "task" or acting.is_model(self.member) and acting.why_not(self.hub, self.member, item) or not (
                item.get("claimed_by") == self.member["id"] if item["status"] == "claimed" else
                item["status"] == "open" and eng.eligibility(self.member, item)[0]):
            return []
        run, _, step = eng.step_of(item)
        fs = eng.fields_for(step, run, self.member, item)
        if acting.reads_as_model(self.member):   # those of the record's screens are among them, as it was given them
            fs = [*fs, *agent_screens.fields(eng, self.member, run, step, eng.open_outcomes(run, step, self.member, item) or [""])]
        return [{**f, "_agents": fit} if f["type"] == "member" and f.get("agents") and
                (fit := eng.answer_agents(run, step, f)) is not None else f for f in fs]

    def answers(self, fs: list[dict], given: dict) -> dict:
        """A form's answers (a workflow's inputs, a task's fields)."""
        out = dict(given)
        for f in fs:
            v = out.get(f["name"])
            if v in (None, "") or f["type"] not in ("member", "reference"):
                continue
            t = f.get("target") or ["*"]
            out[f["name"]] = self.each(v, lambda x, f=f, t=t: self.person(f["name"], x, f, None) if f["type"] == "member" else
                                       self.record(f["name"], x, [t] if isinstance(t, str) else list(t)))
        return out

    @staticmethod
    def each(value, settle):
        """``settle`` on a value, or on each of a list of them; what is no text is left for the call to refuse."""
        if isinstance(value, list):
            return [settle(v) if isinstance(v, str) and v.strip() else v for v in value]
        return settle(value) if isinstance(value, str) else value

    @staticmethod
    def rows(f: dict, rows, kind: str, settle):
        cols = [c for c in f["columns"] if c["type"] == kind]
        if not isinstance(rows, list) or not cols:
            return rows
        return [{**row, **{c["name"]: settle(c, row[c["name"]], f"{f['name']} row {n}, {c['name']}") for c in cols
                           if isinstance(row.get(c["name"]), str) and row[c["name"]].strip()}}
                if isinstance(row, dict) else row for n, row in enumerate(rows, 1)]

    # ------------------------------------------------------------------------ one name
    def record(self, where: str, said: str, targets, *, bare: bool = False) -> str:
        """The ``Type/id`` of the record meant. ``bare``: what was said may be an id that nothing has; it is left for the call
        itself to answer."""
        hub, said = self.hub, mcp_address.record_of(str(said).strip())
        people = [t for t in targets if t in hub.member_types()]
        kinds = None if "*" in targets else hub.concrete([t for t in targets if t not in people])
        if self.batch is not None and (m := MADE.fullmatch(said)):
            ref = self.batch.named(int(m.group(1)))
            return ref if kinds is None or ref.split("/", 1)[0] in kinds else \
                self.refuse(where, said, f"({ref}) is not {schema.a_an(self.kind_words(kinds))}")
        if schema.REF_TEXT.fullmatch(said):
            t, _, rid = said.partition("/")
            if people and any(hub.is_a(t, p) for p in people) or kinds is None and hub.record_type(t) is not None or t in (kinds or []):
                return hub.own_ref(said)
            if hub.record_type(t) is not None:  # one of a type above the one it is of, or of another
                ref = hub.resolve_ref(said)
                if ref and ref.split("/", 1)[0] in (kinds or []) and naming.may_be_told(hub, self.member, ref):
                    return ref
                return self.refuse(where, said, f"is not {schema.a_an(self.kind_words(kinds))}: give one of those")
        seen = [t for t in (kinds if kinds is not None else hub.record_types()) if hub.may_read(self.member, t)]
        if IDENT.fullmatch(said):  # its own id, as an answer before gave it
            hits = [f"{t}/{said}" for t in seen if naming.told(hub, self.member, f"{t}/{said}")]
            if len(hits) == 1:
                return hits[0]
        found, more = naming.records_called(hub, self.member, said, seen) if seen else ([], False)
        if more:
            return self.refuse(where, said, "is in the words of too many records to tell which is meant: give its key")
        rows = [self.shown(r) for r in found]
        ours, kinds_of = hub.types_of_members(), hub.member_kind_types()
        rows += [{"ref": hub.member_ref_of(m) if t in ours else f"{t}/{m['id']}", "title": m["name"]} for t in people
                 for kind in [next((k for k, x in kinds_of.items() if x == t), "person")]
                 for m in naming.people_called(said, naming.people_offered(hub, {}) if kind == "person" else [m for m in hub.members(kind) if m["status"] == "active"])]
        if len(rows) == 1:
            return rows[0]["ref"]
        if rows:
            if found:
                hub.db.surviving(lambda: hub.note_list(self.member, found, how="mcp", what="records", text=said))  # told, though the call is undone
            return self.ask(where, said, rows, [f"{r['title']} ({r.get('key') or r['ref']})" for r in rows])
        if bare:
            return said
        other = (hub.find_listed(self.member, said) or {}).get("ref")
        if other and naming.may_be_told(hub, self.member, other):  # a key, of a record of another type
            rt = hub.record_type(other.split("/", 1)[0])
            return self.refuse(where, said, f"is {schema.a_an(schema.mid_sentence(rt.label)) if rt else 'another record'}, not "
                                            f"{schema.a_an(self.kind_words(kinds))}")
        return self.refuse(where, said, f"names no {self.kind_words(kinds)} you may read: search for it, or give its key")

    def person(self, where: str, said: str, f: dict, now) -> str:
        """The id of the person meant, of those a form offers for the field."""
        said = str(said).strip()
        if (mid := said.removeprefix("member:")) in {str(x).removeprefix("member:") for x in now or [] if x}:
            return mid  # who it names already
        return self.one_of(where, said, naming.people_offered(self.hub, f, now))

    def one_of(self, where: str, said: str, among: list[dict]) -> str:
        """The id of the person meant, of ``among``."""
        said = str(said).strip()
        if said.lower() == "me":
            if any(m["id"] == self.member["id"] for m in among):
                return self.member["id"]
            return self.refuse(where, said, "is not someone who may be chosen here" + self.offered(among))
        got = naming.people_called(said, among)
        if len(got) == 1:
            return got[0]["id"]
        near = got or naming.people_near(said, among)
        if near:
            rows = [self.someone(m) for m in near]
            return self.ask(where, said, rows, [f"{r['name']} ({', '.join([r['id'], *r.get('groups', [])])})" for r in rows])
        return self.refuse(where, said, "is nobody who may be chosen here" + self.offered(among))

    # ------------------------------------------------------------------------ what is answered
    def ask(self, where, said, rows, words) -> str:
        self.matches.append({"argument": where, "said": said, "matches": rows[:SHOWN], **({"more": True} if len(rows) > SHOWN else {})})
        some = words[:SHOWN] + (["others"] if len(words) > SHOWN else [])
        self.problems.append(f"{where}: {said!r} may mean {' or '.join(some)}")
        return said

    def refuse(self, where, said, why) -> str:
        self.problems.append(f"{where}: {said[:80]!r} {why}")
        return said

    def offered(self, among) -> str:
        return f": it may be {' or '.join(m['name'] for m in among)}" if 0 < len(among) <= OFFERED else ""

    def someone(self, m: dict) -> dict:
        """A person in an answer: the id no other name is read as, and their groups, which tell two of one name apart."""
        hub = self.hub
        groups = [hub.group_words(r) for r in hub.roles_of(m["id"]) if not hub.role_people_only(r)]
        return {"id": f"member:{m['id']}", "name": m["name"], **({"groups": groups} if groups else {})}

    def shown(self, rec: dict) -> dict:
        ref, key = f"{rec['resourceType']}/{rec['id']}", (rec.get("meta") or {}).get("key")
        with self.hub.reading_as(self.member):
            return {"ref": ref, **({"key": key} if key else {}), "title": self.hub.title(rec)}

    def kind_words(self, kinds) -> str:
        labels = [schema.mid_sentence(rt.label) for t in kinds or [] if (rt := self.hub.record_type(t)) is not None]
        return " or ".join(labels) if 0 < len(labels) <= 4 else "record"
