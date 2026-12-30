"""An agent edits a document live, in Collabora, as tracked changes (issue #193, phase P1).

A person's comment that mentions an agent is the work given to it: ``Coedit.edit(mention, plan)`` takes that mention (a row
of ``mentions``) as the agent's whole authority. Nothing is granted to the agent: it has no ``direct_writes``, and it is not
named on a draft's ``edit_by``. The comment can assign only what its writer could do, so the rules are asked of the
writer: the document must be a draft (not locked, not in review, not the revision in force), and ``Wopi.may_edit`` and
``Wopi.edit_by_refusal`` must let the writer edit it. The agent's token holds for that one mention's file and that one
edit (``Wopi.issue`` with ``mention`` and ``edit``, ``Wopi._acting``), ends with it, and fails at once when the agent is
switched off (``Wopi.verify``).

**The edit plan.** The model never sends an editor command. It returns a plan, ``{"steps": [...]}``, checked here
(:func:`check_plan`) against a schema with a cap on steps:

* ``replace {find, with}``: the words ``find`` become ``with``.
* ``insert {after, text}``: ``text`` is put straight after the words ``after``.
* ``comment {on, text}``: a comment on the words ``on``.
* ``add_row {after, cells}``: one new row in a table, straight after the row whose first cell holds the words ``after``;
  ``cells`` are the new row's texts from the left (at most as many as the row has).
* ``set {cell, value, sheet?, why?}``, in a workbook only: the cell (``B2``) of the sheet (named when the workbook has
  more than one) gets the plain value. A value is never a formula, and the cell must not hold one.

Each ``find``, ``after`` and ``on`` quotes words that must be in the document exactly once. A step that does not match,
or whose effect cannot be read back, is reported as not applied, with the reason, never guessed at: the document is put
back as it was before that step. Nova's own code turns a step into the editor's commands.

**Joining.** The agent joins over Collabora's own websocket (``/cool/<WOPISrc>/ws``: ``coolclient``, ``load``, ``uno``,
``save``), as one more view of the session a person may have open, with no browser. That protocol is internal to
Collabora, so it sits behind four methods (:class:`CoolSocket`: ``join``, ``send_uno``, ``save`` and ``leave``) that
another transport (the editor page in a headless browser, driven by Collabora's PostMessage API) can replace; the CODE
the image ships is pinned, and ``tests/test_coedit.py`` runs the whole scene against the test Collabora, so a CODE that
changes this protocol fails there. Every step is read back from the socket's replies (``statechanged``, ``searchresultselection``,
``comment``, ``textselectioncontent``, ``unocommandresult``), never assumed.

**Workbooks.** Calc over this socket has no change tracking (``.uno:TrackChanges`` is accepted and does nothing: no state is
told, and the saved file holds no revisions: ``docs/plans/coedit-workbooks.md``). So a cell the agent sets carries a
comment instead, which Nova writes itself, in the agent's name: what the cell held, what it holds now and the step's
``why``. The comment is made first, so a cell that already has one is reported as not applied with nothing changed; the
cell is then reached (``.uno:GoToCell``, with a hop to another cell first so that the editor always answers), its old
content read from ``cellformula:``, the value entered (``.uno:EnterString``) and read back from ``cellformula:``. A value
the editor took as something else (a date, the number 7 for 007) is taken back, comment and all. People accept or undo a
change by reading the comment, or in the revision history.

**Track changes** (Writer) are a setting of the whole document. Their state is read when the agent joins (``statechanged:
.uno:TrackChanges``); they are turned on if they were off, and put back as they were before the agent saves.

**Saving.** The agent always saves explicitly, and waits for the save to reach ``Wopi.commit`` (``Wopi.saves``) before it
leaves, whatever Collabora's autosave does (an autosave may carry another view's token). The version is made as the agent,
in the mention's run, and its comment names it. Each step is on the track as ``coedit.step`` and the save as
``coedit.saved``, each with the mention's id; ``coedit.stopped`` says why an edit ended unsaved (the agent switched off,
the time limit, the socket closed, a save Nova refused).

**A reply in a comment thread** (:meth:`Coedit.reply`, phase P6) is the one other thing the seat does, and Nova makes it itself from
the agent's answer text; it is never a step of a model's plan. When an agent's answer to a comment inside the file is due and
people have the file open, the seat joins, finds the parent comment in the list Collabora gives (``commandvalues
.uno:ViewAnnotations``, matched to the mention's comment as ``filecomments`` keys it: author, date and words), sends
``.uno:ReplyComment`` with the parent's ``Id`` and the words, reads back the ``comment`` Add that names the parent, and saves.
The authority is the comment writer's right to comment (``Wopi.may_reply``), not to edit: a document in review takes a reply,
track changes are left alone, and the save is the agent's comments-only version (``Wopi.commit(..., reply=True)``).
The seat's save carries the whole document, with what people have typed and not saved. Where the writer may edit the draft
the save is kept with those words, and the version names as its authors the people who have the document open to edit
(``viewinfo:``; Collabora does not say who typed) and the agent. In review the writer may only comment: a save with changed
words is refused, as before, and the reply stays in the session.

**One fill-in field** (:meth:`Coedit.fill_blank`). In the open session of a Word file, the content control with a given tag is
filled when it holds exactly the mark its caller names, and nothing else: the mark, the field's title and a drop-down's
choices are the caller's, so this knows nothing of who marks blanks or why. The same authority as :meth:`Coedit.allow`. The
fields are listed (``.uno:ExtractDocumentStructure``); the blank is selected by searching for the mark until the hit is the
whole of a control of that title (``contentcontrol:`` says which control the cursor is in), the nth of them when several
blanks share a title; its colour is taken off and the value typed over it, with track changes off for that moment and
put back as they were. A drop-down refuses typing, so it takes one of its own choices by tag
(``.uno:TransformDocumentStructure``), which is used for nothing else: it deletes a comment anchored inside a block control.
The fields are listed again: the value is there and no other field changed, else what was written is taken back. Fields in
a header, footer or footnote, and workbooks, are refused. A file with a field in a header or footer is refused whole,
before anything is joined: CODE, 26.04.7.1 too, ends its document process (a segfault in ``getCommandValues``) listing the
fields of one whose header holds a field it does not show, which the file is after the editor has saved it.

**Stopping.** Each check between steps asks ``Wopi.verify`` again: a switched-off agent's token fails, the steps made so far
are undone in the session, and the socket closes. An edit has a time limit (``EDIT_SECONDS``); past it the same happens.
"""

# ruff: noqa: F821 - ``lib`` is this module's own code, put here when it is loaded
from __future__ import annotations

import json
import re
import time
import unicodedata
import urllib.parse
from contextlib import contextmanager
from html import unescape

from nova import filecomments, filetext
from nova import ids as newid
from nova.hub import Denied, HubError, Invalid, NotFound

MAX_STEPS = 20           # steps in one plan
MAX_QUOTE = 300          # characters of a quoted passage
MAX_TEXT = 2000          # characters of new text or of a comment
MAX_CELLS = 20           # cells in one added row
EDIT_SECONDS = 120.0     # an edit, from the first join to the leave
JOIN_SECONDS = 30.0      # the document loads (a cold one is read by Collabora first)
JOIN_AGAIN = 0.5         # a file Collabora is just closing is asked for again after this
SETTLE_SECONDS = 0.3     # the editor takes in a selection (a table command sent at once is dropped)
ROW_SETTLES = (0.0, 1.0, 2.0)   # before each try at adding a row (a dropped command is sent again after a longer wait)
CELL_SECONDS = 2.0       # the editor says which cell the search selected (it says nothing when it is the one it was in)
STEP_SECONDS = 15.0      # one command's reply
SAVE_SECONDS = 30.0      # the save, answered by Collabora and by Nova
UNDO_SECONDS = 10.0      # taking the steps back after a stop
TEXT_KINDS = {"docx", "doc", "odt", "rtf"}  # what Writer opens
SHEET_KINDS = {"xlsx", "ods"}               # what Calc opens: edited with set steps, a comment on each cell changed
CELL_REPLY = 5.0         # the editor says which cell it went to
MODIFIED = "statechanged: .uno:ModifiedStatus="   # whether the document holds changes nobody has saved
LIST_SECONDS = 10.0      # the editor's list of the comments of the document
REPLY_SECONDS = 60.0     # a reply, from the first join to the leave
MAX_TEXT_READ = 4 * 1024 * 1024  # the words of a document read back for a check
FILLED_KINDS = {"rich-text", "plain-text", "date", "drop-down-list", "combo-box"}  # the content controls fill_blank writes
MAX_SEARCHES = 200       # hits of the mark looked at to find one blank
CONTROL_WAITS = (0.5, 2.0)  # how long a hit waits to hear which control it is in, on the first and the second look
UNDOS_AT_ONCE = 16       # steps a fill's take-back undoes between two looks at the fields
FIELDS = "commandvalues command=.uno:ExtractDocumentStructure?filter:string=contentcontrol"

OPS = {"replace": ("find", "with"), "insert": ("after", "text"), "comment": ("on", "text"), "add_row": ("after", "cells"),
       "set": ("cell", "value")}
OPTIONAL = {"set": {"sheet", "why"}}     # what else a step may carry
CELL = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}")
NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")
ZWJ = "\u200d"           # what Collabora shows in the empty first cell of a row it has just added as a tracked change


def _step_of(row: dict) -> dict:
    """What a track entry says of the workflow step that gave the edit (``{}`` for a comment's mention)."""
    return {"step": row["step"]["id"]} if row.get("step") else {}



def _added_comment(message: str, text: str) -> bool:
    """Whether ``message`` from Collabora says a comment holding ``text`` was added."""
    if not message.startswith("comment:"):
        return False
    try:
        c = json.loads(message[len("comment:"):]).get("comment") or {}
    except ValueError:
        return False
    return c.get("action") == "Add" and text in re.sub(r"<[^>]+>", "", str(c.get("html") or c.get("text") or "")).replace("&amp;", "&")


def _plain(html: str) -> str:
    """The words of a comment's html, as one line of single spaces. A link or a change of look inside a word is no space:
    since CODE 26.04.7 the link of a mention comes back as one link for each letter of the name."""
    words = re.sub(r"</?(?:a|b|i|u|s|em|strong|span|font|sub|sup)(?:\s[^>]*)?>", "", str(html or ""), flags=re.I)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", words)).split())


def _comment_of(message: str) -> dict:
    """The ``comment`` of a ``comment:`` message from Collabora ({} when it is not one, or cannot be read)."""
    if not message.startswith("comment:"):
        return {}
    try:
        c = json.loads(message[len("comment:"):]).get("comment")
    except ValueError:
        return {}
    return c if isinstance(c, dict) else {}


def _added_reply(message: str, text: str, parent: str) -> bool:
    """Whether ``message`` says a comment of ``text`` was added as a reply to the comment whose session id is ``parent``."""
    c = _comment_of(message)
    return c.get("action") == "Add" and str(c.get("parentId")) == str(parent) and _plain(c.get("html") or c.get("text")) == _plain(text)


def _cell_at(ref: str) -> tuple[int, int]:
    """The zero-based column and row of a cell address (``B2`` is 1, 1)."""
    letters = re.match(r"[A-Z]+", ref).group(0)
    col = 0
    for ch in letters:
        col = col * 26 + ord(ch) - 64
    return col - 1, int(ref[len(letters):]) - 1


def _added_cell_comment(message: str, text: str, tab: int, ref: str) -> bool:
    """Whether ``message`` from Collabora says a comment holding ``text`` was added on the cell ``ref`` of sheet number ``tab``."""
    if not _added_comment(message, text):
        return False
    try:
        c = json.loads(message[len("comment:"):]).get("comment") or {}
        col, row = _cell_at(ref)
        return c.get("tab") == tab and str(c.get("cellRange") or "").split()[:2] == [str(col), str(row)]
    except (ValueError, AttributeError):
        return False

class EditRefused(Denied):
    """The edit may not start: the mention is not the agent's to act on, or its writer may not edit this document."""


def file_of(hub, row: dict, rec: dict, rtype: str) -> tuple[str, dict]:
    """The attachment field and the file the mention is about: the one its comment is in (``field`` and ``file``), else
    the record's only office file."""
    rt = hub.record_type(rtype)
    fields = [f for f in rt.fields if f["type"] == "attachment" and f.get("office")]
    if row.get("field"):
        fields = [f for f in fields if f["name"] == row["field"]]
    found = []
    for f in fields:
        now = rec.get(f["path"].removesuffix(".*"))
        for a in (now if isinstance(now, list) else [now]):
            if isinstance(a, dict) and a.get("blob") and (not row.get("file") or a.get("name") == row["file"]):
                found.append((f["name"], a))
    if len(found) != 1:
        raise EditRefused("it is not clear which file to edit (the record holds "
                          f"{'none' if not found else 'several'} that it could be)")
    return found[0]


class Stopped(Exception):
    """The edit must end now: ``why`` says it in words (the agent was switched off, the time limit, the socket closed)."""

    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind, self.why = kind, why


# ------------------------------------------------------------------------------------------------ the plan
def _check_quote(n: int, key: str, v) -> list[str]:
    """The problems of a quoted passage: one line of text, at most ``MAX_QUOTE`` characters."""
    if not isinstance(v, str):
        return [f"step {n}: {key} is required text"]
    if not v.strip() or "\n" in v or "\r" in v:
        return [f"step {n}: {key} quotes words of one line of the document"]
    if len(v) > MAX_QUOTE:
        return [f"step {n}: {key} is longer than {MAX_QUOTE} characters"]
    return []


def _check_text(n: int, op: str, key: str, v) -> list[str]:
    """The problems of new text or a comment: at most ``MAX_TEXT`` characters, plain, and not blank (but a replacement may be)."""
    if not isinstance(v, str):
        return [f"step {n}: {key} is required text"]
    if len(v) > MAX_TEXT:
        return [f"step {n}: {key} is longer than {MAX_TEXT} characters"]
    if op != "replace" and not v.strip():
        return [f"step {n}: {key} is required text"]
    if any(ord(c) < 32 and c not in "\t" for c in v):
        return [f"step {n}: {key} is plain text of one line" if op != "comment" else f"step {n}: {key} has a control character"]
    return []


def _check_cells(n: int, v) -> list[str]:
    """The problems of a new row's cells: a list of one to ``MAX_CELLS`` one-line texts of at most ``MAX_TEXT`` characters,
    at least one with words in it (a cell is plain: no tab, as a row is read back as tab-separated cells)."""
    if not isinstance(v, list) or not v:
        return [f"step {n}: cells is a list of the new row's texts, from the left"]
    if len(v) > MAX_CELLS:
        return [f"step {n}: cells has at most {MAX_CELLS} cells, not {len(v)}"]
    if not all(isinstance(c, str) for c in v):
        return [f"step {n}: each cell is text"]
    if any(len(c) > MAX_TEXT for c in v):
        return [f"step {n}: a cell is longer than {MAX_TEXT} characters"]
    if any(any(ord(ch) < 32 for ch in c) for c in v):
        return [f"step {n}: each cell is plain text of one line"]
    if not any(c.strip() for c in v):
        return [f"step {n}: cells holds no words"]
    return []


def _check_set(n: int, st: dict) -> tuple[list[str], dict]:
    """The problems of a ``set`` step, and its normalised form: the cell is an address (``B2``, upper case), the value plain
    text or a number (as text: a formula, which starts with ``=``, or a sign that does not make a number, is not entered: put
    an apostrophe first to enter such words), ``sheet`` and ``why`` one line each when given."""
    bad, out = [], {"op": "set"}
    cell = st.get("cell")
    if not isinstance(cell, str) or not CELL.fullmatch(cell.strip().upper()):
        bad.append(f"step {n}: cell is the address of one cell, such as B2")
    else:
        out["cell"] = cell.strip().upper()
    v = st.get("value")
    if isinstance(v, bool) or not isinstance(v, (str, int, float)):
        bad.append(f"step {n}: value is the text or the number to put in the cell")
    elif isinstance(v, float) and v != v or v in (float("inf"), float("-inf")):
        bad.append(f"step {n}: value is not a number")
    else:
        v = v if isinstance(v, str) else repr(v)
        if not v.strip() or "\n" in v or "\r" in v or any(ord(c) < 32 for c in v):
            bad.append(f"step {n}: value is plain text of one line, not empty")
        elif len(v) > MAX_TEXT:
            bad.append(f"step {n}: value is longer than {MAX_TEXT} characters")
        elif v.startswith("=") or (v[0] in "+-" and not NUMBER.fullmatch(v)):
            bad.append(f"step {n}: value starts like a formula, and the agent enters no formulas (start it with an apostrophe to enter the words)")
        else:
            out["value"] = v
    for key in ("sheet", "why"):
        if key in st:
            found = _check_quote(n, key, st[key]) if key == "sheet" else (
                [] if isinstance(st[key], str) and st[key].strip() and "\n" not in st[key] and len(st[key]) <= MAX_TEXT and
                not any(ord(c) < 32 for c in st[key]) else [f"step {n}: why is one line of at most {MAX_TEXT} characters"])
            bad.extend(found)
            if not found:
                out[key] = st[key]
    return bad, out


def check_plan(plan) -> list[dict]:
    """The plan's steps, each ``{op, <its quote>, <its words>}`` (``add_row``'s words are its list of cells; ``set`` may carry ``sheet`` and ``why``), when the plan fits the schema; else :class:`Invalid` with every
    problem in words. ``plan`` is ``{"steps": [...]}`` or the list itself. At most ``MAX_STEPS`` steps; a quoted passage is
    one line of at most ``MAX_QUOTE`` characters, new text and a comment at most ``MAX_TEXT``; nothing else is allowed in a
    step, so a model cannot slip in a command."""
    steps = plan.get("steps") if isinstance(plan, dict) and set(plan) <= {"steps", "reason"} else plan
    if not isinstance(steps, list):
        raise Invalid('an edit plan is {"steps": [...]}: a list of replace, insert, comment, add_row and set steps')
    if not steps:
        raise Invalid("the edit plan has no steps")
    if len(steps) > MAX_STEPS:
        raise Invalid(f"an edit plan has at most {MAX_STEPS} steps, not {len(steps)}")
    problems, out = [], []
    for n, st in enumerate(steps, 1):
        op = st.get("op") if isinstance(st, dict) else None
        if op not in OPS:
            problems.append(f"step {n}: op is one of {', '.join(OPS)}")
            continue
        quote, words = OPS[op]
        extra = set(st) - {"op", quote, words} - OPTIONAL.get(op, set())
        if extra:
            problems.append(f"step {n}: {', '.join(sorted(map(str, extra)))} is not part of a {op} step")
            continue
        if op == "set":
            found, step = _check_set(n, st)
            problems.extend(found)
            if not found:
                out.append(step)
            continue
        found = _check_quote(n, quote, st.get(quote)) + (_check_cells(n, st.get(words)) if op == "add_row"
                                                          else _check_text(n, op, words, st.get(words)))
        problems.extend(found)
        if not found:
            out.append({"op": op, quote: st[quote], words: st[words] if op != "add_row" else list(st[words])})
    if problems:
        raise Invalid("; ".join(problems[:6]))
    return out


def _one_line(v: str) -> str:
    """Untrusted words as one line of plain text: a run of tabs and line breaks is one space, every other control character
    (and a lone surrogate or a non-character, which no file holds) is dropped."""
    v = re.sub(r"[\t\n\x0b\x0c\r\u0085\u2028\u2029]+", " ", v)
    return "".join(c for c in v if unicodedata.category(c) not in ("Cc", "Cs") and c not in "\ufffe\uffff").strip()


class Blank:
    """One fill-in field to write, as :meth:`Coedit.fill_blank` was asked, checked (:func:`check_blank`). A plain class: a module's
    lib/ code is not an importable module, which dataclasses need."""

    def __init__(self, tag: str, value: str, mark: str, title: str, choices: tuple[str, ...]):
        self.tag, self.value, self.mark, self.title, self.choices = tag, value, mark, title, choices
        self.outside: set = set()    # (tag, id) of the fields that are not in the body
        self.colours: dict = {}      # (tag, id) -> the colour of a field's words, as the file has it


def check_blank(tag, value, mark, title="", choices=()) -> Blank:
    """The blank to fill, when the arguments are what they must be; else :class:`Invalid` in words. ``value`` is untrusted:
    it is kept as one line of plain text (:func:`_one_line`) of at most ``MAX_TEXT`` characters."""
    if not isinstance(tag, str) or not tag or len(tag) > MAX_QUOTE:
        raise Invalid("the field is named by its tag")
    for name, words in (("mark", mark), ("title", title)):
        if not isinstance(words, str) or words != _one_line(words) or len(words) > MAX_QUOTE or (name == "mark" and not words):
            raise Invalid(f"the {name} is one line of at most {MAX_QUOTE} characters")
    if not isinstance(value, str):
        raise Invalid("the value is text")
    value = _one_line(value)
    if not value:
        raise Invalid("the value is empty")
    if len(value) > MAX_TEXT:
        raise Invalid(f"the value is longer than {MAX_TEXT} characters")
    if mark in value:
        raise Invalid("the value holds the mark, so the field would still read as blank")
    if isinstance(choices, str) or not all(isinstance(c, str) for c in choices):
        raise Invalid("the choices are a list of texts")
    return Blank(tag=tag, value=value, mark=mark, title=title, choices=tuple(choices))


def report_words(steps: list[dict], result: dict) -> str:
    """What the agent tells the thread after an edit: each step in order, what it asked and whether it was applied (and if not,
    why), then whether the changes were saved (the version) or why not. Plain words, made here, so a reply never depends on
    what a model says of its own edit."""
    def q(v: str) -> str:
        return "\u201c" + v + "\u201d"
    lines = []
    for st, got in zip(steps, result["steps"]):
        op = st["op"]
        what = (f"replace {q(st['find'])} with {q(st['with'])}" if op == "replace" else
                f"insert {q(st['text'])} after {q(st['after'])}" if op == "insert" else
                f"add a row after {q(st['after'])} with the cells {', '.join(q(c) for c in st['cells'])}" if op == "add_row" else
                f"set {st['cell']}" + (f" of {q(st['sheet'])}" if st.get("sheet") else "") + f" to {q(st['value'])}" if op == "set" else
                f"comment {q(st['text'])} on {q(st['on'])}")
        lines.append(f"Step {got['n']}, {what}: " + ("applied." if got["applied"] else f"not applied: {got['why']}"))
    n, total = result["applied"], len(steps)
    if result["stopped"]:
        head = f"The edit stopped before it was saved, so nothing was changed in the document: {result['stopped']}."
    elif result["saved"]:
        book = all(st["op"] == "set" for st in steps)
        head = (f"I made {n} of {total} step{'s' if total != 1 else ''} as " + ("changes, each with a comment on its cell," if book else "tracked changes")
                + " and saved them" + (f" as version {result['version']}" if result.get("version") else "")
                + (". Each comment says what the cell held; put that back to undo a change." if book
                   else ". Accept or reject each change in the document."))
    else:
        head = f"I changed nothing: none of the {total} step{'s' if total != 1 else ''} could be applied."
    return "\n".join([head, *lines])


# ------------------------------------------------------------------------------------------------ the transport (b)
def place(wopi, fid: str, token: str, ttl: int) -> tuple[str, str]:
    """Where a view of Nova's own joins: Collabora's address as Nova reaches it, and the file's as Collabora does, with the view's token."""
    return (wopi.cool.discovery_url.rsplit("/hosting/discovery", 1)[0],
            f"{wopi.cool.wopi_base}/wopi/files/{fid}?access_token={urllib.parse.quote(token)}&access_token_ttl={ttl}")


class CoolSocket:
    """One view of a document on Collabora's own websocket: ``join``, ``send_uno``, ``save`` and ``leave``. What Collabora
    says is kept in ``log`` (text frames only; the tiles it draws are dropped) and looked for with :meth:`wait`. A
    transport that replaces this one keeps these four methods and ``wait``/``mark``."""

    def __init__(self, base: str, origin: str, *, deadline: float):
        self.base, self.origin, self.deadline = base.rstrip("/"), origin, deadline
        self.sock: lib.coolws.Socket | None = None
        self.log: list[str] = []
        self.kind = ""     # what Collabora opened the document as: "text", "spreadsheet", ...

    def _left(self, cap: float) -> float:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise Stopped("time", "the time allowed for this edit ran out")
        return min(left, cap)

    def join(self, docurl: str) -> None:
        """Load the document as this view and wait until it has: its first ``status`` (and the state it starts in). A file
        Collabora is closing just then (the last who had it open left a moment ago) is refused until it has closed, so it is
        asked for again, as Collabora's own page does."""
        end = time.monotonic() + JOIN_SECONDS
        while not (first := self._load(docurl)).startswith("status:"):
            self.leave()
            if time.monotonic() >= end:
                raise Stopped("lost", "Collabora was still closing the document from the last time it was open")
            time.sleep(self._left(JOIN_AGAIN))
        try:
            self.kind = str(json.loads(first[len("status:"):]).get("type") or "")
        except ValueError:
            self.kind = ""
        if self.kind == "text":   # (Calc tells no such state)
            # the state the document is in (whether track changes are on) is told after the first status, among the rest
            self.wait(lambda m: m.startswith("statechanged: .uno:TrackChanges="), STEP_SECONDS, "the state of track changes",
                      required=False)

    def _load(self, docurl: str) -> str:
        """Ask for the document: its first ``status``, or Collabora's word that it is closing the file."""
        return self.wait(lambda m: m.startswith("status:") or (m.startswith("error:") and "kind=docunloading" in m), JOIN_SECONDS,
                         "the document to load", since=self.ask(docurl))

    def ask(self, docurl: str) -> int:
        """Connect and ask for the document; the position in ``log`` to read the answer from."""
        src = urllib.parse.quote(docurl.split("?", 1)[0], safe="")
        scheme = "wss" if self.base.startswith("https") else "ws"
        host = self.base.split("://", 1)[1]
        at = self.mark()
        try:
            self.sock = lib.coolws.Socket(f"{scheme}://{host}/cool/{urllib.parse.quote(docurl, safe='')}/ws?WOPISrc={src}&compat=/ws",
                                      headers={"Origin": self.origin}, timeout=self._left(JOIN_SECONDS))
            self.sock.send("coolclient 0.1")
            self.sock.send(f"load url={docurl} accessibilitystate=false lang=en timezone=UTC deviceFormFactor=desktop")
        except (OSError, lib.coolws.Closed) as exc:
            raise Stopped("socket", f"Collabora could not be joined: {exc}") from exc
        return at

    def mark(self) -> int:
        return len(self.log)

    def pump(self, seconds: float) -> str | None:
        """Read one message (kept in ``log``) within ``seconds``; None when none came."""
        try:
            msg = self.sock.recv(seconds)
        except lib.coolws.Closed as exc:
            raise Stopped("socket", f"Collabora closed the session: {exc}") from exc
        if isinstance(msg, str):
            self.log.append(msg)
            return msg
        return None

    def wait(self, want, seconds: float, what: str, *, since: int = 0, required: bool = True) -> str | None:
        """The first message from ``since`` on that ``want`` (a function of its text) accepts, looking for at most ``seconds``
        and never past the edit's deadline; else a :class:`Stopped` (or None when it is not ``required``)."""
        end = min(time.monotonic() + seconds, self.deadline)
        seen = since
        while True:
            for m in self.log[seen:]:
                if want(m):
                    return m
            seen = len(self.log)
            left = end - time.monotonic()
            if left <= 0:
                if required:
                    if time.monotonic() >= self.deadline:
                        raise Stopped("time", "the time allowed for this edit ran out")
                    raise Stopped("lost", f"Collabora did not answer: no reply to say {what}")
                return None
            self.pump(min(left, 0.25))

    def settle(self, seconds: float) -> None:
        """Take in what Collabora says for ``seconds`` (a table command needs the editor to have taken the selection in)."""
        end = time.monotonic() + seconds
        while (left := min(end, self.deadline) - time.monotonic()) > 0:
            self.pump(min(left, 0.1))

    def send_uno(self, command: str, args: dict | None = None) -> int:
        """Send a command; the position in ``log`` to read its replies from."""
        at = self.mark()
        try:
            self.sock.send(f"uno {command}" + (" " + json.dumps(args) if args else ""))
        except (OSError, lib.coolws.Closed) as exc:
            raise Stopped("socket", f"Collabora closed the session: {exc}") from exc
        return at

    def send(self, line: str) -> int:
        at = self.mark()
        try:
            self.sock.send(line)
        except (OSError, lib.coolws.Closed) as exc:
            raise Stopped("socket", f"Collabora closed the session: {exc}") from exc
        return at

    def save(self) -> int:
        """Ask for an explicit save (the view's own token carries it); the position to read its answer from."""
        return self.send("save dontTerminateEdit=1 dontSaveIfUnmodified=0")

    def leave(self) -> None:
        if self.sock:
            self.sock.close()
            self.sock = None


def _s(v: str) -> dict:
    return {"type": "string", "value": v}


def _l(v: int) -> dict:
    return {"type": "long", "value": v}


FIND, REPLACE = 0, 2   # SvxSearchCmd: the search item's commands that are used (find one, replace the selected one)


# ------------------------------------------------------------------------------------------------ one edit
class Edit:
    """What one edit is, once it is allowed: the mention, the agent, the one whose comment it is, the file."""

    def __init__(self, id: str, mention: dict, agent: dict, writer: dict, ref: str, field: str, sess: dict, deadline: float):
        self.id, self.mention, self.agent, self.writer = id, mention, agent, writer
        self.ref, self.field, self.sess, self.deadline = ref, field, sess, deadline
        self.token, self.ttl = "", 0
        self.steps: list[dict] = []


class Coedit:
    def __init__(self, wopi, *, transport=CoolSocket, edit_seconds: float | None = None):
        self.wopi, self.hub = wopi, wopi.hub
        self.transport = transport
        self.edit_seconds = EDIT_SECONDS if edit_seconds is None else edit_seconds

    # -------------------------------------------------------------------------------------------- may it start
    def offer(self, mention_id: str) -> str:
        """``""`` when the agent may edit for this mention now, else why not in words. The same rules as :meth:`allow`, asked
        quietly: nothing is joined, opened or put on the track (the runner asks it to know whether to offer ``edit_file``)."""
        try:
            self.allow(mention_id, quiet=True)
        except Denied as exc:
            return str(exc) or "the agent may not edit here"
        except HubError as exc:
            return str(exc) or "the agent may not edit here"
        return ""

    def allow(self, mention_id: str, *, quiet: bool = False) -> Edit:
        """Whether the agent may edit now, as the mention's comment assigned it, and what edit that is. :class:`EditRefused`
        in words when not (and ``coedit.refused`` on the track): the mention is not open or not for an agent that acts, the
        comment's writer is not an active person who may edit this draft, the document is not a draft."""
        hub, w = self.hub, self.wopi
        row = hub.db.mentions.get(mention_id)
        if not row:
            raise NotFound(f"there is no mention {mention_id}")
        try:
            agent = hub.member(row["member"])
        except HubError:
            agent = None
        if not agent or agent.get("kind") != "agent" or agent.get("status") != "active":
            raise EditRefused("the agent this comment mentions is not active, so it edits nothing")

        def refuse(why: str):
            if not quiet:
                hub.db.surviving(lambda: hub.track.append(agent, "coedit.refused", row["ref"], run_id=row.get("run"),
                                                          data={"mention": mention_id, "why": why[:300], **_step_of(row)}))
            raise EditRefused(why)
        if row.get("answered") or row.get("declined") or row.get("deleted"):
            refuse("this mention is closed (answered, put aside or deleted), so it asks nothing more of the agent")
        if hub.is_web_agent(agent):
            refuse(f"{agent['name']} reads outside words, so it writes no document: it only answers")
        try:
            writer = hub.member(row.get("writer") or row["by"])
        except HubError:
            writer = None
        if not writer or writer.get("kind") != "person" or writer.get("status") != "active":
            refuse(("only a person's move gives an agent work, and the person who made this one is not here"
                    if row.get("step") else
                    "only a person's comment gives an agent work, and the person who wrote this one is not here"))
        ref = row["ref"]
        rtype = ref.split("/", 1)[0]
        asks = "their move" if row.get("step") else "their comment"
        # the comment can assign only what its writer could do: the document must be one they may edit, and a draft
        try:
            rec = hub.read_record(writer, ref)
            fld, att = self._file_of(row, rec, rtype)
            ext = lib.collabora.extension(att.get("name") or "", att.get("contentType") or "")
            if ext not in TEXT_KINDS | SHEET_KINDS:
                refuse(f"{att.get('name') or 'this file'} is not a text document or a workbook: the agent edits Word and Excel files")
            if w.only_in_force(writer, ref):
                refuse("the revision in force is not edited: this document is being revised, and its draft is not "
                       f"{writer['name']}'s to edit")
            if w.locked(rec):
                refuse("this document is not a draft (it is released, in review or otherwise locked): an agent edits a "
                       "draft only. A person starts a revision first")
            if w.comment_state(rec):
                refuse("this document is in review: only comments are kept in it, and an agent edits a draft")
            why = w.edit_by_refusal(writer, rec)
            if why:
                refuse(f"{writer['name']} may not edit this document, so {asks} cannot ask an agent to: {why}")
            if not w.may_edit(writer, rec, fld, name=att.get("name") or "", ctype=att.get("contentType") or ""):
                refuse(f"{writer['name']} may not edit this document, so {asks} cannot ask an agent to")
            # the agent itself: it reads the record, may change it where the scheme lets it, and is let in the draft
            hub.require_listed(agent, "view", ref, "read this record")
            hub.read_record(agent, ref)
            if not hub.may(agent, "edit", ref, by_hand=False):
                refuse(f"{agent['name']} may not change {hub.records_words(rtype)}, so it cannot edit this document")
            from nova.mentions import mentions_of
            mentions_of(hub)._reach_checks(agent, ref)
        except EditRefused:
            raise
        except HubError as exc:
            refuse(str(exc))
        if quiet:
            return Edit(id="", mention=row, agent=agent, writer=writer, ref=ref, field=fld, sess={}, deadline=0.0)
        sess = w.open(writer, ref, fld, att["blob"])
        if sess.get("in_force") or sess.get("past") is not None:
            refuse("the revision in force is not edited")
        eid = newid.new("ce-")
        return Edit(id=eid, mention=row, agent=agent, writer=writer, ref=ref, field=fld, sess=sess,
                    deadline=time.monotonic() + self.edit_seconds)

    def _file_of(self, row: dict, rec: dict, rtype: str) -> tuple[str, dict]:
        return file_of(self.hub, row, rec, rtype)

    # -------------------------------------------------------------------------------------------- the seat
    def _seat(self, ed: Edit, **marks):
        """The session told of this edit (``marks``), a token for it, and the socket that will join: ``(sock, docurl)``.
        The token is for this mention's file and this edit only."""
        w = self.wopi
        w.db.update({"_id": ed.sess["_id"]},
                    {"$set": {f"coedit.{ed.id}": {"mention": ed.mention["id"], "by": ed.agent["id"], **marks}}})
        ed.token, ed.ttl = w.issue(ed.agent, ed.sess["_id"], write=True, origin=w.cool.origin,
                                   ttl=int(self.edit_seconds) + 120, mention=ed.mention["id"], edit=ed.id)
        base, docurl = place(w, ed.sess["_id"], ed.token, ed.ttl)
        return self.transport(base, w.cool.origin, deadline=ed.deadline), docurl

    def _leave(self, ed: Edit, sock, *, wrote: bool = False) -> None:
        """The seat's token ends, and then its place in the session. A person who typed and left before it did has saved nothing,
        and Collabora saves the session only now, with the seat's token: so the session is told (``left``, read by
        ``Wopi._left_behind``) who had it open to edit, whether it held unsaved changes, and whether something of the agent's
        may still be in it (``wrote``)."""
        db, sid = self.wopi.db, ed.sess["_id"]
        try:
            entry = ((db.get(sid) or {}).get("coedit") or {}).get(ed.id) or {}
            told = {f"left.{k}": True for k, v in (("wrote", wrote), ("unsaved", entry.get("unsaved"))) if v}
            db.update({"_id": sid}, {"$unset": {f"coedit.{ed.id}": ""}, **({"$set": told} if told else {}), "$addToSet": {
                "left.agents": ed.agent["id"], "left.people": {"$each": self._editing_views(sock, ever=True)}}})
        finally:
            sock.leave()

    # -------------------------------------------------------------------------------------------- whose words a save carries
    def _note(self, ed: Edit, **seen) -> None:
        """Keep what the seat has seen in the session's entry for this edit, where ``Wopi._put_file`` reads it."""
        self.wopi.db.update({"_id": ed.sess["_id"]}, {"$set": {f"coedit.{ed.id}.{k}": v for k, v in seen.items()}})

    def _reading(self, ed: Edit, sock) -> None:
        """After joining and before the seat changes anything: whether the session holds changes nobody has saved, and who
        has it open to edit. Only then are those people authors of what the seat saves (``Wopi._carries``). The editor tells
        a view that joins (``ModifiedStatus``), and tells it again when a person's change makes it so; not told counts as
        unsaved. An autosave clears it: what it took is in Nova by then, with the person whose token carried it named. But a
        save Collabora made with the seat's own token before this reading named nobody (``early``): it counts as unsaved.

        Changes made after this reading are told apart from the seat's own by what is saved: a reply changes no words, a
        fill writes only its value over its mark, a cell edit only its cells, and a text edit compares the words it reads
        before each step and before the save with the words it left (:meth:`_watch`). Not seen: a change of formatting alone
        made after the reading, and, in a text edit, words typed after it in a header, a footer or a footnote."""
        sock.settle(SETTLE_SECONDS)      # what the editor has to say of the latest typing is taken in
        sock.wait(lambda m: m.startswith(MODIFIED), CELL_REPLY, "whether it is saved", required=False)
        told = next((m for m in reversed(sock.log) if m.startswith(MODIFIED)), "")
        entry = ((self.wopi.db.get(ed.sess["_id"]) or {}).get("coedit") or {}).get(ed.id) or {}
        self._note(ed, unsaved=bool(entry.get("early")) or told != MODIFIED + "false", views=self._editing_views(sock))

    @staticmethod
    def _watch(sock, words: str) -> None:
        """The words as a text edit reads them before it changes them, or before it saves: other than it last left them
        (``sock.left``), a person has changed them (``sock.person``)."""
        words = words.replace(ZWJ, "")
        if getattr(sock, "left", words) != words:
            sock.person = True
        sock.left = words
        if not getattr(sock, "made", False):
            sock.first = words      # as they were before the seat's first change (:meth:`_take_back`)

    # -------------------------------------------------------------------------------------------- the edit
    def edit(self, mention_id: str, plan) -> dict:
        """Apply ``plan`` to the document the mention is about, as tracked changes by the mentioned agent, then save and
        leave. Returns ``{edit, steps: [{n, op, applied, why}], applied, saved, version, stopped}``; ``stopped`` is the words
        of why the edit ended without a save ("" when it did not). Raises :class:`EditRefused` or :class:`Invalid` before
        anything is joined."""
        steps = check_plan(plan)
        ed = self.allow(mention_id)
        ed.steps = steps
        hub, w = self.hub, self.wopi
        who, run = ed.agent, ed.mention.get("run")
        base = {"mention": mention_id, "edit": ed.id, **_step_of(ed.mention)}
        result = {"edit": ed.id, "steps": [], "applied": 0, "saved": False, "version": None, "stopped": ""}
        sock, docurl = self._seat(ed)
        done: list[int] = []     # the undo steps each applied step added (so a stop can take them back)
        wrote = False            # whether something of the agent's may be in the session and in no version
        track_was: bool | None = None
        try:
            sock.join(docurl)
            state = self._read_state(sock)
            book = state["kind"] == "spreadsheet"
            if not state["text"] and not book:
                raise Stopped("kind", "Collabora did not open this as a text document or a workbook, which is all the agent edits")
            if not book:   # read before the flag is: what is typed before this read makes the flag, what is typed after it differs
                self._watch(sock, self._words(sock))
            self._reading(ed, sock)
            cells: list[list[str]] = []   # the cells set, for a workbook
            if not book:   # (a workbook has no change tracking: its cells carry a comment each)
                track_was = state["track"]
                if track_was is None:
                    raise Stopped("lost", "Collabora did not say whether track changes are on, so nothing is changed")
                if not track_was:
                    self._set_track(sock, True)
            for n, st in enumerate(steps, 1):
                self._alive(ed, sock)
                out = {"n": n, "op": st["op"]}
                wrote = True
                try:
                    undo = self._apply(sock, who, st)
                    out.update(applied=True, why="")
                    done.append(undo)
                    sock.made = True
                    if st["op"] == "set":
                        cells.append([st.get("sheet") or self._sheets(sock)[0][0], st["cell"]])
                except StepNotApplied as exc:
                    out.update(applied=False, why=str(exc))
                    wrote = bool(done)
                result["steps"].append(out)
                hub.track.append(who, "coedit.step", ed.ref, run_id=run,
                                 data={**base, "n": n, "op": st["op"], "applied": out["applied"], "why": out["why"][:300]})
            result["applied"] = sum(1 for s in result["steps"] if s["applied"])
            self._alive(ed, sock)
            if track_was is False:
                self._set_track(sock, False)
                track_was = None  # put back
            if result["applied"]:
                if book:
                    self._note(ed, cells=cells)
                else:
                    self._watch(sock, self._words(sock))
                self._save(ed, sock, result)
                wrote = False
        except Stopped as exc:
            result["stopped"] = exc.why
            result["applied"] = sum(1 for s in result["steps"] if s["applied"])   # (a stop in the middle of the steps: those done so far)
            if wrote:  # what was made in the session and not saved is taken back
                wrote = not self._take_back(sock, done, track_was)
            hub.db.surviving(lambda: hub.track.append(who, "coedit.stopped", ed.ref, run_id=run,
                                                      data={**base, "kind": exc.kind, "why": exc.why[:300],
                                                            "applied": result["applied"]}))
        finally:
            self._leave(ed, sock, wrote=wrote)
        return result

    # -------------------------------------------------------------------------------------------- one fill-in field
    def fill_blank(self, mention_id: str, tag: str, value: str, *, mark: str, title: str = "", choices=()) -> dict:
        """Write ``value`` into the fill-in field ``tag`` of the Word file the mention is about, in its open session, when the
        field holds exactly ``mark``; then save, as the mentioned agent, and leave. ``title`` is the field's title (its alias),
        ``choices`` a drop-down's list, which ``value`` must be one of. Every field with that tag is filled, or none is.

        Returns ``{edit, applied, why, saved, version, stopped}``: ``why`` says why it was not applied (``not blank`` when the
        field holds anything but the mark), ``stopped`` why it ended without a save. Raises :class:`Invalid` for arguments
        that cannot be, and :class:`EditRefused` when the agent may not edit (:meth:`allow`) or the file is not a Word file,
        before anything is joined."""
        blank = check_blank(tag, value, mark, title, choices)
        ed = self.allow(mention_id)
        hub, w = self.hub, self.wopi
        who, run = ed.agent, ed.mention.get("run")
        base = {"mention": mention_id, "edit": ed.id, **_step_of(ed.mention)}
        if lib.collabora.extension(ed.sess["name"], ed.sess.get("contentType") or "") != "docx":
            why = f"{ed.sess['name']} is not a Word file (.docx): only a Word file's fill-in fields are filled"
            hub.db.surviving(lambda: hub.track.append(who, "coedit.refused", ed.ref, run_id=run, data={**base, "why": why[:300]}))
            raise EditRefused(why)
        result = {"edit": ed.id, "applied": False, "why": "", "saved": False, "version": None, "stopped": ""}

        def noted():
            hub.track.append(who, "coedit.step", ed.ref, run_id=run, data={
                **base, "n": 1, "op": "fill_blank", "tag": blank.tag, "applied": result["applied"], "why": result["why"][:300]})
        held = hub.db.get_file(w.current_blob(ed.sess))
        outside = filetext.docx_outside_controls(held[0]) if held else []
        blank.colours = filetext.docx_control_colours(held[0]) if held else {}
        blank.outside = {(tag_, id_) for _, tag_, id_ in outside}
        if any(where in ("header", "footer") for where, _, _ in outside):
            # listing the fields of such a file, once the editor has saved it, ends the editor's process for everyone in it
            result["why"] = ("this document has a fill-in field in a header or footer: such a field is not filled, and nor is "
                             "any other of the document, as the editor crashes listing its fields")
        elif any(t == blank.tag for t, _ in blank.outside):
            result["why"] = "a field in a footnote is not filled"
        if result["why"]:
            noted()
            return result
        sock, docurl = self._seat(ed)
        written: dict = {}    # {index: the colour it had} of the fields written, filled in as they are
        wrote = False
        try:
            sock.join(docurl)
            if not self._read_state(sock)["text"]:
                raise Stopped("kind", "Collabora did not open this as a text document")
            self._alive(ed, sock)
            self._reading(ed, sock)
            try:
                self._write_blank(ed, sock, blank, written)
                result["applied"] = True
            except StepNotApplied as exc:
                result["why"] = str(exc)
            noted()
            if result["applied"]:
                self._alive(ed, sock)
                saved = {"applied": 1}
                self._note(ed, filled={"mark": blank.mark, "value": blank.value, "n": len(written)})
                self._save(ed, sock, saved)
                result.update(saved=True, version=saved["version"])
        except Stopped as exc:
            result["stopped"] = exc.why
            wrote = bool(written) and not result["saved"]
            if wrote and self._take_blank_back(sock, blank, written):
                wrote = result["applied"] = False
            hub.db.surviving(lambda: hub.track.append(who, "coedit.stopped", ed.ref, run_id=run, data={
                **base, "kind": exc.kind, "why": exc.why[:300], "applied": int(result["applied"])}))
        finally:
            self._leave(ed, sock, wrote=wrote)
        return result

    @staticmethod
    def _fields(sock) -> list[dict]:
        """The content controls of the document as the session holds it now, in the editor's order: ``{id, tag, alias,
        content, type}`` each."""
        at = sock.send(FIELDS)
        got = sock.wait(lambda m: m.startswith("commandvalues:") and "DocStructure" in m, STEP_SECONDS,
                        "the fields of the document", since=at)
        try:
            found = json.loads(got[len("commandvalues:"):])["DocStructure"]
            keys = sorted((k for k in found if k.startswith("ContentControls.ByIndex.")), key=lambda k: int(k.rsplit(".", 1)[1]))
            return [{"id": str(found[k].get("id", "")), **{n: str(found[k].get(n) or "") for n in ("tag", "alias", "content", "type")}}
                    for k in keys]
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise Stopped("lost", "Collabora's list of the document's fields could not be read") from exc

    def _select_blank(self, sock, blank: Blank, i: int, words: str) -> dict:
        """Select ``words``, which are the whole of field number ``i``: what the editor says of the control it is in.
        :class:`StepNotApplied` when the field no longer holds them, or the search does not reach it."""
        now = self._fields(sock)
        if i >= len(now) or now[i]["content"] != words:
            raise StepNotApplied("not blank: the field changed while it was being filled")
        # the fields before it with the same title and the same words are found first: it is the nth such hit
        nth = sum(1 for c in now[:i + 1] if (c["alias"], c["content"]) == (blank.title, words)
                  and (c["tag"], c["id"]) not in blank.outside)
        for wait in CONTROL_WAITS:
            got = self._search_control(sock, words, blank.title, nth, wait)
            if got is not None:
                sock.settle(SETTLE_SECONDS)      # the editor takes the selection in: a command sent at once can be dropped
                return got
        raise StepNotApplied("the field was not found in the text of the document")

    def _search_control(self, sock, words: str, title: str, nth: int, wait: float) -> dict | None:
        """Search ``words`` from the start until the ``nth`` hit that is the whole of a control titled ``title``; what the
        editor says of that control, or None."""
        def said(m: str) -> dict:
            try:
                return json.loads(m[len("contentcontrol:"):]) if m.startswith("contentcontrol:") else {}
            except ValueError:
                return {}
        start = sock.mark()
        sock.send_uno(".uno:GoToStartOfDoc")
        first = None
        for _ in range(MAX_SEARCHES):
            at = sock.send_uno(".uno:ExecuteSearch", {"SearchItem.SearchString": _s(words), "SearchItem.Command": _l(FIND),
                                                      "SearchItem.Backward": {"type": "boolean", "value": False}})
            got = sock.wait(lambda m: m.startswith(("searchresultselection:", "searchnotfound:")), STEP_SECONDS,
                            "the field to be found", since=at)
            if got.startswith("searchnotfound:"):
                return None
            try:
                rect = json.loads(got[len("searchresultselection:"):])["searchResultSelection"][0]["rectangles"]
            except (ValueError, KeyError, IndexError, TypeError):
                return None
            if rect == first:      # the search has come round to the start again
                return None
            first = first or rect
            # the control's rectangles are the hit's own only when it holds these words and nothing else
            hit = sock.wait(lambda m: said(m).get("rectangles") == rect, wait, "the control", since=start, required=False)
            if hit is None:        # the editor says nothing when the cursor is where it last said it was
                last = next((m for m in reversed(sock.log) if m.startswith("contentcontrol:")), "")
                hit = last if said(last).get("rectangles") == rect else None
            if hit is not None and said(hit).get("alias", "") == title:
                nth -= 1
                if nth == 0:
                    return said(hit)
        return None

    @contextmanager
    def _untracked(self, sock):
        """Track changes off while the block runs, and as they were afterwards, however it ends."""
        was = self._read_state(sock)["track"]
        if was is None:
            raise Stopped("lost", "Collabora did not say whether track changes are on, so nothing is changed")
        try:
            if was:
                self._set_track(sock, False)
            yield
        except BaseException:
            if was:      # best effort: what failed may be the socket
                try:
                    sock.deadline = max(sock.deadline, time.monotonic() + UNDO_SECONDS)
                    sock.settle(SETTLE_SECONDS)
                    if not self._read_state(sock)["track"]:
                        self._set_track(sock, True)
                except (Stopped, OSError, lib.coolws.Closed):
                    pass
            raise
        if was:
            self._set_track(sock, True)

    def _write_blank(self, ed: Edit, sock, blank: Blank, written: dict) -> None:
        """Fill the field, noting in ``written`` (``{index: colour it had}``) each one as it is written, so that a stop can
        take them back. :class:`StepNotApplied`, with the document as it was, when it is not blank, cannot be written, or
        the fields read back are not the ones asked."""
        before = self._fields(sock)
        mine = [i for i, c in enumerate(before) if c["tag"] == blank.tag and (c["tag"], c["id"]) not in blank.outside]
        if not mine:
            raise StepNotApplied("there is no fill-in field with that tag in the body of the document")
        if any(before[i]["content"] != blank.mark for i in mine):
            raise StepNotApplied("not blank: the field does not hold the mark alone")
        if any(before[i]["alias"] != blank.title for i in mine):
            raise StepNotApplied("the field with that tag has another title")
        kinds = {before[i]["type"] for i in mine}
        listed = "drop-down-list" in kinds
        if not kinds <= FILLED_KINDS or (listed and len(kinds) > 1):
            raise StepNotApplied(f"a {' and '.join(sorted(kinds))} field is not filled")
        if listed and blank.value not in blank.choices:
            raise StepNotApplied("the value is not one of the choices of the list")
        with self._untracked(sock):
            try:
                for i in mine:
                    self._alive(ed, sock)
                    control = self._select_blank(sock, blank, i, blank.mark)
                    if listed and "items" in control and blank.value not in control["items"]:
                        raise StepNotApplied("the value is not one of the choices of the list")
                    written[i] = blank.colours.get((before[i]["tag"], before[i]["id"]))
                    sock.send_uno(".uno:Color", {"Color.Color": _l(-1)})      # the mark's colour is not the value's
                    if not listed:
                        sock.send_uno(".uno:InsertText", {"Text": _s(blank.value)})
                if listed:
                    self._set_by_tag(sock, blank.tag, blank.value)
                after = self._fields(sock)
                want = [blank.value if i in mine else c["content"] for i, c in enumerate(before)]
                if [c["content"] for c in after] != want:
                    other = any(i not in mine and c["content"] != want[i] for i, c in enumerate(after[:len(want)]))
                    raise StepNotApplied(("another field changed while it was written" if other else
                                          "the editor did not write the value as asked") + ", so it was taken back")
            except (StepNotApplied, Stopped) as exc:
                if written and not self._blank_again(sock, blank, before, written) and isinstance(exc, StepNotApplied):
                    raise Stopped("lost", "the field could not be put back as it was, so nothing is saved") from exc
                raise

    @staticmethod
    def _set_by_tag(sock, tag: str, value: str) -> None:
        """The content of the drop-down lists tagged ``tag``. For a drop-down only: the command deletes a comment anchored
        inside a block control."""
        sock.send_uno(".uno:TransformDocumentStructure",
                      {"DataJson": _s(json.dumps({"Transforms": {f"ContentControls.ByTag.{tag}": {"content": value}}}))})

    def _blank_again(self, sock, blank: Blank, before: list[dict], written: dict) -> bool:
        """Put the fields ``written`` (``{index: the colour it had}``) back to the mark: whether they are. The commands are
        undone. Where a person has typed since, the editor undoes none or only some of them, so the mark is written over
        what is left of the agent's words (a drop-down's by tag, which loses the mark's colour). A field whose words are a
        person's own by then is left as it is."""
        sock.deadline = max(sock.deadline, time.monotonic() + UNDO_SECONDS)
        now = self._fields(sock)
        # the fields that hold what the seat left: those it meant to write, and one it wrote by mistake
        left = {i: c["content"] for i, c in enumerate(now) if i < len(before) and before[i]["content"] == blank.mark
                and c["content"] != blank.mark and (i in written or c["content"] == blank.value)}

        def unlike() -> dict:
            read = self._fields(sock)
            return {i: read[i]["content"] for i in left if i >= len(read) or read[i]["content"] != blank.mark}
        # the editor keeps a step for about every word typed. The seat has made no other change and the editor does not
        # undo another view's, so more than enough are sent at once, until the fields stop changing
        was = None
        for _ in range(len(blank.value) // UNDOS_AT_ONCE + len(written) + 2):
            now = unlike()
            if not now or now == was:
                break
            was = now
            for _ in range(UNDOS_AT_ONCE):
                sock.send_uno(".uno:Undo")
        # a field partly undone holds the first words of what the seat left, or of the value it wrote before that
        stuck = {i: words for i, words in unlike().items() if left[i].startswith(words) or blank.value.startswith(words)}
        listed = before[next(iter(written))]["type"] == "drop-down-list"
        try:
            if stuck and listed:
                self._set_by_tag(sock, blank.tag, blank.mark)
            else:
                for i, words in stuck.items():
                    self._select_blank(sock, blank, i, words)
                    sock.send_uno(".uno:InsertText", {"Text": _s(blank.mark)})
            for i, colour in written.items():
                if colour is None or listed:      # the editor colours no words of a list: its mark's colour returns by undo only
                    continue
                self._select_blank(sock, blank, i, blank.mark)
                sock.send_uno(".uno:Color", {"Color.Color": _l(colour)})
        except StepNotApplied:
            pass        # the field is a person's by now, or was not reached: what it holds is read below
        read = self._fields(sock)
        return all(i < len(read) and read[i]["content"] == blank.mark for i in {*left, *written})

    def _take_blank_back(self, sock, blank: Blank, written: dict) -> bool:
        """A stop after the field was filled and before it was saved: put the mark back, best effort (the socket may be what
        failed). Whether it is back."""
        try:
            sock.deadline = time.monotonic() + UNDO_SECONDS
            with self._untracked(sock):
                before = self._fields(sock)
                ours = {i: c for i, c in written.items() if i < len(before) and before[i]["content"] == blank.value}
                if len(ours) != len(written):
                    return False      # already put back, or a person's words by now
                for i in ours:
                    before[i] = {**before[i], "content": blank.mark}
                return self._blank_again(sock, blank, before, ours)
        except (Stopped, OSError, lib.coolws.Closed):
            return False

    # -------------------------------------------------------------------------------------------- a reply in a comment thread
    def allow_reply(self, reply: dict) -> Edit:
        """Whether the agent may answer now in the session, and what that is: the agent's answer ``reply`` (a row of
        ``office_replies``) to the comment that mentioned it. :class:`EditRefused` in words when not: the mention is not open,
        the agent is not an active agent that does not read the web, the comment's writer is not an active person who may
        comment in this file (``Wopi.may_reply``), the revision in force is not replied in, or the agent may not read the
        record or change what its grant says."""
        hub, w = self.hub, self.wopi
        row = hub.db.mentions.get(reply.get("mention") or "")
        if not row:
            raise EditRefused("the comment that this answers is not there")
        try:
            agent = hub.member(row["member"])
        except HubError:
            agent = None
        if not agent or agent.get("kind") != "agent" or agent.get("status") != "active" or agent["id"] != reply.get("author"):
            raise EditRefused("the agent this comment mentions is not active")
        if row.get("declined") or row.get("deleted"):
            raise EditRefused("this mention is closed, so it asks nothing more of the agent")
        if hub.is_web_agent(agent):
            raise EditRefused(f"{agent['name']} reads outside words: its reply is written into the file, not into the session")
        try:
            writer = hub.member(row.get("writer") or row["by"])
        except HubError:
            writer = None
        if not writer or writer.get("kind") != "person" or writer.get("status") != "active":
            raise EditRefused("only a person's comment is answered in the session, and the person who wrote this one is not here")
        ref = row["ref"]
        rtype = ref.split("/", 1)[0]
        try:
            rec = hub.read_record(writer, ref)
            fld, att = self._file_of(row, rec, rtype)
            ext = lib.collabora.extension(att.get("name") or "", att.get("contentType") or "")
            if ext not in TEXT_KINDS:
                raise EditRefused(f"{att.get('name') or 'this file'} is not a text document: a reply is sent live in Word and text documents")
            if w.only_in_force(writer, ref):
                raise EditRefused("the revision in force takes no reply")
            if not w.may_reply(writer, rec, fld, name=att.get("name") or "", ctype=att.get("contentType") or ""):
                raise EditRefused(f"{writer['name']} may not comment in this document now, so it takes no reply")
            hub.require_listed(agent, "view", ref, "read this record")
            hub.read_record(agent, ref)
            hub.require_listed(agent, "edit", ref, f"reply in a comment of {hub.records_words(rtype)}")
            from nova.mentions import mentions_of
            mentions_of(hub)._reach_checks(agent, ref)
        except EditRefused:
            raise
        except HubError as exc:
            raise EditRefused(str(exc)) from exc
        sess = w.open(writer, ref, fld, att["blob"])
        if sess.get("in_force") or sess.get("past") is not None:
            raise EditRefused("the revision in force takes no reply")
        return Edit(id=newid.new("ce-"), mention=row, agent=agent, writer=writer, ref=ref, field=fld, sess=sess,
                    deadline=time.monotonic() + self.edit_seconds)

    def reply(self, reply: dict) -> dict:
        """Send the agent's answer ``reply`` (``{mention, author, ref, field, name, parent, text}``, as ``office_replies`` holds
        it) into the open session as a reply under its parent comment, save, and leave. Returns ``{live, saved, why}``:
        ``live``: the reply was added in the session and read back (people in the session have it); ``saved``: it is also
        a version of the record (the agent's comments-only one, or, when it carries words people typed and the comment's
        writer may edit, one that names the people who have it open to edit as authors beside the agent: :meth:`_reading`);
        ``why``: in words, when either did not happen. Nothing is joined when the agent may not answer: ``why`` says so."""
        out = {"live": False, "saved": False, "why": "", "edit": ""}
        try:
            ed = self.allow_reply(reply)
        except HubError as exc:
            out["why"] = str(exc) or "the agent may not reply here"
            return out
        hub, w = self.hub, self.wopi
        out["edit"] = ed.id
        who, run = ed.agent, ed.mention.get("run")
        base = {"mention": ed.mention["id"], "edit": ed.id}
        sock, docurl = self._seat(ed, reply=True)
        try:
            sock.join(docurl)
            state = self._read_state(sock)
            if not state["text"]:
                raise Stopped("kind", "Collabora did not open this as a text document")
            parent = self._parent_in(sock, ed, reply["parent"])
            self._reading(ed, sock)
            at = sock.send_uno(".uno:ReplyComment", {"Id": _s(str(parent)), "Text": _s(reply["text"])})
            try:
                sock.wait(lambda m: _added_reply(m, reply["text"], parent), STEP_SECONDS, "the reply to be added", since=at)
            except Stopped as exc:
                # no Add was read back, but the command was sent: the reply may be in the session already, and a held copy
                # written later would be a second one. Asked once more, with a little time past the limit.
                if exc.kind not in ("time", "lost") or not self._is_there(sock, ed, parent, reply):
                    raise
            out["live"] = True
            hub.track.append(who, "coedit.replied", ed.ref, run_id=run, data={**base, "parent": reply["parent"]})
            try:
                self._alive(ed, sock)
                sock.settle(SETTLE_SECONDS)
                self._save(ed, sock, {"applied": 1})
                out["saved"] = True
                self._noted(ed, reply)
            except Stopped as exc:   # it is in the session, and a person's next save carries it: said, not repeated
                out["why"] = exc.why
                hub.db.surviving(lambda: hub.track.append(who, "coedit.stopped", ed.ref, run_id=run, data={
                    **base, "kind": exc.kind, "why": exc.why[:300], "applied": 1}))
        except Stopped as exc:
            out["why"] = exc.why
            hub.db.surviving(lambda: hub.track.append(who, "coedit.stopped", ed.ref, run_id=run, data={
                **base, "kind": exc.kind, "why": exc.why[:300], "applied": 0}))
        finally:
            self._leave(ed, sock)
        return out

    @staticmethod
    def _editing_views(sock, *, ever: bool = False) -> list[str]:
        """The members who have the document open to edit, as the editor last told (``viewinfo:``); ``ever``: who have had it
        so at any time since the seat joined."""
        found: set[str] = set()
        for m in reversed(sock.log):
            if m.startswith("viewinfo:"):
                try:
                    found |= {str(v["userid"]) for v in json.loads(m[len("viewinfo:"):]) if str(v.get("readonly")) != "1"}
                except (ValueError, KeyError, TypeError, AttributeError):
                    pass
                if not ever:
                    break
        return sorted(found)

    def _is_there(self, sock, ed: Edit, parent: str, reply: dict) -> bool:
        """Whether the session lists the reply (the agent's, under ``parent``, with its words) now: asked once, past the limit."""
        grace = time.monotonic() + LIST_SECONDS + STEP_SECONDS
        sock.deadline = ed.deadline = max(sock.deadline, grace)
        try:
            at = sock.send("commandvalues command=.uno:ViewAnnotations")
            seen = sock.wait(lambda m: m.startswith("commandvalues:") and '"comments"' in m, LIST_SECONDS,
                             "the list of the comments", since=at, required=False)
            listed = json.loads(seen[len("commandvalues:"):]).get("comments") or [] if seen else []
        except (Stopped, ValueError):
            return False
        return any(str(c.get("parentId")) == str(parent) and c.get("author") == ed.agent["name"]
                   and _plain(c.get("html")) == _plain(reply["text"]) for c in listed)

    def _parent_in(self, sock, ed: Edit, key: str) -> str:
        """The session's id of the comment ``key`` names (as ``filecomments`` keys it): the comment of that key in the file as
        the session holds it now, found in the list the editor gives by its author, date and words. :class:`Stopped` when
        it is not in the file, or the editor's list does not tell it apart."""
        w = self.wopi
        got = self.hub.db.get_file(w.current_blob(w.db.get(ed.sess["_id"])))
        ext = lib.collabora.extension(ed.sess["name"], ed.sess.get("contentType") or "")
        mine = next((c for c in filecomments.comments_in(got[0], ext) if c["key"] == key), None) if got else None
        if not mine:
            raise Stopped("gone", "the comment this answers is not in the document now")
        listed: list[dict] = []
        for _ in range(3):   # the editor lists them once it has the document: asked again if it answered before that
            at = sock.send("commandvalues command=.uno:ViewAnnotations")
            seen = sock.wait(lambda m: m.startswith("commandvalues:") and '"comments"' in m, LIST_SECONDS,
                             "the list of the comments", since=at, required=False)
            try:
                listed = json.loads(seen[len("commandvalues:"):]).get("comments") or [] if seen else []
            except ValueError:
                listed = []
            if listed:
                break
            sock.settle(SETTLE_SECONDS)
        words, when = _plain(mine["text"]), str(mine["date"])[:19]
        found = [c for c in listed if c.get("author") == mine["author"] and _plain(c.get("html")) == words
                 and str(c.get("dateTime") or "")[:19] == when]
        if len(found) != 1:
            raise Stopped("gone", "the comment this answers is not in the editor's list" if not found
                          else "the editor's list does not tell this comment from another")
        return str(found[0]["id"])

    def _noted(self, ed: Edit, reply: dict) -> None:
        """The reply, as the saved file holds it, is noted as sent (to its own author only), so no later save of the file
        sends its words on to anyone: as ``Wopi._write_reply`` does."""
        w, hub = self.wopi, self.hub
        sess = w.db.get(ed.sess["_id"])
        got = hub.db.get_file(w.current_blob(sess))
        ext = lib.collabora.extension(sess["name"], sess.get("contentType") or "")
        for c in filecomments.comments_in(got[0], ext) if got else []:
            if c["author"] == ed.agent["name"] and c["parent"] == reply["parent"] and _plain(c["text"]) == _plain(reply["text"]):
                hub.db.file_comments.insert({
                    "_id": f"{ed.ref}|{ed.field}|{c['sent_key']}", "ref": ed.ref, "field": ed.field, "key": c["key"],
                    "sent_key": c["sent_key"], "thread": "", "by": ed.agent["id"], "sent_to": [ed.agent["id"]],
                    "at": lib.wopi._iso(lib.wopi._now())})
                return

    def _alive(self, ed: Edit, sock) -> None:
        """Between steps: the time, and the token (a switched-off agent's fails here, as it would at Collabora's next call)."""
        if time.monotonic() >= ed.deadline:
            raise Stopped("time", "the time allowed for this edit ran out")
        if not self.wopi.verify(ed.token, ed.sess["_id"]):
            raise Stopped("switched off", f"{ed.agent['name']} was switched off, so the edit stopped")
        row = self.hub.db.mentions.get(ed.mention["id"])
        if not row or row.get("answered") or row.get("declined") or row.get("deleted"):
            raise Stopped("closed", "the comment that asked for this edit is closed, so the edit stopped")

    # -------------------------------------------------------------------------------------------- reading the session
    @staticmethod
    def _read_state(sock) -> dict:
        """What Collabora said as the agent joined: whether it is a text document, and whether track changes are on."""
        text, track, kind = False, None, ""
        for m in sock.log:
            if m.startswith("status:"):
                try:
                    kind = str(json.loads(m[len("status:"):]).get("type") or "")
                    text = kind == "text"
                except ValueError:
                    pass
            elif m.startswith("statechanged: .uno:TrackChanges="):
                track = m.rsplit("=", 1)[1].strip() == "true"
        return {"text": text, "track": track, "kind": kind}

    def _set_track(self, sock, on: bool) -> None:
        """Turn track changes on or off (the command toggles) and read the state back."""
        at = sock.send_uno(".uno:TrackChanges")
        want = f"statechanged: .uno:TrackChanges={'true' if on else 'false'}"
        got = sock.wait(lambda m: m.startswith(want), STEP_SECONDS, f"track changes are {'on' if on else 'off'}", since=at,
                        required=False)
        if got is None:
            raise Stopped("lost", f"track changes could not be turned {'on' if on else 'off'}: Collabora did not say they were")

    def _words(self, sock) -> str:
        """The words of the document as this view reads them (``gettextselection`` of a select all): what a quoted passage is
        looked for in, and what a step's effect is read back from. Tracked deletions are not in it."""
        sock.send_uno(".uno:GoToStartOfDoc")
        for _ in range(3):   # in a table the first select all takes the cell, the second the table, the third the document
            sock.send_uno(".uno:SelectAll")
        at = sock.send("gettextselection mimetype=text/plain;charset=utf-8")
        got = sock.wait(lambda m: m.startswith("textselectioncontent:"), STEP_SECONDS, "the words of the document", since=at)
        text = got[len("textselectioncontent: "):]
        if len(text) > MAX_TEXT_READ:
            raise Stopped("size", "the document is too long to be checked step by step")
        return text

    # -------------------------------------------------------------------------------------------- one step
    def _apply(self, sock, who: dict, st: dict) -> int:
        """Make one step in the session and read its effect back; the number of undo steps it added. :class:`StepNotApplied`
        (the document as it was) when the passage is not there exactly once, or the effect is not the one asked."""
        op = st["op"]
        if (op == "set") != (sock.kind == "spreadsheet"):
            raise StepNotApplied("a set step is for a workbook: this document takes replace, insert, comment and add_row steps"
                                 if op == "set" else "this is a workbook: it takes set steps (a cell and its value)")
        if op == "set":
            return self._set(sock, st)
        quote, words = OPS[op]
        passage, new = st[quote], st[words]
        before = self._words(sock)
        self._watch(sock, before)
        n = before.count(passage)
        if n != 1:
            raise StepNotApplied("the passage is not in the document" if n == 0
                                 else f"the passage is in the document {n} times: it must be quoted exactly once")
        if op == "add_row":
            return self._add_row(sock, before, passage, new)
        select = sock.send_uno(".uno:ExecuteSearch", {"SearchItem.SearchString": _s(passage), "SearchItem.Command": _l(FIND),
                                                        "SearchItem.Backward": {"type": "boolean", "value": False}})
        got = sock.wait(lambda m: m.startswith(("searchresultselection:", "searchnotfound:")), STEP_SECONDS,
                        "the passage to be found", since=select)
        if got.startswith("searchnotfound:"):
            raise StepNotApplied("the editor did not find the passage")
        if op == "replace":
            expect = before.replace(passage, new, 1)
            at = sock.send_uno(".uno:ExecuteSearch", {"SearchItem.SearchString": _s(passage), "SearchItem.ReplaceString": _s(new),
                                                       "SearchItem.Command": _l(REPLACE)})
        elif op == "insert":
            expect = before.replace(passage, passage + new, 1)
            sock.send("key type=input char=0 key=1027")   # right: the selection ends, the cursor is past it
            sock.send("key type=up char=0 key=1027")
            sock.send("key type=input char=0 key=1026")   # left: back to the end of the passage
            sock.send("key type=up char=0 key=1026")
            at = sock.send_uno(".uno:InsertText", {"Text": _s(new)})
        else:
            expect = before
            at = sock.send_uno(".uno:InsertAnnotation", {"Text": _s(new)})
        if op == "comment":   # wait for the editor's word that the comment was added: under load it comes after the words do
            ok = sock.wait(lambda m: _added_comment(m, new), STEP_SECONDS, "the comment was added", since=at, required=False)
        after = self._words(sock)
        if op == "comment":
            if not ok or after != before:
                self._undo(sock, 1)
                raise StepNotApplied("the editor did not take the comment")
        elif after != expect:
            self._undo(sock, 1)
            raise StepNotApplied("the editor did not make the change that was asked, so it was taken back")
        sock.left = expect.replace(ZWJ, "")
        return 1

    # -------------------------------------------------------------------------------------------- a cell of a workbook
    @staticmethod
    def _sheets(sock) -> tuple[list[str], int | None]:
        """The names of the sheets and the number of the one in view, as the last ``status`` says."""
        for m in reversed(sock.log):
            if m.startswith("status:"):
                try:
                    st = json.loads(m[len("status:"):])
                    return [str(p.get("name")) for p in st.get("parts") or []], int(st.get("selectedpart"))
                except (ValueError, TypeError):
                    return [], None
        return [], None

    @staticmethod
    def _formula(sock, upto: int | None = None) -> str:
        """The content the editor last told of the cell it is in (``cellformula:``; it says nothing again when the next cell holds
        the same)."""
        for m in reversed(sock.log[:upto]):
            if m.startswith("cellformula:"):
                return m[len("cellformula:"):].removeprefix(" ")
        return ""

    def _reach(self, sock, names: list[str], sheet: str, cell: str) -> str:
        """Go to the cell and read what it holds. The editor answers a move only when it changes the cell, so the cursor is
        first sent to another cell of the sheet and then to this one, which it must say it reached (``celladdress:``): else
        :class:`StepNotApplied`. The cell's content comes with it (``cellformula:``)."""
        idx = names.index(sheet)
        quoted = "$'" + sheet + "'."
        at = sock.send_uno(".uno:GoToCell", {"ToPoint": _s(quoted + ("B1" if cell == "A1" else "A1"))})
        if self._sheets(sock)[1] != idx:
            sock.wait(lambda m: m.startswith("status:") and self._part_of(m) == idx, CELL_REPLY, "the sheet to be in view",
                      since=at, required=False)
        sock.settle(SETTLE_SECONDS)
        at = sock.send_uno(".uno:GoToCell", {"ToPoint": _s(quoted + cell)})
        got = sock.wait(lambda m: m == f"celladdress: {cell}", CELL_REPLY, "the cell to be reached", since=at, required=False)
        if got is None:
            raise self._missing(sock, "the editor did not go to the cell (is it on the sheet?)")
        if self._sheets(sock)[1] != idx:
            sock.wait(lambda m: m.startswith("status:") and self._part_of(m) == idx, CELL_REPLY, "the sheet to be in view",
                      since=at, required=False)
        if self._sheets(sock)[1] != idx:
            raise self._missing(sock, "the editor did not open the sheet")
        end = next(i for i in range(len(sock.log) - 1, at - 1, -1) if sock.log[i] == f"celladdress: {cell}")
        return self._formula(sock, end)

    @staticmethod
    def _missing(sock, why: str) -> Exception:
        """What a reply that did not come is: the end of the edit when its time has run out (a step is not guessed at, and the
        edit is not saved), else the step that was not applied."""
        if time.monotonic() >= sock.deadline:
            return Stopped("time", "the time allowed for this edit ran out")
        return StepNotApplied(why)

    @staticmethod
    def _part_of(message: str) -> int | None:
        try:
            return int(json.loads(message[len("status:"):]).get("selectedpart"))
        except (ValueError, TypeError):
            return None

    @staticmethod
    def _same_value(got: str, asked: str) -> bool:
        """Whether the cell holds what was asked: the same words, or the same number written another way (12.50 is 12.5; 007 is
        not 7, which is a number the model did not ask for)."""
        if got == asked:
            return True
        plain = re.fullmatch(r"[+-]?(0|[1-9]\d*)?(\.\d+)?([eE][+-]?\d+)?", asked) and NUMBER.fullmatch(asked)
        try:
            return bool(plain) and bool(NUMBER.fullmatch(got)) and float(got) == float(asked)
        except ValueError:
            return False

    def _set(self, sock, st: dict) -> int:
        """Put a plain value in a cell of the workbook and a comment on it that says what it held and why; both read back.
        The number of undo steps it added (2). :class:`StepNotApplied`, the document as it was, when the sheet or the cell is
        not there, the cell holds a formula or already has a comment, or the editor did not keep the value asked."""
        names, _ = self._sheets(sock)
        sheet, cell, new = st.get("sheet"), st["cell"], st["value"]
        if sheet is None:
            if len(names) != 1:
                raise StepNotApplied("the workbook has several sheets: name the sheet (" + ", ".join(names) + ")")
            sheet = names[0]
        if sheet not in names or "'" in sheet:
            raise StepNotApplied(f"there is no sheet {sheet!r} that can be reached in this workbook (it has: {', '.join(names)})")
        old = self._reach(sock, names, sheet, cell)
        if old.startswith("="):
            raise StepNotApplied(f"{cell} holds a formula ({old[:80]}), which the agent does not overwrite")
        if self._same_value(old, new):
            raise StepNotApplied(f"{cell} already holds {old!r}")
        note = (f"Was \u201c{old[:200]}\u201d" if old else "Was empty") + f", now \u201c{new[:200]}\u201d." + (f" {st['why']}" if st.get("why") else "")
        tab = names.index(sheet)
        at = sock.send_uno(".uno:InsertAnnotation", {"Text": _s(note)})
        if sock.wait(lambda m: _added_cell_comment(m, note, tab, cell), STEP_SECONDS, "the comment was added", since=at,
                     required=False) is None:
            raise self._missing(sock, f"the editor did not take a comment on {cell} (it may have one already), so the cell was not changed")
        at = sock.send_uno(".uno:EnterString", {"StringName": _s(new)})
        got = sock.wait(lambda m: m.startswith("cellformula:"), STEP_SECONDS, "the cell to hold the value", since=at, required=False)
        said = got[len("cellformula:"):].removeprefix(" ") if got else None
        if said is not None and self._same_value(said, new):
            return 2
        if got is None and time.monotonic() >= sock.deadline:
            raise Stopped("time", "the time allowed for this edit ran out")
        # not the value asked for (or none told): the entry, when it was made, and the comment are taken back
        made = said is not None
        undone = sock.mark()
        self._undo(sock, 2 if made else 1)
        removed = sock.wait(lambda m: m.startswith("comment:") and '"Remove"' in m, STEP_SECONDS, "the comment was taken back",
                            since=undone, required=False)
        back = sock.wait(lambda m: m.startswith("cellformula:"), STEP_SECONDS if made else 0.5, "the cell to hold what it held",
                         since=undone, required=False)
        if removed is None or (made and (back is None or back[len("cellformula:"):].removeprefix(" ") != old)):
            raise Stopped("lost", f"{cell} could not be put back as it was, so the edit stopped")
        raise StepNotApplied((f"the editor took {new!r} as {said!r}, so it was taken back" + (
            ": start it with an apostrophe to enter it as words" if new.lstrip("+-").isdigit() or "/" in new else ""))
                             if made else "the editor did not say the cell held the value, so it was taken back")

    @staticmethod
    def _find(sock, passage: str, *, settle: bool = False) -> None:
        """Select the passage (it is in the document once). With ``settle``, wait until the editor has taken the selection in
        (a command for a table sent in the same breath is dropped): it says which cell it is in, then a moment more."""
        at = sock.send_uno(".uno:ExecuteSearch", {"SearchItem.SearchString": _s(passage), "SearchItem.Command": _l(FIND),
                                                    "SearchItem.Backward": {"type": "boolean", "value": False}})
        got = sock.wait(lambda m: m.startswith(("searchresultselection:", "searchnotfound:")), STEP_SECONDS,
                        "the passage to be found", since=at)
        if got.startswith("searchnotfound:"):
            raise StepNotApplied("the editor did not find the passage")
        if settle:
            sock.wait(lambda m: m.startswith("statechanged: .uno:StateTableCell="), CELL_SECONDS, "the cell to be selected",
                      since=at, required=False)
            sock.settle(SETTLE_SECONDS)

    def _add_row(self, sock, before: str, passage: str, cells: list[str]) -> int:
        """Add one row after the row whose first cell holds ``passage`` and write ``cells`` into it from the left, then read
        the table back (a row is a line of tab-separated cells in the document's words). The number of undo steps it added;
        :class:`StepNotApplied`, with the document as it was, when the passage is not in the first cell of a table row, the
        row has fewer cells than asked, or the words read back are not the row asked for."""
        lines = before.replace(ZWJ, "").split("\n")      # (a row added earlier in the edit shows it in its first cell)
        at = next(i for i, line in enumerate(lines) if passage in line)       # the passage is in the document once
        row = lines[at].split("\t")
        if passage not in row[0]:
            raise StepNotApplied("the passage is not in the first cell of a row")
        if len(cells) > len(row):
            raise StepNotApplied(f"the row has {len(row)} cell{'s' if len(row) != 1 else ''}, and {len(cells)} were given")
        expect = "\n".join([*lines[:at + 1], "\t".join(cells + [""] * (len(row) - len(cells))), *lines[at + 1:]])
        # a line with a tab is a row of a table (so a dropped command is retried, each time after a longer settle); a line
        # without one may be a paragraph, which the editor leaves as it is
        for settle in (ROW_SETTLES if len(row) > 1 else ROW_SETTLES[:1]):
            self._find(sock, passage, settle=True)
            sock.settle(settle)
            sock.send_uno(".uno:InsertRowsAfter")
            sock.settle(SETTLE_SECONDS)
            if self._words(sock).replace(ZWJ, "") != before.replace(ZWJ, ""):
                break
        else:
            raise StepNotApplied("the editor did not add the row (it dropped the command), so no row was added" if len(row) > 1
                                 else "the passage is not in a table row, so no row was added")
        self._find(sock, passage, settle=True)       # the selection is now the row's cells: select the passage again,
        sock.send("key type=input char=0 key=1024")  # and go down into the new row's first cell
        sock.send("key type=up char=0 key=1024")
        made = 1
        for i, text in enumerate(cells):
            if i:                                    # Tab goes to the next cell
                sock.send("key type=input char=0 key=1282")
                sock.send("key type=up char=0 key=1282")
            if text:
                sock.send_uno(".uno:InsertText", {"Text": _s(text)})
                made += 1
        if self._words(sock).replace(ZWJ, "") != expect:
            self._back_to(sock, before, made + 1)
            raise StepNotApplied("the editor did not make the row that was asked, so it was taken back")
        sock.left = expect
        return made

    def _back_to(self, sock, before: str, most: int) -> None:
        """Undo, one step at a time and at most ``most`` times, until the document reads as ``before``."""
        for _ in range(most):
            if self._words(sock) == before:
                return
            self._undo(sock, 1)
        if self._words(sock) != before:
            raise Stopped("lost", "a step could not be taken back, so the edit stopped")

    @staticmethod
    def _undo(sock, n: int) -> None:
        for _ in range(n):
            sock.send_uno(".uno:Undo")

    def _take_back(self, sock, done: list[int], track_was: bool | None) -> bool:
        """A stop: what the agent made in the session and did not save is undone, and track changes put back, best effort
        (the socket may be what failed, and what a person typed after a step keeps the editor from undoing it). Whether the
        words read again as they did before the first step; of a workbook, whose words are not read, that is not known."""
        try:
            end = time.monotonic() + UNDO_SECONDS
            sock.deadline = end
            self._undo(sock, sum(done))
            if track_was is False:
                self._set_track(sock, False)
            sock.wait(lambda m: False, 0.5, "", required=False)
            return hasattr(sock, "first") and self._words(sock).replace(ZWJ, "") == sock.first
        except (Stopped, OSError, lib.coolws.Closed):
            return False

    # -------------------------------------------------------------------------------------------- saving
    def _save(self, ed: Edit, sock, result: dict) -> None:
        """Save explicitly and wait for it to be a version of the record: Collabora's own answer, then Nova's (the count of
        saves it has answered, ``Wopi.saves``, and how the last went)."""
        w, hub = self.wopi, self.hub
        if time.monotonic() >= sock.deadline:
            raise Stopped("time", "the time allowed for this edit ran out")
        self._note(ed, later=self._editing_views(sock), changed=bool(getattr(sock, "person", False)))
        sess = w.db.get(ed.sess["_id"])
        counted = int(sess.get("saves") or 0)
        was = self._version(ed)
        at = sock.save()
        got = sock.wait(lambda m: m.startswith("unocommandresult:") and '".uno:Save"' in m, SAVE_SECONDS, "the save to be done",
                        since=at)
        try:
            ok = json.loads(got[len("unocommandresult:"):]).get("success")
        except ValueError:
            ok = False
        if not ok:
            raise Stopped("save", "Collabora could not save the document")
        while True:  # Collabora answers before its PutFile reaches Nova: wait until Nova has answered it
            now = w.db.get(ed.sess["_id"]) or {}
            if int(now.get("saves") or 0) > counted:
                break
            if time.monotonic() >= ed.deadline:
                raise Stopped("time", "the time allowed for this edit ran out before Nova had the save")
            sock.pump(0.05)
        saved = now.get("save_result") or {}
        if not saved.get("ok", True):
            raise Stopped("save", f"Nova did not keep the save: {saved.get('why') or 'refused'}")
        version = self._version(ed)
        if version is None or version == was:
            raise Stopped("save", "the save made no new version of the document")
        result.update(saved=True, version=version)
        hub.track.append(ed.agent, "coedit.saved", ed.ref, run_id=ed.mention.get("run"),
                         data={"mention": ed.mention["id"], "edit": ed.id, "version": version, "applied": result["applied"]})

    def _version(self, ed: Edit) -> int | None:
        rtype, rid = ed.ref.split("/", 1)
        last = self.hub.db.record_versions.find_one({"type": rtype, "id": rid}, sort=[("version", -1)])
        return last["version"] if last else None


class StepNotApplied(Exception):
    """A step that did not match, or whose effect was not the one asked: said in words, the document as it was."""
