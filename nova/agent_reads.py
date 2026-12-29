"""What an agent is given of a file a module gives agents only in part (``AGENT_READS`` in the module's pack.py, ``nova/hooks.py``;
core contract 1.149).

A file may hold rows a module never gives an agent, whatever it is asked. The module says so in one function, ``fn(hub,
record, file, data)``: ``record`` as it is stored, ``file`` the attachment (``blob``, ``name``, ``contentType``), ``data()`` its
bytes, read only when asked for. It answers None for a file that is not its business (asked of every file an agent might read,
so it says that from the record alone), else, for a workbook, the sheets agents are given in part::

    {sheet: {row number: {column number: words}}}      {"Log": {1: {}, 2: {}, 5: {3: "BK-1"}}}

A sheet it names is given with those rows and no other (a row it did not think of is left out, not shown), a cell with the
words given for it instead of its own; a sheet it does not name is given whole. Rows and columns count from 1. A function that
raises, or answers anything else, leaves the whole file out: what cannot be told apart is not given.

:func:`of` is the one question, asked wherever a file's words reach an agent: the search, the reading and the list of a step's,
a mention's or its own documents (``nova/sources.py``, which keeps an index of its own for them, so no count, score, place or
passage is made of what is left out), the file a mention is on and what an answer to it may name (``nova/mentions.py``), and a
step's ``file:<field>`` (``nova/engine.py``). The bytes themselves hold everything, so an agent is not given them
(``Hub.read_file``), and it edits no such file, which it cannot see whole (``Mentions.edit_refusal``). A person, and a model
acting for one, reads the whole file as ever.

A sheet given in part says so in the same words whatever is in it (:data:`NOTE`), and its rows carry no numbers: a gap in them
would count the rows left out, and new numbers would send a person to the wrong ones."""

from __future__ import annotations

import functools
import hashlib
import json
import logging

log = logging.getLogger(__name__)

NOTE = "(agents are given this sheet by a rule: some of its rows may be left out, and the rows are not numbered)"
NONE_GIVEN = "this file is given to agents only in part, and which part could not be told, so none of it is"
NOT_WHOLE = "this file is given to agents only in part, so an agent neither changes it nor is given the file itself"


class Part:
    """The part of one file agents are given. ``sheets``: what each module that has a say answered; all of them hold.
    ``nothing``: none of the file."""

    def __init__(self, sheets: list[dict], nothing: bool = False):
        self.sheets, self.nothing = sheets, nothing
        self.digest = hashlib.sha256(json.dumps([nothing, sheets], sort_keys=True).encode()).hexdigest()

    def partly(self, sheet: str) -> bool:
        """Whether ``sheet`` is one agents are given only rows of."""
        return any(sheet in sheets for sheets in self.sheets)

    def rows(self, sheet: str, rows: list[tuple[int, list[str]]]) -> tuple[list[tuple[int, list[str]]], str]:
        """The rows of ``sheet`` agents are given, as ``(number, cells)``, and :data:`NOTE` for a sheet not given whole."""
        for given in (sheets[sheet] for sheets in self.sheets if sheet in sheets):
            rows = [(n, [given[n].get(i, text) for i, text in enumerate(cells, 1)]) for n, cells in rows if n in given]
        return rows, NOTE if self.partly(sheet) else ""


def of(hub, member: dict | None, ref: str, file: dict, data=None, rec: dict | None = None) -> Part | None:
    """The part of ``file``, held by the record ``ref``, that ``member`` is given: None, all of it, for anyone but an agent
    and for a file no module has a say in. ``data``: gives the bytes that are to be read, when they are not the kept file's; ``rec``: the
    record as it is stored, when the caller has it."""
    asked = getattr(hub.pack, "agent_reads", None)
    if not asked or (member or {}).get("kind") != "agent":
        return None
    rec = rec if rec is not None else hub.records.read(*ref.split("/", 1))
    said = []
    for key, fn in sorted(asked.items()):
        try:
            got = fn(hub, rec, file, data or (lambda: hub.db.get_file(file["blob"])[0]))
            if got is not None:
                said.append(_checked(got))
        except Exception as exc:  # noqa: BLE001 - a module's code: what it could not tell apart is not given
            log.warning("%s could not say what agents are given of a file of %s, so they are given none of it: %s", key, ref, type(exc).__name__)
            return Part([], nothing=True)
    return Part(said) if said else None


def _checked(got) -> dict:
    def number(n) -> bool:
        return isinstance(n, int) and not isinstance(n, bool) and n > 0
    if not isinstance(got, dict) or not all(
            isinstance(sheet, str) and isinstance(rows, dict) and all(
                number(n) and isinstance(cells, dict) and all(number(c) and isinstance(w, str) for c, w in cells.items())
                for n, cells in rows.items()) for sheet, rows in got.items()):
        raise TypeError("an answer that is not {sheet: {row number: {column number: words}}}")
    return got


def words(hub, part: Part | None, blob: str, data: bytes, name: str, content_type: str, read):
    """``Hub.file_words`` of a kept file for a reader who is given ``part`` of it (None: all): what ``read``
    (``filetext.text_of`` or ``blocks_of``) makes of that part, None when none of it is given."""
    if part is not None and part.nothing:
        return None
    return hub.file_words(blob, data, name, content_type, read if part is None else functools.partial(read, part=part))
