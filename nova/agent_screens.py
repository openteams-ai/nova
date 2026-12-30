"""An agent fills in the screens a piece of work asks of its record (issue #592), as a person does in the dialog.

- **It is given the screen's fields as fields of its answer** (``fields``): each ``record.<name>``, on its tab, with its help, its
  choices and what the record holds now. Only those it may read and change are among them (``Engine.screen_view``). A chat that opens a
  person's work over MCP is given the same list.
- **Its answer is read back** (``read``) into what a person's dialog sends, so it is held to the same checks and lands in the same fields.
  Everything wrong with it is said at once, in words it can act on: an agent is asked again once or twice, not ten times.
- **A field it can't answer is left empty and says why** (``left_empty``). Left empty without a reason, its answer is refused; the
  reasons go into one comment on the record (``say_why``).
- **One that reads the web is given none** (``asked``): it writes nothing in a record itself.
- **It never signs.** Work whose way out is signed is offered to people (``Engine._signed_screen``).

What an answer has no words for (a table, structured data) is a person's to fill in: where the screen requires one that is empty,
the work goes to a person.
"""

from __future__ import annotations

import json

from . import field_lines
from . import fields as fieldmod
from . import schema
from . import visibility
from .screens import ANSWER, asked_by

PRE = "record."        # what a field of the record is called among those of the answer: the work may have one of the same name
LEFT = "left_empty"    # why each field left empty is
WHY = {"name": LEFT, "label": "Left empty", "type": "list", "required": False,
       "help": "one line for each field of the record you leave empty that holds nothing now: its name, a colon, and why in one "
               "sentence (record.due: the letter gives no date)"}
A_PERSONS = "it is a person's to fill in"


def asked(wf, step) -> bool:
    """Whether the step may ask a screen of its record, on some way out: its answer is then written into the record."""
    return any(asked_by(wf, step, o) for o in step.outcomes or [""])


def _kind(f: dict) -> str | None:
    """The type a field of the record has among those of an answer (``fields.TYPES``), or None: an answer can't hold it."""
    if f["path"].endswith(".*"):
        return None
    t = "text" if f["type"] == "markdown" else f["type"]
    return None if t not in fieldmod.TYPES else "list" if f.get("list") else t


def _plain(v):
    """A value of the record as an answer gives it: a reference as Type/id."""
    if isinstance(v, list):
        return [_plain(x) for x in v]
    return schema.ref_text(v) if isinstance(v, dict) and "reference" in v else v


def _row(f: dict, tab: str) -> dict:
    keep = ("help", "choices", "labels", "min", "max", "scale", "max_length", "target")
    return {**{k: f[k] for k in keep if f.get(k) is not None}, "name": PRE + f["name"], "label": f["label"], "type": _kind(f),
            "tab": tab, "now": _plain(f.get("value"))}


def fields(engine, member: dict, run: dict, step, ways: list[str]) -> list[dict]:
    """The fields of the record's screens as ``member`` answers them when it ends ``step`` in one of ``ways``: as the step's own fields are
    said, with the ``tab`` each is on and what the record holds ``now``. One asked only some ways says which (``outcomes``), and one is
    required while the record holds nothing there. An agent is asked why, too, for each it leaves empty."""
    rows, asked, must = {}, {}, {}
    for way in ways:
        for tab in (engine.screen_view(member, run, step, way) or {"tabs": []})["tabs"]:
            for f in tab["fields"]:
                if _kind(f) is None:
                    continue
                rows.setdefault(f["name"], _row(f, tab["label"]))
                asked.setdefault(f["name"], []).append(way)
                if f["required"]:
                    must.setdefault(f["name"], []).append(way)
    out = []
    for n, row in rows.items():
        its, needed = asked[n], must.get(n, [])
        if needed and needed != its:
            row["help"] = " ".join(x for x in (row.get("help"), f"(needed when outcome is {' or '.join(needed)})") if x)
        out.append({**row, "required": needed == its and fieldmod.blank(row["now"]), **({"outcomes": its} if len(its) < len(ways) else {})})
    return out + ([WHY] if out and member.get("kind") == "agent" else [])


def _reasons(said, names: dict[str, str]) -> dict[str, str]:
    """``left_empty`` as an answer gives it (lines of ``name: why``, or an object), by the field's name. ``names``: label to name."""
    pairs = said.items() if isinstance(said, dict) else (str(x).partition(":")[::2] for x in ([said] if isinstance(said, str) else said or []))
    out = {}
    for k, why in pairs:
        k = str(k).strip().strip("`*- ").removeprefix(PRE)
        if str(why or "").strip():
            out[names.get(k.casefold(), k)] = " ".join(str(why).split())[:300]
    return out


def read(engine, member: dict, run: dict, step, output: dict) -> tuple[dict, dict, list[str]]:
    """A model's answer to a step as a person's dialog gives it: (the answer, with what it gave the record's screens under ``record``;
    why it left a field empty, by the field's name; everything wrong with what it gave them). A field left empty stays as the record has
    it: a model's empty is no wish to clear one."""
    from .hub import Invalid
    nested = output.get(ANSWER) if isinstance(output.get(ANSWER), dict) else {}
    given = {**nested, **{k[len(PRE):]: v for k, v in output.items() if k.startswith(PRE)}}
    answer = {k: v for k, v in output.items() if not k.startswith(PRE) and k != LEFT}
    outcome = str(output.get("outcome") or "")
    asked = engine.screen_asked(run, step, outcome)
    if asked is None:
        return answer, {}, []   # (what another way out asks is not taken, as with the step's own fields)
    rt, rec, needs, _ = asked
    view = {f["name"]: f for tab in (engine.screen_view(member, run, step, outcome) or {"tabs": []})["tabs"] for f in tab["fields"]}
    elsewhere = {f["name"].removeprefix(PRE) for f in fields(engine, member, run, step, list(step.outcomes) or [""])} - set(view)
    typed, wrong, refused = {}, [], set()
    for n, v in given.items():
        if fieldmod.blank(v) or n in elsewhere:
            continue
        if n not in view or _kind(view[n]) is None:
            typed[n] = v   # refused below, as anybody's is
            continue
        f = {**_row(view[n], ""), "name": n, "required": False}
        try:
            v = fieldmod.coerce([f], {n: _plain(v)}, model=True)[n]
        except fieldmod.FieldError as exc:
            may = f": {', '.join(map(str, f['choices'][:50]))}" if f.get("choices") else ""   # so it needn't guess again
            wrong += [f"{p}{may}" for p in exc.problems]
            refused.add(n)
            continue
        if view[n]["type"] == "reference":
            v = [{"reference": x} for x in v] if isinstance(v, list) else {"reference": v}
        typed[n] = v
    agent, why = member.get("kind") == "agent", _reasons(output.get(LEFT), {f["label"].casefold(): n for n, f in view.items()})
    after, told, reasons = engine._with_typed(rt, rec, {n: v for n, v in typed.items() if rt.field(n)}), [], {}
    for n, f in needs.items():
        if not agent or not fieldmod.blank(schema.first(after, f["path"])) or n in refused:
            continue
        can = n in view and _kind(view[n]) is not None
        if f["required"]:
            told.append(f"{f['label']} is required")
            wrong.append(f"{f['label']} is required: fill it in from what you were given, or escalate" if can else
                         f"{fieldmod.FOR_A_PERSON}{f['label']} is required, and {A_PERSONS}")
        elif n in view:
            if can and n not in why:
                wrong.append(f"{f['label']} is empty: fill in {PRE}{n}, or say why not in {LEFT} ({n}: why)")
            else:
                reasons[n] = why.get(n) or A_PERSONS
    try:
        engine._typed_on_screen(member, run, step, outcome, typed)
    except Invalid as exc:
        wrong += [p for p in getattr(exc, "problems", None) or [str(exc)] if not any(p.startswith(t) for t in told) and p not in wrong]
    return {**answer, ANSWER: typed}, reasons, wrong


def say_why(engine, member: dict, run: dict, why: dict[str, str], cause: int) -> None:
    """The reasons an agent gave for what it left empty, as one comment of its own on the record. Whoever reads the record reads it, so a
    field only some may read is left out."""
    from .live import live_of
    rt = engine.hub.record_type(run["record"].split("/", 1)[0])
    apart = {f["name"] for f in field_lines.guarded(engine.hub, rt)}
    lines = [f"{f['label']}: {why[n]}" for n in why if (f := rt.field(n)) and n not in apart]
    if lines:
        body = "Left empty:\n\n" + "\n".join(f"- {x}" for x in lines)
        live_of(engine.hub).comment(member, run["record"], body.replace("@", "(at)")[:5000], run=run["id"], cause=cause)


def readable(hub, member: dict, record: str | None, answer):
    """An agent's answer that isn't applied yet (held for its sponsor, or a draft it passed up) as ``member`` may read it: without what it
    said of a field of the record that isn't theirs to read. The same object when nothing is left out."""
    if not isinstance(answer, dict):
        return answer
    rt = hub.record_type_for_reading(str(record or "").split("/", 1)[0])
    may = lambda n: rt is None or (f := rt.field(n)) is None or visibility.may_field(hub, member, rt, f, where=str(record))  # noqa: E731
    nested = answer.get(ANSWER)
    if isinstance(nested, dict) and not all(map(may, nested)):
        answer = {**answer, ANSWER: {n: v for n, v in nested.items() if may(n)}}
    if not all(may(k[len(PRE):]) for k in answer if k.startswith(PRE)):
        answer = {k: v for k, v in answer.items() if not k.startswith(PRE) or may(k[len(PRE):])}
    if not all(map(may, why := _reasons(answer.get(LEFT), {}))):
        answer = {**answer, LEFT: {n: w for n, w in why.items() if may(n)}}
    return answer


def as_typed(draft) -> dict[str, str]:
    """What an agent had for the record's screens when it passed the work up, as a dialog's form sends it, by the field's name: a person
    finishes it. Only what one line of a form holds."""
    return {k[len(PRE):]: str(v) for k, v in (draft or {}).items()
            if k.startswith(PRE) and isinstance(v, (str, int, float)) and not isinstance(v, bool)}


def labels(hub, run: dict) -> dict[str, str]:
    """What the fields of a run's record are called in an agent's answer, in words."""
    rt = hub.record_type(str(run.get("record") or "").split("/", 1)[0])
    return {PRE + f["name"]: f["label"] for f in rt.fields} if rt else {}


def prompt_lines(asks: list[dict]) -> str:
    """The fields of the record's screens as a model's prompt lists them, under their tabs."""
    out, tab = ["The record's own fields, as its screen shows them (what you answer goes into the record; one you leave empty keeps "
                "what it holds):"], ""
    for f in asks:
        if f["tab"] and f["tab"] != tab:
            out.append(f"{f['tab']}:")
        tab = f["tab"]
        when = f" {fieldmod.when_asked(f)}" if f.get("outcomes") is not None else ""
        kind = f["type"] + (f" to {' or '.join(f['target'])}" if f["type"] == "reference" and f.get("target") else "")
        now = "" if fieldmod.blank(f["now"]) else f" Now: {json.dumps(f['now'], default=str, ensure_ascii=False)}"
        out.append(f"- {f['name']} ({kind}{', required' if f['required'] and not when else ''}){when}: {f['label']}."
                   + (f" {f['help']}" if f.get("help") else "") + now)
    return "\n".join(out)
