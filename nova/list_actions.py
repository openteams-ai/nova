"""An organization's own action that only gives a list (#770): ``"gives": "list"``, shown by a widget on a screen or in a view.

Its ``output`` says the columns, each with its label and kind, and ``run`` returns

    {"rows": [{"<column>": <value of its kind>, ..., "tone": "attention"}], "notes": ["A short sentence."]}

at most :data:`MAX_ROWS` of them. A column of kind ``reference`` holds a record (``Type/id``); ``tone``, which a row may leave out, marks it as a
list marks a state (``schema.TONES``, or ``""``). ``notes``, which may be left out, are up to :data:`MAX_NOTES` sentences of plain text
shown under the list.

**It runs as the person looking**, and only reads: the record of the page and everything it asks Nova for (``asks.Shows``) are what that person
may read, field by field. A row that names a record they may not open is left out. Nothing of what it gave is kept: it is worked out each time it
is shown. It gives no HTML, script or address: Nova draws the values.
"""

from __future__ import annotations

import logging
import time
from types import SimpleNamespace

from . import acting, actions as actionsmod, asks, context_actions, decimals, schema, visibility
from .fields import FieldError, coerce
from .sandbox import Refused

log = logging.getLogger(__name__)

MAX_ROWS = 200
MAX_CELL = 2000        # characters of one value
MAX_ALL = 200_000      # characters of all one list
MAX_NOTES, MAX_NOTE = 5, 500   # the sentences under a list, and the characters of one
TIMEOUT = 5.0          # seconds its own code may run
WITHIN = 8.0           # seconds after which it is asked nothing more of Nova, and the list is not shown


class Failed(Exception):
    """The list could not be worked out. The message is plain words that say nothing of any record."""


def in_force(hub, key: str):
    """``(action, version)`` of the action ``key`` in force that gives a list, or None."""
    got = _in_force(hub, key)
    return got if got and got[0].gives else None


def _in_force(hub, key: str):
    """``(action, version)`` of the action ``key`` that is a record and in force, the organization's own or one a part brought."""
    try:
        a, row = hub.action(actionsmod.id_of(key))
    except Exception:  # noqa: BLE001 - none in force, or one that cannot be read
        return None
    return (a, row["version"]) if actionsmod.key_of(a.id) == key else None


def offered(hub, record_type: str | None) -> list[dict]:
    """The actions in force that a list widget can show there (:func:`problems` has nothing against them), for an editor to offer:
    ``{"id", "title", "from"}``, ``from`` the module that brought one, by title."""
    out = [{"id": key, "title": got[0].title, "from": hub.action_origin(key)}
           for key in hub.own_action_keys() if (got := in_force(hub, key)) and not problems(hub, key, record_type)]
    return sorted(out, key=lambda x: (x["title"].lower(), x["id"]))


def problems(hub, key: str, record_type: str | None) -> list[str]:
    """Why a widget cannot show the action ``key``: on the page of a ``record_type`` record, or (None) where there is no record."""
    if not (got := _in_force(hub, key)):
        return [f"there is no action {key!r} in force: approve it first"]
    a = got[0]
    if not a.gives:
        return [f"the action “{a.title}” does not give a list (\"gives\": \"{actionsmod.LIST}\")"]
    if a.reads and not (record_type and hub.is_a(record_type, a.record)):
        return [f"the action “{a.title}” reads fields of a {a.record}, and here there is " + (f"a {record_type}" if record_type else "no record")]
    return []


class Lists(asks.Shows):
    """What an action asks while it works out a list: answered as for a step it shows, for no longer than :data:`WITHIN`."""

    def __init__(self, hub, block, ref: str, member: dict):
        super().__init__(hub, block, ref, member)
        self.until, self.late = time.monotonic() + WITHIN, False

    def __call__(self, what: str, given: dict):
        if time.monotonic() > self.until:
            self.late = True
            raise Refused("it has taken too long")
        return super().__call__(what, given)


def worked_out(hub, member: dict, key: str, ref: str = "") -> dict:
    """The list the action ``key`` gives ``member``, a person, on the page of ``ref`` ("": with no record): ``{"columns": [{"name", "label",
    "type"}], "rows": [{"cells": [...], "tone": str | None}], "left_out": bool, "outside": str}`` (``left_out``: a row was not given). A cell is None, text, or ``{"ref", "text"}`` for a record.
    Raises :class:`Failed`."""
    got = in_force(hub, key)
    if not got or member.get("kind") != "person" or acting.reads_as_model(member) or problems(hub, key, ref.partition("/")[0] or None):
        raise Failed("This list can't be shown.")
    a, version = got
    began = time.monotonic()
    try:
        with hub.reading_as(member):
            answer, answers, record, block = context_actions.worked_out(hub.engine, a, version, ref, member, Lists, timeout=TIMEOUT)
            if answers.late:
                raise Failed("This list took too long to work out.")
            rows, left_out = _rows(hub, member, a, answer)
            notes = _notes(answer)
    except Failed:
        raise
    except Exception as exc:  # noqa: BLE001 - whatever went wrong is not said: it may hold what a record says
        log.warning("the list %s was not worked out: %s", key, type(exc).__name__)
        slow = "ran longer than" in str(exc) or time.monotonic() - began > WITHIN
        raise Failed("This list took too long to work out." if slow else "This list couldn't be worked out.") from None
    for read in [*([ref] if record else []), *block.given]:
        hub.note_view(member, read, how="shown in a list")
    strange = a.outside or ("words from outside the organization, in the records it was made of" if answers.strangers else "")
    return {"columns": [{"name": c["name"], "label": c["label"], "type": c["type"]} for c in a.output], "rows": rows, "notes": notes, "left_out": left_out, "outside": strange}


def _rows(hub, member: dict, a, answer) -> tuple[list[dict], bool]:
    if not isinstance(answer, dict) or set(answer) - {"notes"} != {"rows"} or not isinstance(answer["rows"], list) or len(answer["rows"]) > MAX_ROWS:
        raise ValueError("rows")
    names = {c["name"] for c in a.output}
    out, total, seen, left_out = [], 0, {}, False
    for row in answer["rows"]:
        if not isinstance(row, dict) or set(row) - names - {"tone"} or row.get("tone") not in (None, "", *schema.TONES):
            raise ValueError("row")
        cells, closed = [], False
        for c in a.output:
            value = _value(c, row.get(c["name"]))
            if value is not None and c["type"] == "reference":
                if value not in seen:
                    seen[value] = _named(hub, member, value)
                closed = closed or seen[value] is None
                value = seen[value]
            cells.append(value)
            total += len(str(value or ""))
        if total > MAX_ALL:
            raise ValueError("size")
        if not closed:   # a row about a record they may not open says nothing, not even by its other words
            out.append({"cells": cells, "tone": row.get("tone")})
        left_out = left_out or closed
    return out, left_out


def _notes(answer: dict) -> list[str]:
    """The sentences under the list. Raises ValueError."""
    notes = answer.get("notes") or []
    if not isinstance(notes, list) or len(notes) > MAX_NOTES or not all(isinstance(n, str) and len(n) <= MAX_NOTE for n in notes):
        raise ValueError("notes")
    return [n for n in notes if n.strip()]


def _value(spec: dict, value):
    """One cell, as its column's kind has it: text to show, or a reference's ``Type/id``. Raises ValueError."""
    if value is None or value == "":
        return None
    if not isinstance(value, (str, int, float, bool)) and decimals.number(value) is None:
        raise ValueError("cell")
    try:
        got = coerce([{**spec, "required": False}], {spec["name"]: value})[spec["name"]]
    except FieldError:
        raise ValueError("cell") from None
    if got is None:
        return None
    if spec["type"] == "boolean":
        return "Yes" if got else "No"
    if spec["type"] == "choice":
        return str((spec.get("labels") or {}).get(got, got))
    if spec["type"] == "datetime":
        return got[:16].replace("T", " ")
    text = str(got)
    if len(text) > MAX_CELL:
        raise ValueError("cell")
    return text


def _named(hub, member: dict, ref: str) -> dict | None:
    """The record ``ref`` as ``member`` names it, or None when there is none they may open."""
    from .hub import Denied, NotFound
    type_id = ref.partition("/")[0]
    if hub.record_type(type_id) is None or not hub.may_read(member, type_id):
        return None
    try:
        face = hub.read_record(member, ref)
    except (NotFound, Denied):
        return None
    if (visibility.withheld(face) or {}).get("whole") or hub.is_gone(face):
        return None
    return {"ref": ref, "text": hub.labelled(face, short=True, seen=True) or ref}
