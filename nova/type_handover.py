"""A module hands a record type of its own over to another module in an upgrade, and the organization keeps its records.

A type that began in one module (a kind of folder only its own documents were kept in) may be of use to every module. The
module's next version says which module has it now, in its ``[module]`` (``pack._gives``), and no longer ships it::

    "requires": ["rooms"],
    "hand_over": [{"to": "rooms", "types": {"Den": "Room"}, "schemes": {"dens": "rooms"}}]

``rooms`` is installed first, as anything a module builds on is, and knows nothing of who gives it a type. The upgrade of the
module that gives (``Hub.upgrade_module``), reviewed by another policy owner like any, does the rest in its one transaction, or
nothing at all:

* the records become the other type's in place, exactly as when a module renames a type of its own (``nova/retype.py``): the same
  ids, keys, versions, links, signatures and history. A key stays what it was; a new record takes the new type's;
* the scheme's lists become the other scheme's, those changed under Settings and those an overlay says alike;
* what the organization says of the type itself (its label, a field of its own) stays said, on the new type's text, and so does what
  other modules add to it;
* every definition in force that names the old type or scheme names the new one, and so does a version of a workflow that work under
  way is on. Each is checked against the track first and sealed after (``<kind>.renamed``), its text as approved beside it (``was``);
* an installed module whose own files name the old type and that has a newer version here is upgraded with it, for its code
  would no longer find the records. It is reviewed first too.

Then who may do what is asked again, for every member: which actions on which types, and how many of the records kept in a
private place they reach. One answer that is not what it was before undoes all of it. Not asked before is what comes new: a type
the other module brought beside the one that takes over, under the same scheme, gets its first lists with it (``_first_lists``).

Refused, in words, before anything is written: a change to one of these definitions or to the scheme's lists that waits for
approval; lists the other scheme already has, unless they are the same; a new type that says something else about who sees its
records, or lacks a field; and a module whose code names the old type with no newer version of it here.

What an organization's overlay says by the old names (its lists, its words for the type) is read by the new ones as long as it says
so (``say_new_names``): it was reviewed as it is, and nothing about it has to be done again.

The core names no type, scheme or module here: everything comes from the module's ``hand_over``."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import definitions
from . import pack as packmod
from . import remarks
from .handover import value_swap, who_sees

# keys of a definition whose value is words for people, or a value records hold: never a type's id, whatever they read
WORDS = {*remarks.PROSE, "label", "plural", "title", "labels", "words", "message", "placeholder", "choices", "empty"}


def _rx(ids) -> re.Pattern | None:
    return re.compile(rf"(?<![\w.-])({'|'.join(map(re.escape, sorted(ids, key=len, reverse=True)))})(?![\w-])") if ids else None


def renamed_data(data, types: dict[str, str], schemes: dict[str, str]):
    """A definition's data with the new type and scheme ids where it names the old: a type as a whole word anywhere but in words for
    people (``["Den"]``, ``type:Den@open``, ``record.of == 'Den'``), a scheme only where one is named (``scheme``, ``record:<scheme>``)."""
    rx = _rx(types)

    def walk(v, key):
        if isinstance(v, dict):
            return {types.get(k, k): x if k in WORDS else walk(x, k) for k, x in v.items()}
        if isinstance(v, list):
            return [walk(x, key) for x in v]
        if not isinstance(v, str):
            return v
        if key == "scheme":
            return schemes.get(v, v)
        if v.startswith("record:") and v[7:] in schemes:
            return "record:" + schemes[v[7:]]
        return rx.sub(lambda m: types[m.group(1)], v) if rx else v
    return walk(data, "")


def renamed_text(source: str, types: dict[str, str], schemes: dict[str, str]) -> str:
    """A definition's text likewise; the very text when it names none of them."""
    if not any(i in source for i in (*types, *schemes)):
        return source
    was = definitions.with_marked(source)
    now = renamed_data(was, types, schemes)
    return source if now == was else remarks.dumps(now)


def _keys(table, names: dict[str, str]):
    """A table with its keys renamed; an entry already under the new name stands, unless it says nothing."""
    if not isinstance(table, dict):
        return table
    return {**{names[k]: v for k, v in table.items() if k in names},
            **{k: v for k, v in table.items() if k not in names and (_says(v) or k not in names.values())}}


def _says(v) -> bool:
    return any(map(_says, v.values())) if isinstance(v, dict) else bool(v)


def renamed_settings(cfg: dict, types: dict[str, str], schemes: dict[str, str]) -> dict:
    """An organization's settings (``Hub.PACK_CONFIG``, as pinned or as an overlay says them) by the new names."""
    def ids(xs):
        return list(dict.fromkeys(types.get(x, x) if isinstance(x, str) else x for x in xs)) if isinstance(xs, list) else xs
    out = dict(cfg)
    if isinstance(out.get("access"), dict) and out["access"].get("schemes"):
        out["access"] = {**out["access"], "schemes": _keys(out["access"]["schemes"], schemes)}
    if isinstance(out.get("organization"), dict) and "shortcuts" in out["organization"]:
        out["organization"] = {**out["organization"], "shortcuts": ids(out["organization"]["shortcuts"])}
    if out.get("subjects"):
        out["subjects"] = [{**s, "type": types.get(s.get("type"), s.get("type"))} for s in out["subjects"]]
    if out.get("data_classes"):
        out["data_classes"] = [{**d, "record_types": ids(d["record_types"])} if d.get("record_types") else d for d in out["data_classes"]]
    for k in ("record_labels", "type_numbers"):
        if out.get(k):
            out[k] = _keys(out[k], types)
    for k in ("portal", "calendar", "events"):
        if out.get(k):
            out[k] = renamed_data(out[k], types, schemes)
    if isinstance(out.get("left_out"), dict) and out["left_out"].get("types"):   # what was left out of the module that had it is not
        kept = [t for t in out["left_out"]["types"] if t not in types]             # said of the one that has it now
        out["left_out"] = {k: v for k, v in {**out["left_out"], "types": kept}.items() if v}
    return out


def names_of(modules) -> tuple[dict[str, str], dict[str, str]]:
    """``({an old type id: its new}, {an old scheme id: its new})``, as these modules hand them over, each all the way (A became B in one
    module and B became C in another: A is C)."""
    types: dict[str, str] = {}
    schemes: dict[str, str] = {}
    for m in modules:
        for x in m.gives:
            types.update(x["types"])
            schemes.update(x["schemes"])
    for table in (types, schemes):
        for old in table:
            seen = {old}
            while table[old] in table and table[old] not in seen:
                seen.add(table[old])
                table[old] = table[table[old]]
    return types, schemes


def say_new_names(pack: packmod.Pack, doc: dict | None = None) -> None:
    """Read what an organization's overlay says by the names its modules have now, where one handed a type over: its settings, its
    own definitions and, of the file it was read from (``doc``), its words for types and what it hands over and leaves out."""
    types, schemes = names_of(pack.modules)
    if not types and not schemes:
        return
    cfg = {k: getattr(pack, k) for k in ("access", "organization", "subjects", "data_classes", "record_labels", "type_numbers",
                                         "portal", "calendar", "events", "left_out")}
    for k, v in renamed_settings(cfg, types, schemes).items():
        setattr(pack, k, v)
    for attr in ("type_sources", "workflow_sources", "block_sources", "action_sources", "view_sources", "gate_sources", "screen_sources"):
        setattr(pack, attr, {(types.get(k, k) if attr == "type_sources" else k): renamed_text(v, types, schemes)
                             for k, v in getattr(pack, attr).items()})
    pack.type_words = _keys(pack.type_words, types)
    if doc is None:
        return
    if isinstance(doc.get("types"), dict):
        doc["types"] = _keys(doc["types"], types)
    if isinstance(doc.get("leave_out"), dict):
        doc["leave_out"] = {k: [t for t in v if t not in types] if k == "types" and isinstance(v, list) else v
                            for k, v in doc["leave_out"].items()}
    if isinstance(doc.get("hand_over"), list):   # the overlay gave it to a module once, which has given it on: that is done
        doc["hand_over"] = [{k: [i for i in v if i not in gone[k]] if k in gone and isinstance(v, list) else v for k, v in x.items()}
                            if isinstance(x, dict) else x for gone in ({"types": types, "schemes": schemes},) for x in doc["hand_over"]]


@dataclass
class GivenTypes:
    """What one upgrade hands over, worked out before anything is written."""
    by: packmod.Pack
    types: dict = field(default_factory=dict)      # old type id -> new
    schemes: dict = field(default_factory=dict)    # old scheme id -> new
    to: dict = field(default_factory=dict)         # old type id -> the module that has the new one
    texts: dict = field(default_factory=dict)      # new type id -> (its text here, whether the organization says something of its own in it)
    along: list = field(default_factory=list)      # the modules upgraded with it, by id

    def text(self, source: str) -> str:
        return renamed_text(source, self.types, self.schemes)


class TypeHandOverMixin:
    # ------------------------------------------------------------------ what is left to hand over
    def types_to_hand_over(self, m: packmod.Pack) -> GivenTypes | None:
        """What the version ``m`` of a module hands over that this organization still has from it, or None: nothing where it was
        handed over already, or where the module came in after it gave the type away."""
        g = GivenTypes(m)
        for x in m.gives:
            for old, new in x["types"].items():
                if old not in self.type_renames() and self._owner_of("type", old) == m.id:
                    g.types[old], g.to[old] = new, x["to"]
            if set(x["types"]) & set(g.types):
                g.schemes.update(x["schemes"])
        return g if g.types else None

    def takes_a_type_over(self, m: packmod.Pack) -> bool:
        """Whether an installed module has a version here, not in force yet, that hands a record type this organization has over to the module
        ``m``. ``m`` is installed first, and who may do what comes with the type: lists of its own would not be the same."""
        for mid in self.installed_modules():
            if not self.db.type_versions.exists({"module": mid}):   # (an organization that is being made: its modules' types are not in yet)
                continue
            try:
                offered = self.offered_module(mid)
                given = offered and self.types_to_hand_over(packmod.load_module(str(offered.folder), run_code=False))
            except (FileNotFoundError, ValueError):   # it does not read, so it is not upgraded to either
                continue
            if given and m.id in given.to.values():
                return True
        return False

    def hand_over_plan(self, m: packmod.Pack) -> dict:
        """For a module's plan, in words: what goes where (``handed_over``), the modules upgraded with it (``along``) and the
        organization's own code that names an old type and goes on as it is (``code_names``), for a person to look at."""
        g = self.types_to_hand_over(m)
        if g is None:
            return {"handed_over": [], "along": [], "code_names": []}
        said = [f"{old} becomes {new}, of the {g.to[old]} module, with its records" for old, new in sorted(g.types.items())]
        said += [f"the access lists of {old} become those of {new}" for old, new in sorted(g.schemes.items())]
        return {"handed_over": said, "along": self._named_by_modules(g)[0], "code_names": self._named_by_own_code(g)}

    def _named_by_modules(self, g: GivenTypes) -> tuple[list[str], list[str]]:
        """``(the installed modules whose files name an old type and that have a newer version here, those whose code names one and that
        have none)``."""
        rx, along, stuck = _rx(g.types), [], []
        for mid in self.installed_modules():
            if mid == g.by.id or mid in g.to.values():
                continue
            m = self._module_unloaded(mid)
            if m is None:
                continue
            files = {p.suffix: "" for p in m.dir.rglob("*")}
            for suffix in files:
                files[suffix] = "\n".join(p.read_text(errors="replace") for p in sorted(m.dir.rglob(f"*{suffix}")) if p.is_file()) \
                    if suffix in (".py", ".json", ".md", ".toml") else ""
            if not any(rx.search(text) for text in files.values()):
                continue
            offered = self.offered_module(mid)
            if offered is not None and packmod.version_key(offered.version) > packmod.version_key(self.module_version(mid)):
                along.append(mid)
            elif rx.search(files.get(".py", "")):
                stuck.append(mid)
        return along, stuck

    def _named_by_own_code(self, g: GivenTypes) -> list[str]:
        """The organization's own code that names an old type: its overlay's scripts, and the code of its blocks and actions."""
        rx, out = _rx(g.types), []
        folder = self.pack.dir / "scripts" if self.pack else None
        for p in sorted(folder.rglob("*.py")) if folder and folder.is_dir() else ():
            if rx.search(p.read_text(errors="replace")):
                out.append(f"the overlay's scripts/{p.relative_to(folder)}")
        for kind in ("block", "action"):
            table, col = self.KINDS[kind]
            for row in self.db[table].find({"status": "active"}, sort=[(col, 1)]):
                if rx.search(str(remarks.raw(row["source"]).get("code") or "")):
                    out.append(f"the {kind} {row[col]}")
        return out

    # ------------------------------------------------------------------ before anything is written
    def _types_ready(self, actor: dict, m: packmod.Pack, alone: str = "") -> GivenTypes | None:
        """What the upgrade to ``m`` hands over, or None when nothing is left to. Reads only; refuses in words what could not be carried
        through."""
        from .hub import Invalid
        g = self.types_to_hand_over(m)
        if g is None:
            return None
        problems = []
        for old, new in sorted(g.types.items()):
            to = g.to[old]
            state = self.module_status(to, sync=False)
            row, theirs = self._active_row("type", old), self._active_row("type", new)
            if state["state"] != "running":
                problems.append(f"the {to} module is not running here ({state['why'] or 'it is not installed'})")
            elif theirs is None or self._owner_of("type", new) != to:
                problems.append(f"the type {new} is not in use here as the {to} module has it")
            elif self.former_types(new):
                problems.append(f"{new} took over the records of {self.former_types(new)[0]} already: a type takes over one other")
            elif row is not None:
                text, own = self._text_taken_on(g, old, row, theirs)
                g.texts[new] = (text, own)
                problems += self._says_otherwise(g, old, new, row["source"], text)
        problems += self._waits_on(g)
        for old, new in sorted(g.schemes.items()):
            theirs = [t for t, rt in self.record_types().items() if rt.scheme == new]
            if self.scheme_lists(old) != (lists := self.scheme_lists(new)) and (any(lists.values()) or self.db.records.exists({"type": {"$in": theirs}})):
                problems.append(f"the scheme {new} has access lists or records of its own, and its lists are not those of {old}: make "
                                f"them the same first")
        along, stuck = self._named_by_modules(g)
        problems += [f"the code of the {x} module names {', '.join(sorted(g.types))}, and there is no newer version of it here: add one "
                     f"first, or remove the module" for x in stuck]
        if problems:
            raise Invalid(f"the {m.id} module {m.version} hands a record type over to another module, and that cannot be done as things "
                          f"are here", problems)
        for mid in along:   # (each is checked again as it is upgraded: here so that nothing is begun without its review)
            self._require_code_review(actor, self._module_target(mid)[1], self._module_digest(mid), alone)
        g.along = along
        return g

    def _text_taken_on(self, g: GivenTypes, old: str, row: dict, theirs: dict) -> tuple[str, bool]:
        """The new type's text for this organization, and whether it says something of its own in it: the module's that has it now, with
        what the organization says of the old type otherwise than the module that gives it did, and what other modules add."""
        shipped = self.db.type_versions.find_one({"type_id": old, "module": g.by.id, "approved_by": {"$ne": None}}, sort=[("version", -1)])
        own = definitions.own_data(g.text(row["source"]))
        was = definitions.own_data(g.text(shipped["source"])) if shipped else {}
        text = definitions.own_data(theirs["source"])
        said = {k: v for k, v in own.items() if k != remarks.REMARK and v != was.get(k) and v != text.get(k)}
        gone = [k for k in was if k not in own and k in text]
        merged = {k: v for k, v in {**text, **said}.items() if k not in gone}
        src = definitions.keep_others(remarks.dumps(merged), theirs["source"], "")
        have = definitions.added_by(src)
        for mid, fragment in definitions.additions(g.text(row["source"])):
            if mid not in have:
                src = definitions.extend(src, mid, fragment)
        return src, bool(said or gone)

    def _says_otherwise(self, g: GivenTypes, old: str, new: str, was: str, text: str) -> list[str]:
        """Why records of the old type could not stand as they are under the new type's text, seen by whoever sees them now."""
        out = []
        now, then = who_sees(definitions.own_without_others(g.text(was), "")), who_sees(definitions.own_without_others(text, ""))
        differ = sorted(k for k in {*now, *then} if now.get(k) != then.get(k))
        private = (then.get("members") or {}).get("restricted")
        if "members" not in now and private and private not in {f["name"] for f in remarks.loads(was).get("field") or []}:
            differ.remove("members")   # it only lets a record say from now on that it is private: none does yet
        said = {now["members"][k] for k in ("field", "restricted", "roles") if now["members"].get(k)} if "members" in now and "members" not in then else set()
        if said:
            differ.remove("members")   # each record stays limited to those its fields said (``limits._limits_as_said``)
        if differ:
            out.append(f"{new} does not say the same as {old} about who sees its records ({', '.join(differ)}): others could see them")
        fields = {f["name"]: f.get("type", "string") for f in remarks.loads(text).get("field") or []}
        lost = sorted(f["name"] for f in remarks.loads(was).get("field") or []
                      if fields.get(f["name"]) != f.get("type", "string") and not (f["name"] in said and f["name"] not in fields))
        if lost:
            out.append(f"{new} has not every field {old} has, of the same type ({', '.join(lost)})")
        return out

    def _waits_on(self, g: GivenTypes) -> list[str]:
        """What waits for an approval and was written against the old names."""
        out, mine = [], {*g.types, *g.types.values()}
        for kind, (table, col) in self.KINDS.items():
            for row in self.db[table].find({"status": "proposed"}, sort=[col, "version"]):
                if kind == "type" and row[col] in mine or g.text(row["source"]) != row["source"]:
                    out.append(f"version {row['version']} of the {kind} {row[col]} waits for approval: approve or decline it first")
        out += [f"retiring the type {t} waits for approval: approve or withdraw that first" for t in sorted(mine)
                if self.db.get_setting(f"retire_request:type:{t}")]
        for r in self.leave_out_requests():
            if {("type", t) for t in mine} & {(r["kind"], r["id"]), *map(tuple, r.get("with") or [])}:
                out.append(f"not using the {r['kind']} {r['id']} here waits for approval: approve or withdraw that first")
        lists = {f"scheme:{s}" for s in (*g.schemes, *g.schemes.values())}
        named = value_swap({**g.types, **g.schemes})
        for row in self.db.policy_changes.find({"status": "proposed"}):
            if row["key"] in lists or named(row["payload"]) != row["payload"]:
                out.append(f"a change under Settings ({row['kind']} {row['key']}) waits for approval: approve or decline it first")
        return out

    # ------------------------------------------------------------------ who may do what
    def _who_may_now(self, g: GivenTypes) -> dict[str, dict]:
        """What each active member may do with the records of each type, and how many of them they reach, by the names as they are
        after: what must be the same after as before. What may be done with the type that takes over is asked only after:
        ``_types_ready`` has seen that nobody had anything of it that the other's lists do not say. So is a type of ``_first_lists``."""
        from .hub import SCHEME_RELATIONS
        types = list(self.record_types())
        every, out = {t: self.db.records.count({"type": t}) for t in types}, {}
        done = all(self._active_row("type", old) is None for old in g.types)
        later = set() if done else {*g.types.values(), *self._first_lists(g, every)}
        for m in self.members():
            if m["status"] != "active":
                continue
            here, may = self.reach(m), {}
            for t in types:
                new, limit = g.types.get(t, t), here.filter(t)
                if t not in later:
                    may[new] = sorted([a for a in SCHEME_RELATIONS if self.allowed(m, a, ("type", t))] + ["limit"] * bool(self.may(m, "limit", t)))
                # (of every type, one nobody can be kept out of too: what is kept in it may be closed to somebody after)
                may[f"{new}, reached"] = may.get(f"{new}, reached", 0) + (self.db.records.count({"$and": [{"type": t}, limit]}) if limit else every[t])
            out[m["id"]] = {"name": m["name"], **may}
        return out

    def _first_lists(self, g: GivenTypes, every: dict[str, int]) -> set[str]:
        """The types that get their first lists from the hand-over: each came with the module that takes a type over, under the scheme
        that type is in, whose lists are empty, and there is no record of it (``every``: how many of each type). What the lists let people do
        from then on takes nothing from anybody and opens nothing that is there. A type of which one of these does not hold is compared as
        any other."""
        rts = self.record_types()
        come = {(self._owner_of("type", new), rts[new].scheme) for new in g.types.values() if new in rts and rts[new].scheme in g.schemes.values()}
        bare = {scheme for _, scheme in come if not any(self.scheme_lists(scheme).values())}
        return {t for t, rt in rts.items() if rt.scheme in bare and not every[t] and (self._owner_of("type", t), rt.scheme) in come}

    def _same_as_before(self, g: GivenTypes, before: dict[str, dict]) -> None:
        """Raises when who may do what is not what it was (``before``): the transaction around it then undoes everything. A type
        the new version no longer has is not asked about: it had no records (``_check_upgrade_keeps``)."""
        from .hub import Invalid
        now, here = self._who_may_now(g), {"name", *self.record_types()}
        differ = [f"{may['name']}: {t}: {was}, and it would be {now.get(mid, {}).get(t)}" for mid, may in sorted(before.items())
                  for t, was in sorted(may.items()) if t.partition(",")[0] in here and now.get(mid, {}).get(t) != was]
        if differ:
            raise Invalid(f"the {g.by.id} module {g.by.version} would change who may do what, so nothing was changed", differ[:20])

    # ------------------------------------------------------------------ within the upgrade's transaction
    def _hand_types_over(self, actor: dict, g: GivenTypes, cause: int) -> dict:
        """The types, their records, their schemes and all that names them. Returns ``{new type id: how many records}``."""
        root = self.track.append(actor, "types.handed_over", f"module:{g.by.id}", cause=cause, data={
            "types": dict(g.types), "schemes": dict(g.schemes), "to": dict(g.to),
            "lists": {new: self.scheme_lists(old) for old, new in g.schemes.items()}})
        born = [f"{t}/{r['id']}" for t in g.types.values() for r in self.db.records.find({"type": t}, fields=["id"])]
        if born:   # signed under this name from the start: never read by the older one (``_first_named``)
            self.db.set_setting(self.BORN_AS, sorted({*(self.db.get_setting(self.BORN_AS) or []), *born}))
        self._move_schemes(g)
        for old, new in sorted(g.types.items()):
            src, own = g.texts.get(new, (None, False))
            if src is not None and not remarks.same_meaning(src, self._active_row("type", new)["source"]):
                v = self._put_version(actor, "type", new, src, f"What was {old} of the {g.by.id} module: what is said of it here stays", "" if own else g.to[old],
                                      root, "type.upgraded")
                if own:   # kept beside it: what the organization ran, which its overlay may give back later (``_said_here``)
                    self.db.type_versions.set(f"{new}@{v}", {"was": {"id": old, "source": self._active_row("type", old)["source"], "joined": True}})
        self._name_anew(actor, g, root)
        counted = self.retype_records(actor, {new: old for old, new in g.types.items()}, root)
        for old, new in sorted(g.types.items()):
            if self._active_row("type", old) is not None:
                self._retire_replaced(actor, old, new, f"The {g.to[old]} module has it as {new}")
        self._settings_named_anew(g)
        say_new_names(self.pack)
        self._defs_reset()
        self._directives_reset()
        return counted

    def _move_schemes(self, g: GivenTypes) -> None:
        """Every entry of an old scheme's lists is the new one's, and the old scheme is gone."""
        for old, new in g.schemes.items():
            entries = self.authz.read(obj=f"scheme:{old}")
            if entries:
                self.authz.write([(f"scheme:{new}", rel, sub) for _, rel, sub in entries])
                self.authz.delete(entries)
            self.db.data_classes.delete({"_id": old})
        self.db.set_setting(self.SCHEME_RENAMES, {**{k: g.schemes.get(v, v) for k, v in self.scheme_renames().items()}, **g.schemes})
        self._forget_renames()
        self._defs_reset()

    def _name_anew(self, actor: dict, g: GivenTypes, root: int) -> None:
        """Each definition in force, and each version of a workflow that work under way is on, by the new names."""
        used = {(r["workflow_id"], r["version"]) for r in self.db.runs.find({"status": "running"}, fields=["workflow_id", "version"])}
        for kind, (table, col) in self.KINDS.items():
            for row in self.db[table].find({"status": {"$in": ["active", "retired"]}}, sort=[col, "version"]):
                if kind == "type" and row[col] in g.types or not (row["status"] == "active" or kind == "workflow" and (row[col], row["version"]) in used):
                    continue
                src = g.text(row["source"])
                if src != row["source"]:
                    self._row_renamed(actor, kind, row, row[col], src, root)
        self._defs_reset()

    def _settings_named_anew(self, g: GivenTypes) -> None:
        """What the organization set, where it names an old type or scheme."""
        db = self.db
        for key in ("pack_config",):
            cfg = db.get_setting(key)
            if cfg:
                db.set_setting(key, renamed_settings(cfg, g.types, g.schemes))
        for key in ("organization", "organization_local"):
            one = db.get_setting(key)
            if one:
                db.set_setting(key, renamed_settings({"organization": one}, g.types, g.schemes)["organization"])
        local = self.access_local()
        if g.schemes:   # what is kept as changed here: where the lists as they are differ from what the overlay says
            says = ((db.get_setting("pack_config") or {}).get("access") or {}).get("schemes") or {}
            mine = {k: v for k, v in (local.get("schemes") or {}).items() if k not in g.schemes and k not in g.schemes.values()}
            for new in g.schemes.values():
                changed = {a: groups for a, groups in self.scheme_lists(new).items() if groups != sorted((says.get(new) or {}).get(a) or [])}
                mine.update({new: changed} if changed else {})
            db.set_setting("access_local", {**local, "schemes": mine})
        held = dict(db.get_setting(self.OVERRIDES, {}) or {})
        for old, new in g.types.items():
            if held.pop(f"type:{old}", None):
                held[f"type:{new}"] = {"module": g.to[old], "module_version": self.module_version(g.to[old]),
                                       **self._text_against(self._module_text(g.to[old], "type", new) or "")}
        db.set_setting(self.OVERRIDES, held)
        swap = value_swap(g.types)
        for m in db.members.find({}):
            prefs = m.get("prefs") or {}
            if swap(prefs) != prefs:
                db.members.set(m["_id"], {"prefs": swap(prefs)})

    def _said_here(self, kind: str, row: dict) -> str:
        """What the organization says in a definition in force, by the names of now: of a type that took another's records over, the text
        it had for that one, not the text made of it and of the module's."""
        was = (row.get("was") or {}) if kind == "type" else {}
        return renamed_text(was["source"], *names_of(self.pack.modules)) if was.get("joined") else row["source"]

    def _nothing_new(self, kind: str, row: dict, src: str) -> bool:
        """Whether an overlay's text is the one a type in force was made of when it took another's records over: it changes nothing then,
        and is not proposed over what the type also says since."""
        return bool((row.get("was") or {}).get("joined")) and remarks.same_meaning(
            self._own_text(self._said_here(kind, row), ""), self._own_text(src, ""))
