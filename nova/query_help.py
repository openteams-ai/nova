"""Help with writing a query (``nova/query.py``): what may come next at the cursor, a query as the rows of a form and the
rows as a query again, and a list's filters as a query.

Everything offered is what the reader may read, found as the query itself is resolved: a type or a field they may not read
is never offered, and a query that names one is answered as one that names nothing (no suggestion, no word about it). What
is offered is text of the language; nothing here runs a query.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field as dfield

from . import listing, query, schema, state_keys, visibility
from .person_paths import BY_NAME, EVERY, members_type

OFFERED = 60           # suggestions at most (the list scrolls)
RECORDS_OFFERED = 8    # records named among them
MAX_ROWS = 20          # conditions a form holds

KINDS = {"string": "text", "choice": "one of a list", "boolean": "yes or no", "number": "number", "decimal": "number",
         "date": "date", "datetime": "date and time", "member": "person", "reference": "record"}
SAID = {"type": "the kind of record", "key": "its key", "state": "where it is in its workflow",
        "due": "when it is due", "finished": "whether the work on it is finished", "updated": "when it last changed",
        "text": "words anywhere in it"}
# the operators, in the order they are offered: as written, in words, and of which kinds
EQUAL = [("=", "is"), ("!=", "is not"), ("in", "is one of"), ("not in", "is none of")]
ORDERED = [("=", "is"), ("!=", "is not"), (">=", "is at least"), ("<=", "is at most"), (">", "is more than"), ("<", "is less than")]
DATED = [(">=", "is on or after"), ("<=", "is on or before"), ("=", "is on"), ("!=", "is not on"), (">", "is after"), ("<", "is before")]
FILLED = [("is empty", "is empty"), ("is not empty", "is filled in")]
FOLDER = [("in folder", "is directly in"), ("under", "is anywhere under")]
DAYS = [("today", "the date today"), ("today - 7d", "a week ago"), ("startOfWeek()", "Monday of this week"),
        ("startOfMonth()", "the first of this month"), ("endOfMonth()", "the last of this month")]
MOMENT = re.compile(r"(?:today|(?:startOfWeek|startOfMonth|endOfMonth)\(\)|\d{4}-\d{2}-\d{2})(?:\s*[+-]\s*\d{1,4}\s*[dwmy])?")


def operators(kind: str, many: bool = False, name: str = "") -> list[tuple[str, str]]:
    """The operators that fit a field, each as written and in words."""
    if name == "type":
        return [("=", "is"), ("in", "is one of")]
    if name in ("key", "state"):
        return EQUAL
    if name == "updated":
        return DATED
    if many:
        return [("=", "has"), ("!=", "does not have"), ("in", "has one of"), ("not in", "has none of"), *FILLED]
    return ((DATED if kind in ("date", "datetime") else ORDERED if kind in ("number", "decimal") else
             EQUAL[:2] if kind == "boolean" else EQUAL) + FILLED)


# ------------------------------------------------------------------------------------------------ what may come next
@dataclass
class Item:
    """One thing that may come next: ``put`` is the text that takes the place of what is typed, ``words`` what it is called
    and ``note`` what it is."""
    put: str
    words: str
    note: str = ""


@dataclass
class Suggestions:
    """What may come at the cursor: each ``Item`` takes the place of the text from ``start`` to ``end``."""
    start: int
    end: int
    items: list = dfield(default_factory=list)


def _place(toks) -> tuple[str, str | None]:
    """``(what comes after these tokens, the field it is about)``."""
    want, name = "field", None
    for kind, val, _, raw in toks:
        low = raw.lower() if kind == "word" else ""
        if want == "field":
            if low == "not" or val == "(":
                continue
            if low == "under":
                want = "folder"
            elif low == "in":
                want = "folder word"
            elif low == "order":
                want = "by"
            elif kind == "word" and low not in query.KEYWORDS - {"empty", "folder"}:
                want, name = "operator", raw
            else:
                return "", None
        elif want == "folder word":
            if low != "folder":
                return "", None
            want = "folder"
        elif want == "folder":
            want = "join"
        elif want == "operator":
            if low == "is":
                want = "empty"
            elif low == "not":
                want = "in"
            elif low == "in":
                want = "list"
            elif val == "~":
                want = "words"
            elif val in ("==", "!=", "<", "<=", ">", ">="):
                want = "value"
            else:
                return "", None
        elif want == "in":
            want = "list"
        elif want == "empty":
            want = "join" if low == "empty" else "empty" if low == "not" else ""
        elif want == "list":
            if val != "(":  # a function that gives the list
                want = "join"
            else:
                want = "list value"
        elif want == "words":
            want = "join"
        elif want == "value":
            want = "join"
        elif want == "list value":
            want = "next value"
        elif want == "next value":
            want = "list value" if val == "," else "join" if val == ")" else want
        elif want == "join":
            if low in ("and", "or"):
                want = "field"
            elif low == "order":
                want = "by"
            elif val not in ("(", ")", "+", "-", "*", "/") and kind not in ("shift", "num", "str"):
                return "", None  # not something a finished condition goes on with
        elif want == "by":
            want = "sort"
        elif want == "sort":
            want = "direction"
        elif want == "direction":
            want = "sort" if val == "," else "direction" if low in ("asc", "desc") else ""
            if low in ("asc", "desc"):
                name = "done"
        if not want:
            return "", None
    return want, name


def _scope(hub, member, toks) -> list:
    """The types a query's tokens name (``type = X``, ``type in (X, Y)``), those the reader may read. A name that is no type
    to them names none."""
    said: list[str] = []
    for i, (kind, _, _, raw) in enumerate(toks):
        if kind != "word" or raw.lower() != "type" or i + 1 >= len(toks):
            continue
        if toks[i + 1][1] == "==" and i + 2 < len(toks):
            said.append(_plain(toks[i + 2]))
        elif toks[i + 1][3].lower() == "in" and i + 2 < len(toks) and toks[i + 2][1] == "(":
            for t in toks[i + 3:]:
                if t[1] == ")":
                    break
                if t[1] != ",":
                    said.append(_plain(t))
        break
    out = []
    for text in said:
        rt = query.find_type(hub, member, text)
        if rt is None:
            return []
        if rt not in out:
            out.append(rt)
    return out


def _plain(tok) -> str:
    return tok[3][1:-1] if tok[0] == "str" and tok[3][:1] in "'\"" else tok[3]


def shared_fields(hub, member, types: list) -> list[dict]:
    """The fields a query over ``types`` may name: those every one of them has, of one kind, that the reader may read."""
    if not types:   # whom every record names
        return [dict(f) for f in EVERY]
    out = []
    per = [{f["name"]: f for f in listing.filterable(hub, member, rt)} for rt in types]
    for name, f in per[0].items():
        if all(name in p and (p[name]["type"], bool(p[name].get("list"))) == (f["type"], bool(f.get("list"))) for p in per) \
                and query.NAME.fullmatch(name) and name.lower() not in query.KEYWORDS and name.lower() not in query.NOT_YET \
                and (name.lower() not in SAID or name in query.OWN_FIRST):   # (their own field so named is the one a query means)
            out.append(f)
    return out


def _followed(hub, member, types: list, name: str) -> list[tuple[str, dict]]:
    """``(owner.name, the field name)`` of each field a query may follow the reference ``owner``, or the person, to."""
    head = name.partition(".")[0]
    ref = listing._find(types[0], head) if len(types) == 1 else None
    target = hub.record_type(ref["target"][0]) if ref is not None and len(ref.get("target") or []) == 1 else \
        members_type(hub.record_type) if head in BY_NAME or ref is not None and ref["type"] == "member" else None
    if target is None:
        return []
    c = query.Resolver(hub, member, types)
    return [(f"{head}.{f['name']}", f) for f in target.fields if query.NAME.fullmatch(f["name"]) and c.has(f"{head}.{f['name']}")]


def _field(hub, member, types: list, name: str) -> dict | None:
    """What a query knows ``name`` as: ``{"type", "list", ...}``; None: nothing the reader may ask of."""
    low = name.lower()
    if low in query.BUILTIN and low in query.OWN_FIRST:   # the types' own field so named, where each has one
        own = next((f for f in shared_fields(hub, member, types) if f["name"] == name), None)
        return own or {"name": low, "type": query.OWN_FIRST[low]["type"], "built_in": True}
    if low in SAID:
        return {"name": low, "type": "datetime" if low == "updated" else "string", "built_in": True}
    if "." in name:
        return next((f for n, f in _followed(hub, member, types, name) if n == name), None)
    return next((f for f in shared_fields(hub, member, types) if name in (f["name"], f["path"])), None)


def suggest(hub, member, src: str, pos: int) -> Suggestions:
    """What may come at ``pos`` of the query ``src``, for ``member``."""
    pos = min(max(pos, 0), len(src))
    before = src[:pos]
    toks = query.tokens(before)
    end = toks[-1][2] + len(toks[-1][3]) if toks else 0
    part, start = "", pos
    if before[end:].strip():  # something the language cannot read yet: a quote still open, or no part of it
        at = end + len(before[end:]) - len(before[end:].lstrip())
        if before[at:] == "." and at == end and toks and toks[-1][0] == "word":  # owner. : a field of what it names comes next
            part, start = toks[-1][3] + ".", toks[-1][2]
            toks = toks[:-1]
        elif before[at] in "'\"":
            part, start = before[at + 1:], at
        else:
            return Suggestions(pos, pos)
    elif toks and end == pos and (toks[-1][0] in ("word", "num") or toks[-1][0] == "str" and toks[-1][3][0] not in "'\""):
        part, start = toks[-1][3], toks[-1][2]
        toks = toks[:-1]
    full = next((t for t in query.tokens(src) if t[2] == start and part), None)
    stop = max(full[2] + len(full[3]), pos) if full else pos
    want, name = _place(toks)
    types = _scope(hub, member, query.tokens(src))
    items = _items(hub, member, types, want, name, part, quoted=start < pos and src[start] in "'\"")
    # a space before what is put in, when it would run into what is there, and one after it to go on from
    lead = " " if not part and before and not before[-1].isspace() and before[-1] not in "([" and want != "next value" else ""
    tail = "" if want == "list value" or src[stop:stop + 1].isspace() or src[stop:stop + 1] in (")", ",") else " "
    return Suggestions(start, stop, [Item(lead + i.put + ("" if i.put.endswith(("(", '~ "')) else tail), i.words, i.note)
                                     for i in items[:OFFERED]])


def _items(hub, member, types, want: str, name: str | None, part: str, quoted: bool) -> list[Item]:
    low = part.strip().lower()

    def fits(*texts) -> bool:
        return not low or any(str(t).lower().startswith(low) or f" {low}" in str(t).lower() for t in texts)

    def words(pairs) -> list[Item]:
        return [Item(put, put, note) for put, note in pairs if fits(put)]
    if quoted and want not in ("value", "list value", "folder"):
        return []
    if want in ("field", "sort"):
        if "." in part:
            found = [(n, f) for n, f in _followed(hub, member, types, part) if n.lower().startswith(low)]
        else:
            found = [(f["name"], f) for f in shared_fields(hub, member, types) if fits(f["name"], f["label"])]
        if want == "sort":
            found = [(n, f) for n, f in found if f["type"] in listing.SORT_TYPES and not f.get("list")]
        found.sort(key=lambda x: not x[0].lower().startswith(low))
        named = [] if "." in part else [Item(n, n, SAID[n]) for n in SAID if fits(n) and not (want == "sort" and n == "text")
                                        and not (n == "type" and types) and n not in {x for x, _ in found}]
        fields = [Item(n, n, f"{f['label']}, {KINDS[f['type']]}" if f["label"].lower() != n.lower() else KINDS[f["type"]])
                  for n, f in found]
        more = words([("in folder", "what a folder holds"), ("under", "a folder and every level below it"), ("NOT", "")]) \
            if want == "field" and part else []
        # with no type yet, the type comes first; once it is named, its own fields do
        return (fields + named if types else named + fields) + more
    if want == "operator":
        f = _field(hub, member, types, name or "")
        if f is None:
            return []
        if f["name"] == "text" and f.get("built_in"):
            return [Item('~ "', "~", "has the words")] if not part else []
        ops = operators(f["type"], bool(f.get("list")), f["name"] if f.get("built_in") else "")
        return [Item(op + (" (" if op.endswith("in") else ""), op, note) for op, note in ops if fits(op)]
    if want in ("value", "list value"):
        return _values(hub, member, types, name or "", part)
    if want == "next value":
        return [Item(",", ",", "another value"), Item(")", ")", "the end of the list")] if not part else []
    if want == "list":
        return [Item("(", "(", "the values, with commas between them")] if not part else []
    if want == "in":
        return [Item("in (", "in", "is none of")] if fits("in") else []
    if want == "empty":
        return words([("empty", ""), ("not empty", "")])
    if want == "folder word":
        return words([("folder", "what it holds directly")])
    if want == "folder":
        return _records(hub, member, _holders(hub, member), part)
    if want == "join":
        return words([("AND", "both must hold"), ("OR", "either may hold"), ("ORDER BY", "the order of the results")])
    if want == "by":
        return words([("BY", "")])
    if want == "direction":
        return words([("DESC", "high to low, newest first"), ("ASC", "low to high")]) if name != "done" else []
    return []


def state_words(hub, member, types) -> list[str]:
    """The words of every state the records of ``types`` (all the member may read, with none) can be in."""
    some = types or readable(hub, member)
    flows = state_keys.Flows(hub, member, [t for rt in some for t in hub.family(rt.id)])
    return list(dict.fromkeys(words for _, words, _, _ in flows.options([*some])))


def _values(hub, member, types, name: str, part: str) -> list[Item]:
    """The values a field may be compared with, those that fit what is typed."""
    f = _field(hub, member, types, name)
    if f is None:
        return []
    low = part.strip().lower()

    def pick(pairs) -> list[Item]:  # (as written, in words, what it is)
        got = [(put, words, note) for put, words, note in pairs if put is not None
               and (not low or low in str(words).lower() or low in str(put).lower())]
        got.sort(key=lambda x: not str(x[1]).lower().startswith(low))
        return [Item(*x) for x in got]
    if f.get("built_in") and f["name"] not in query.OWN_FIRST:
        if f["name"] == "type":
            return pick([(type_word(hub, member, rt), rt.label, "") for rt in readable(hub, member)])
        if f["name"] == "state":
            return pick([(query.word(s), s, "") for s in state_words(hub, member, types)])
        if f["name"] == "updated":
            return pick([(d, d, note) for d, note in DAYS])
        if f["name"] == "key" and low:
            return _records(hub, member, [], part, by_key=True)
        return []
    if f["type"] in ("date", "datetime"):
        return pick([(d, d, note) for d, note in DAYS])
    if f["type"] == "boolean":
        return pick([("true", "true", "yes"), ("false", "false", "no")])
    if f["type"] == "choice":
        return pick([(query.word(c), w, "") for c, w in choices_of(hub, member, types, f)])
    if f["type"] == "member":
        return pick([("me", "me", "you"), *people(hub)])
    if f["type"] == "reference":
        members = hub.member_types()
        named = pick([(query.word(ref), name, "") for ref, name in hub.members_offered(f)])
        kin = [t for t in hub.concrete(f.get("target") or []) if t != "*" and t not in members]
        return named + (_records(hub, member, kin, part) if kin else [])
    if f.get("people"):
        return pick([("myGroups()", "myGroups()", "the groups you are in")])
    return []


def choices_of(hub, member, types, f: dict) -> list[tuple[str, str]]:
    """A choice field's values, each as it is kept and as a page says it; a status also offers the documents being revised
    to who may write them, as the list's filter does."""
    from . import views
    rt = types[0] if types else None
    if rt is not None and rt.lifecycle and f["path"] == rt.lifecycle["path"] and any(g is f for g in rt.fields):
        words = state_keys.Flows(hub, member, [k for t in types for k in hub.family(t.id)]).words()
        out = [(s, words.get(s) or t.state_label(s)) for t in types for s in views.list_states(hub, t, member)]
        if rt.lifecycle.get("in_use") and rt.lifecycle.get("revising") and hub.may_write(member, rt.id):
            out.append((listing.REVISING_WORDS[0], "Being revised"))
        return list(dict(out).items())
    return [(str(c), schema.choice_label(f, c)) for c in f.get("choices") or []]


def people(hub) -> list[tuple[str, str, str]]:
    """The people on the team, by name, or by id where two share one."""
    team = [m for m in hub.members("person") if m["status"] == "active"]
    names = [m["name"].lower() for m in team]
    return [(query.word(m["name"] if names.count(m["name"].lower()) == 1 else m["id"]), m["name"], "") for m in team]


def readable(hub, member) -> list:
    """The record types the reader may ask for, in the order the records page has them."""
    return [rt for t, rt in hub.record_types().items() if hub.may_read(member, t)]


def type_word(hub, member, rt) -> str:
    """A type as a query names it: by its label, or by its id where the label is another type's too."""
    return query.word(rt.label if query.find_type(hub, member, rt.label) is rt else rt.id)


def _holders(hub, member) -> list[str]:
    """The types whose records hold others (a folder, a space, a project), those the reader may read."""
    kept = {t for rt in readable(hub, member) if rt.owner and not rt.owner.get("hidden") for t in rt.owner["target"]}
    return [t for t in hub.concrete(sorted(kept)) if t != "*" and hub.record_type(t) and hub.may_read(member, t)]


def _records(hub, member, kin: list[str], part: str, by_key: bool = False) -> list[Item]:
    """The records that fit what is typed (the latest, with nothing typed), as the reader sees them, each by its key."""
    kin = [t for t in kin if hub.may_read(member, t)] or (query.types_of_any(hub, member) if by_key else [])
    if not kin:
        return []
    found: dict[str, dict] = {}
    text = part.strip()[:200]
    if text:
        hit = hub.find_listed(member, text)
        if hit and hit.get("ref") and hit["ref"].split("/", 1)[0] in kin:
            rec = hub.records.read(*hit["ref"].split("/", 1))
            rec = hub.face_of(member, rec) if rec else None
            if rec:
                found[hit["ref"]] = {**rec, "resourceType": hit["ref"].split("/", 1)[0], "id": hit["ref"].split("/", 1)[1]}
    if not (by_key and found):
        try:
            rows = hub.search_records(member, kin, text=text or None, limit=RECORDS_OFFERED, as_seen=True, max_ms=hub.search_ms())
        except query.TooCostly:  # help that comes late is none
            rows = []
        for r in rows:
            found.setdefault(f"{r['resourceType']}/{r['id']}", r)
    out = []
    for ref, r in found.items():
        if (visibility.withheld(r) or {}).get("whole"):
            continue
        key = hub.key_of(ref)
        if by_key and not key:
            continue
        rt = hub.record_type(r["resourceType"])
        out.append(Item(query.word(key or ref), f"{hub.short_title(r)}", ", ".join(x for x in (rt.label if rt else "", key) if x)))
    return out[:RECORDS_OFFERED]


# ------------------------------------------------------------------------------------------------ a query as rows
@dataclass
class Row:
    """One condition of a form: a field, an operator (as written) and its value as a person types it."""
    field: str = ""
    op: str = ""
    value: str = ""


@dataclass
class Rows:
    """A query as a form has it: the types, the words, the conditions, whether all or any of them must hold, and the order
    (``(field, descending)`` each)."""
    types: list = dfield(default_factory=list)
    words: str = ""
    rows: list = dfield(default_factory=list)
    any: bool = False
    order: list = dfield(default_factory=list)


def rows_of(src: str) -> Rows | None:
    """The query ``src`` as rows, or None for one a form cannot show (brackets one in another, NOT, sums). Raises
    ``QueryError`` as :func:`query.parse` does."""
    q = query.parse(src)
    out = Rows(types=[t for t, _ in q.types], words=" ".join(t for t, _ in q.text), order=[(n, d) for n, d, _ in q.order])
    toks = query.tokens(src)
    if q.order:
        toks = toks[:next(j for j in range(len(toks) - 1) if toks[j][3].lower() == "order" and toks[j + 1][3].lower() == "by")]
    parts, joins = _split(toks)
    if len(joins) > 1:
        return None
    if joins != {"or"}:
        rest = [p for p in parts if not _is_top(p)]
        if len(rest) == 1 and rest[0][0][1] == "(":  # type = X AND (a OR b): the brackets are the form's own
            inner, joins = _split(rest[0][1:-1]) if _closes(rest[0]) else (None, set())
            if inner is None or len(joins) > 1:
                return None
            out.any = joins == {"or"}
            rest = inner if out.any else [p for p in inner if not _is_top(p)]
        parts = rest
    else:
        out.any = True
    for p in parts:
        row = _row(src, p)
        if row is None:
            return None
        out.rows.append(row)
    return out if len(out.rows) <= MAX_ROWS else None


def _split(toks) -> tuple[list, set]:
    """The conditions side by side in ``toks``, and the words that join them."""
    parts, joins, depth = [[]], set(), 0
    for t in toks:
        depth += (t[1] == "(") - (t[1] == ")")
        if depth == 0 and t[0] == "word" and t[3].lower() in ("and", "or"):
            joins.add(t[3].lower())
            parts.append([])
        else:
            parts[-1].append(t)
    return [p for p in parts if p], joins


def _closes(part) -> bool:
    """Whether the bracket that opens ``part`` is closed by its last."""
    depth = 0
    for i, t in enumerate(part):
        depth += (t[1] == "(") - (t[1] == ")")
        if depth == 0:
            return i == len(part) - 1
    return False


def _is_top(part) -> bool:
    """``type = X``, ``type in (X, Y)`` or ``text ~ "words"``: said once for the whole form."""
    name = part[0][3].lower()
    return len(part) > 2 and (name == "text" or name == "type" and (part[1][1] == "==" or part[1][3].lower() == "in"))


def _row(src: str, part) -> Row | None:
    low = [t[3].lower() if t[0] == "word" else t[1] for t in part]

    def said(toks) -> str:
        return src[toks[0][2]:toks[-1][2] + len(toks[-1][3])] if toks else ""
    if low[0] == "under" or low[:2] == ["in", "folder"]:
        n = 1 if low[0] == "under" else 2
        return Row("folder", "under" if n == 1 else "in folder", _typed(said(part[n:])))
    if part[0][0] != "word" or low[0] in query.KEYWORDS - {"empty", "folder"} or len(part) < 3:
        return None
    if low[1] == "is":
        return Row(part[0][3], "is empty" if low[2] == "empty" else "is not empty")
    n = 3 if low[1] == "not" else 2
    if "in" in low[1:n]:
        values = part[n:]
        if values and values[0][1] == "(":
            values = values[1:-1]
            return Row(part[0][3], " ".join(low[1:n]), ", ".join(_typed(t[3], many=True) for t in values if t[1] != ","))
        return Row(part[0][3], " ".join(low[1:n]), said(values))
    if low[1] not in ("==", "!=", "<", "<=", ">", ">="):
        return None
    return Row(part[0][3], "=" if low[1] == "==" else low[1], _typed(said(part[2:])))


def _typed(value: str, many: bool = False) -> str:
    """A value of the text as a person types it in a form: with no quotes, where :func:`_say` would put them back."""
    if len(value) > 1 and value[0] in "'\"" and value[-1] == value[0]:
        plain = value[1:-1]
        if plain == plain.strip() and plain and _say(plain) in (f'"{plain}"', f"'{plain}'", plain) and not _expression(plain) \
                and not (many and ("," in plain or plain[0] in "'\"")):
            return plain
    return value


def _expression(text: str) -> bool:
    """Whether ``text`` is read by the language as something to work out, not as the words themselves."""
    return bool(MOMENT.fullmatch(text) or re.fullmatch(r"-?\d+(\.\d+)?|myGroups\(\)", text)
                or text.lower() in query.VALUE_WORDS)


def _say(text: str) -> str:
    """What a person typed for a value, as the language writes it."""
    text = text.strip()
    if len(text) > 1 and text[0] in "'\"" and text[-1] == text[0] and text[0] not in text[1:-1] or _expression(text):
        return text
    said = query.word(text)
    if said is None:
        raise query.QueryError("a value cannot hold both kinds of quote", 0)
    return said


VALUES = re.compile(r"""\s*("[^"]*"|'[^']*'|[^,]*)\s*(?:,|$)""")


def compose(rows: Rows) -> str:
    """The query ``rows`` say. A row with no field, or with no value where one is needed, is left out. Raises
    ``QueryError`` for a value that cannot be written."""
    said = []
    for r in rows.rows[:MAX_ROWS]:
        value = " ".join(r.value.split())
        if not r.field or not r.op or not value and not r.op.startswith("is "):
            continue
        if r.field == "folder":
            if r.op in ("under", "in folder"):
                said.append(f"{r.op} {_say(value)}")
        elif not query.PATH.fullmatch(r.field):
            continue
        elif r.op.startswith("is "):
            said.append(f"{r.field} {r.op}")
        elif r.op in ("in", "not in"):
            values = [value] if value == "myGroups()" else [v for v in VALUES.findall(value) if v.strip()]
            said.append(f"{r.field} {r.op} " + (value if value == "myGroups()" else f"({', '.join(_say(v) for v in values)})"))
        elif r.op in ("=", "!=", "<", "<=", ">", ">="):
            said.append(f"{r.field} {r.op} {_say(value)}")
    top = []
    if rows.types:
        names = [_say(t) for t in rows.types]
        top.append(f"type = {names[0]}" if len(names) == 1 else f"type in ({', '.join(names)})")
    if rows.words.strip():
        words = " ".join(rows.words.replace('"', " ").split())
        if words:
            top.append(f'text ~ "{words}"')
    if rows.any and len(said) > 1:
        both = " OR ".join(said)
        said = [f"({both})" if top else both]
    order = ", ".join(n + (" DESC" if d else "") for n, d in rows.order if query.PATH.fullmatch(n))
    return (" AND ".join([*top, *said]) + (f" ORDER BY {order}" if order else "")).strip()


# ------------------------------------------------------------------------------------------------ a list as a query
def from_list(hub, member, rt, lst: listing.Listing, words: str = "") -> str:
    """The query that asks what a list of ``rt`` is showing: its filters, the words searched for and its sort. A value the
    list could not use is in it as typed: the query's own page says what is wrong with it, at its place."""
    said = [f"type = {type_word(hub, member, rt)}"]
    if words.strip():
        said.append(f'text ~ "{" ".join(words.replace(chr(34), " ").split())}"')
    for c in lst.chips:
        name, text = c.field["name"], c.text.strip()
        neg = text.startswith("!")
        body = text[1:].strip() if neg else text
        if body.lower() == "none":
            said.append(f"{name} is {'not ' if neg else ''}empty")
        elif ".." in body and c.field["type"] in listing.RANGE_TYPES and "," not in body:
            lo, _, hi = (x.strip() for x in body.partition(".."))
            parts = [f"{name} {op} {_said(hub, v)}" for op, v in ((">=", lo), ("<=", hi)) if v]
            both = " AND ".join(parts)
            said.append(f"NOT ({both})" if neg else both)
        else:
            f = None if c.unresolved else c.field   # (as typed: an address may be of a record that the reader may not open, and its key would tell)
            values = [_said(hub, v.strip(), f) for v in body.split(",") if v.strip()]
            if len(values) == 1:
                said.append(f"{name} {'!=' if neg else '='} {values[0]}")
            elif values:
                said.append(f"{name} {'not in' if neg else 'in'} ({', '.join(values)})")
    order = f" ORDER BY {lst.sort[0]['name']}{' DESC' if lst.sort[1] else ''}" if lst.sort else ""
    return " AND ".join(said) + order


def _said(hub, value: str, f: dict | None = None) -> str:
    """A filter's value as the language writes it: a record by its key, which is shorter to read than its address."""
    if f is not None and f["type"] == "reference":
        value = hub.key_of(value) or value
    if value.lower() in (listing.ME, listing.TODAY):
        return value.lower()
    return query.word(value) or query.word(value.replace('"', ""))
