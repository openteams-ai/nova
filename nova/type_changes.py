"""What a version of a record type changes in its fields from another version, by field name, in words. Both the notes an
approver reads (``Hub.impact_of``) and the marks on the preview of a proposed type (``nova/web/type_preview.py``) are read from
here, so the two cannot disagree.

The types are compared as they read, a parent's fields included, so a field inherited from one is compared like any other. A
field given another name is one removed and one new. Every line is plain text: a page escapes it.
"""

from __future__ import annotations

from bisect import bisect_left
from typing import NamedTuple

from . import schema

WRITERS = {"anyone": "filled in by people", "workflow": "written by the workflow", "move": "asked for in a move"}
# a field's other settings, in words; one not here is said by its own name, so a change to it is never left out
WORDS = {"help": "help text", "form_default": "what it starts as", "path": "where its value is kept",
         "data_class": "who may read and change it", "roles": "who may be chosen", "agents": "whether an agent may be chosen",
         "change_by": "who may change it later", "required_unless": "when it may be left empty", "accept": "the files it takes",
         "max_length": "the longest it may be", "scale": "its decimal places", "empty": "what leaving it empty means",
         "choices_from": "where its choices come from", "show": "when it is shown", "advanced": "whether it is folded away",
         "tones": "the colours of its choices", "row_link": "whether a row is about the record it refers to",
         "search": "whether a search looks in it",
         **dict.fromkeys(("min", "max", "above"), "its limits"), **dict.fromkeys(("min_rows", "max_rows"), "how many rows it takes")}
# said with the kind of value when that changes: they follow from it
OF_KIND = {"list", "choices", "labels", "tones", "choices_from", "target", "rel", "columns", "min_rows", "max_rows", "scale",
           "unit", "office", "accept"}


class Changes(NamedTuple):
    """``new``: the names of the fields the old version does not have; ``removed``: the fields the new one does not;
    ``changed``: a field's name to what is different of it, each setting in words; ``moved``: the names of those that stand
    elsewhere among the others."""
    new: list
    removed: list
    changed: dict
    moved: set

    def mark(self, name: str) -> str:
        """What the preview says on a field: "New", "Changed: now required", "Moved"; "" for one that is as it was."""
        if name in self.new:
            return "New"
        how = self.changed.get(name)
        return " · ".join(([f"Changed: {'; '.join(dict.fromkeys(how.values()))}"] if how else [])
                          + (["Moved"] if name in self.moved else []))

    def __bool__(self) -> bool:
        return bool(self.new or self.removed or self.changed or self.moved)


def compare(old: schema.RecordType, new: schema.RecordType, screen_for=schema.RecordType.own_screen) -> Changes:
    """What ``new`` changes in the fields of ``old``. ``screen_for``: which screen a type's records have under a name: the hub's
    ``screen_for``, which knows the shared ones too, or, for types read without a hub, the type's own."""
    before, after = ({f["name"]: f for f in rt.fields} for rt in (old, new))
    changed = {n: how for n in after if n in before and (how := _differ(before[n], after[n]))}
    was, now = _form(old, screen_for), _form(new, screen_for)
    fillable = _fillable(old) & _fillable(new)   # else what the form asks for follows from who writes it
    came = [n for n in after if n in fillable and (n in was) != (n in now)]   # on the form or off it, so no move in it
    for n in came:
        changed.setdefault(n, {})["form"] = "now on the form" if n in now else "no longer on the form"
    return Changes([n for n in after if n not in before], [f for n, f in before.items() if n not in after], changed,
                   _moved(*([n for n in names if n not in came] for names in (_order(was, before), _order(now, after))))
                   | {n for n in was if n in now and None not in (was[n], now[n]) and was[n] != now[n]})


def _fillable(rt) -> set[str]:
    """The fields a person could fill in on a form of the type, whether its create form asks for them or not."""
    return {f["name"] for f in schema.form_fields(rt)} | {f["name"] for f in rt.fields if f["type"] == "attachment"
                                                         and schema.written_by(rt, f) == "anyone"}


def _form(rt, screen_for) -> dict[str, str | None]:
    """The fields the create form asks for, in its order, each with the tab it is in: those of its create screen, else all a
    person could fill in (with no tab)."""
    screen = screen_for(rt, "create")
    if screen is None:
        fill = _fillable(rt)
        return {f["name"]: None for f in rt.fields if f["name"] in fill}
    return {n: t["label"] for t in screen.tabs for n in t["fields"]}


def _order(form: dict, fields: dict) -> list[str]:
    """The names of a type's fields as they are read: in the form's order when a screen gives one, else as written."""
    if all(tab is None for tab in form.values()):
        return list(fields)
    return [n for n in form if n in fields] + [n for n in fields if n not in form]


def _moved(old: list[str], new: list[str]) -> set[str]:
    """The fewest names to take out so that the rest stand in the same order in both (one field put first is one moved, not
    every other one). A field only one has is no move."""
    at = {n: i for i, n in enumerate(old)}
    both = [n for n in new if n in at]
    ends: list[int] = []            # the last place of the best run of each length, and which name ends it
    who: list[str] = []
    before: dict[str, str | None] = {}
    for n in both:
        k = bisect_left(ends, at[n])
        before[n] = who[k - 1] if k else None
        ends[k:k + 1], who[k:k + 1] = [at[n]], [n]
    kept, n = set(), who[-1] if who else None
    while n is not None:
        kept.add(n)
        n = before[n]
    return set(both) - kept


def _differ(old: dict, new: dict) -> dict[str, str]:
    """What is different of a field (or a table's column): each setting, and the words for it."""
    keys = [k for k in {**old, **new} if not k.startswith("_") and k != "name" and old.get(k) != new.get(k)]
    out: dict[str, str] = {}
    kind = next((k for k in ("type", "list") if k in keys), None)
    if kind:
        out[kind] = f"now {schema.field_type_words(new)}, was {schema.field_type_words(old)}"
    if kind == "type":
        keys = [k for k in keys if k not in OF_KIND]
    said = {"label": lambda: f"was called “{old['label']}”",
            "required": lambda: "now required" if new["required"] else "no longer required",
            "by": lambda: f"now {WRITERS.get(new['by'], new['by'])}",
            "unit": lambda: f"now in {new['unit']}" if new["unit"] else "no unit now",
            "target": lambda: f"now links to {_targets(new)}",
            "choices": lambda: _choices(old, new),
            "labels": lambda: _choices(old, new),
            "columns": lambda: _columns(old, new)}
    for k in keys:
        if k in out:
            continue
        if k == "show" and isinstance(new.get(k), bool) and isinstance(old.get(k), bool):
            out[k] = "now shown" if new[k] else "now kept, not shown"
        else:
            out[k] = said[k]() if k in said else WORDS.get(k, k.replace("_", " "))
    return out


def _targets(f: dict) -> str:
    return " or ".join("any record" if t == "*" else schema.default_label(t) for t in f["target"])


def _choices(old: dict, new: dict) -> str:
    was, now = [str(c) for c in old.get("choices") or []], [str(c) for c in new.get("choices") or []]
    out = []
    for word, mine, there, f in (("added", now, was, new), ("removed", was, now, old)):
        names = [schema.choice_label(f, c) for c in mine if c not in there]
        if names:
            out.append(f"{'choice' if len(names) == 1 else 'choices'} {word}: {', '.join(names)}")
    out += [f"choice {schema.choice_label(old, c)} is now called {schema.choice_label(new, c)}" for c in now
            if c in was and schema.choice_label(old, c) != schema.choice_label(new, c)]
    if [c for c in was if c in now] != [c for c in now if c in was]:
        out.append("its choices in another order")
    return "; ".join(out) or "the words of its choices"


def _columns(old: dict, new: dict) -> str:
    was, now = ({c["name"]: c for c in f.get("columns") or []} for f in (old, new))
    out = [f"column added: {now[n]['label']}" for n in now if n not in was]
    out += [f"column removed: {was[n]['label']}" for n in was if n not in now]
    out += [f"column {now[n]['label']}: {'; '.join(dict.fromkeys(how.values()))}" for n in now
            if n in was and (how := _differ(was[n], now[n]))]
    if [n for n in was if n in now] != [n for n in now if n in was]:
        out.append("its columns in another order")
    return "; ".join(out)
