"""A definition's text: JSON, with remarks and no comments, parsed in one place and written by one writer.

A definition is data. Its text is JSON, in one fixed layout (:func:`dumps`, the only writer): two-space indent, keys in the
order they were authored, a list of plain values on one line when it fits, one trailing newline. The text carries no
comment that anything could act on; an explanation is ``"remark": "..."`` on any table (a type, a field, a workflow, a
state, an edge, a view, a skill, a block, a pack's or module's manifest...), read and dropped here, at the one place the
text of a definition is parsed (:func:`loads`): the checks, the compiled definitions, the pages and the agents never see
it. So a remark changes nothing that runs, and a change to remarks or layout alone is no change of meaning
(:func:`same_meaning`): it needs no approval.

Text that is long prose may be written as a list of its lines (:data:`PROSE`: ``remark``, ``instructions``, ``prompt``,
``code``, ``summary``, ``changes``, ``body``, ``help``, ``notes``, ``description``), which is read joined with ``"\n"``;
the writer does that for any of them that has more than one line, so a diff of a skill's instructions is a diff of lines.
No other key is read that way, so a real list of text is never taken for prose.

Two more keys are dropped where a text is read, and mean nothing: ``added_by`` (the hub's mark, on what a module added to
a definition another part of the organization owns: ``nova/definitions.py``) and, at the top, ``$schema`` (an editor's
pointer to the JSON Schema in ``docs/schema/``).

A skill or a ready-made prompt may be written as Markdown with a few settings on top (``nova/text_files.py``). That text is read
here as the data it stands for, so it is stored, compared and hashed as the JSON it says.

The keys ``note``, ``comment`` and ``description`` mean something to the definitions that use them; ``remark`` never
does.

Text written before JSON (and texts already stored, which are never rewritten) is TOML: read as it was, here, by looking at
its first character. A TOML text with a ``#`` comment is refused where it comes in; reading what is already stored is never
refused. TOML is read for one more release (:func:`read` says so).

Three things are kept apart on purpose:

* :func:`loads` reads a definition's text as data, without its remarks (and does not mind a comment in an older text
  already stored: reading is never refused). :func:`raw` is the same with the remarks, for what edits a definition
  as data and writes it back with :func:`dumps` (``nova/config_ops.py``, the editors).
* :func:`comment_problems` and :func:`refuse_comments` say where a TOML text carries a comment, for the places a
  definition comes in (a file of a module or overlay, a proposal, the editor, a draft of the configuration assistant).
* :func:`without_remarks` is the text without its remarks: what an agent is shown.
"""
from __future__ import annotations

import hashlib
import json
import re
import tomllib
import warnings
from functools import lru_cache
from pathlib import Path

from . import text_files

REMARK = "remark"
ADDED_BY = "added_by"
SCHEMA = "$schema"
# the keys whose long text is written as a list of its lines (and read joined with a newline): the one documented set
PROSE = ("remark", "instructions", "prompt", "code", "summary", "changes", "body", "help", "notes", "description")
WIDTH = 100   # a list of plain values is written on one line when it fits in this many columns


TextError = text_files.TextError   # a text that does not read as a definition (not JSON, not TOML, or not an object): what to say, in words


class RemarkError(TextError):
    """A remark that is not text, said by where it is."""


# ------------------------------------------------------------------------------------------------------ comments
@lru_cache(maxsize=256)
def _walk(text: str) -> tuple[tuple[tuple[int, int, str], ...], frozenset[int], tuple[int, ...]]:
    """Read a TOML text for its comments, its multi-line strings and its brackets: ``(comments, inside, depths)``.
    ``comments``: ``(line, column, the comment)``, lines and columns from 1, for every ``#`` outside a string (a ``#`` in
    a basic, literal, multi-line basic or multi-line literal string is not one). ``inside``: the lines that start inside
    a multi-line string. ``depths``: for each line (from the first), how many ``[`` and ``{`` are open where it starts."""
    found, inside, depths = [], set(), [0]
    i, n, line, line_start, depth = 0, len(text), 1, 0, 0

    def newline(at: int, in_string: bool) -> None:
        nonlocal line, line_start
        line, line_start = line + 1, at + 1
        depths.append(depth)
        if in_string:
            inside.add(line)

    while i < n:
        c = text[i]
        if c == "\n":
            newline(i, False)
            i += 1
        elif c == "#":
            j = text.find("\n", i)
            j = n if j < 0 else j
            found.append((line, i - line_start + 1, text[i:j].rstrip("\r")))
            i = j
        elif c in "\"'":
            q = c * 3
            if text.startswith(q, i):
                i += 3
                while i < n:
                    if c == '"' and text[i] == "\\":  # an escape; at the end of a line it joins the next
                        if text.startswith("\n", i + 1):
                            newline(i + 1, True)
                        i += 2
                        continue
                    if text.startswith(q, i):  # up to two more quotes of the text itself may close it
                        k = i + 3
                        while k < n and text[k] == c and k - i < 5:
                            k += 1
                        i = k
                        break
                    if text[i] == "\n":
                        newline(i, True)
                    i += 1
            else:
                i += 1
                while i < n and text[i] != c and text[i] != "\n":
                    i += 2 if c == '"' and text[i] == "\\" else 1
                i += 1 if i < n and text[i] == c else 0
        else:
            if c in "[{":
                depth += 1
            elif c in "]}":
                depth = max(0, depth - 1)
            i += 1
    return tuple(found), frozenset(inside), tuple(depths)


def comments(text: str) -> list[tuple[int, int, str]]:
    """``[(line, column, comment)]`` of every ``#`` comment in a TOML text, outside every kind of string. JSON has none,
    and a ``#`` in Markdown is a heading."""
    if "#" not in text or not is_toml(text):
        return []
    return list(_walk(text)[0])


def comment_problems(text: str, where: str = "", limit: int = 3) -> list[str]:
    """What to say of each comment in a TOML text (at most ``limit``, then how many more), in words that tell the author
    to write a ``remark`` instead. ``where``: the file or definition, put before each ("types/Note.toml")."""
    found = comments(text)
    out = []
    for ln, _col, c in found[:limit]:
        shown = c if len(c) <= 50 else c[:47] + "..."
        out.append(f"{where + ': ' if where else ''}line {ln}: a # comment is not allowed in a definition ({shown!r}); "
                   f'say it in the table it explains, as "remark": "..."')
    if len(found) > limit:
        out.append(f"{where + ': ' if where else ''}{len(found) - limit} more # comments: write each as a "
                   f'"remark": "..."')
    return out


def refuse_comments(text: str, where: str = "") -> None:
    """Raise ``ValueError`` (its message the problems, one to a line) when the text carries a comment."""
    problems = comment_problems(text, where)
    if problems:
        raise ValueError("\n".join(problems))


_told: set[str] = set()


def read(path: Path) -> str:
    """The text of a definition file of a module, an overlay or the base organization, as JSON: a ``.json`` file as it
    is; a ``.md`` one written out as the JSON it stands for (``nova/text_files.py``); a ``.toml`` one (still read, for one more
    release) written out as JSON with the same data, after a notice (``nova overlay convert`` makes the change for good). A file with a comment is refused (``ValueError`` naming the file
    and the line)."""
    text = path.read_text()
    where = f"{path.parent.name}/{path.name}" if path.parent.name else path.name
    if path.suffix == ".md" or path.suffix != ".toml" and not is_toml(text):
        try:
            return dumps(text_files.read(text, text_files.FOLDERS.get(path.parent.name, "instructions")) if path.suffix == ".md" else raw(text))
        except TextError as exc:
            raise TextError(f"{where}: {exc}") from None
    problems = comment_problems(text, where)
    if problems:
        raise ValueError("\n".join(problems))
    if str(path) not in _told:
        _told.add(str(path))
        warnings.warn(f"{path} is TOML: definitions are JSON now, and TOML is read for one more release; convert the "
                      f"directory with 'nova overlay convert'", FutureWarning, stacklevel=2)
    try:
        return dumps(raw(text))
    except TextError as exc:
        raise TextError(f"{where}: {exc}") from None


# -------------------------------------------------------------------------------------------------------- the format
def is_json(text: str) -> bool:
    """A text that is JSON (its first character is ``{``); a TOML text never starts so."""
    return text.lstrip()[:1] == "{"


def is_toml(text: str) -> bool:
    return not is_json(text) and not text_files.is_markdown(text)


def _no_duplicates(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise TextError(f"the key {k!r} is written twice in one table")
        out[k] = v
    return out


def _join_prose(node):
    """Every list of lines under a prose key joined into the text it stands for, in place."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k in PROSE and isinstance(v, list) and all(isinstance(x, str) for x in v):
                node[k] = "\n".join(v)
            elif isinstance(v, (dict, list)):
                _join_prose(v)
    elif isinstance(node, list):
        for v in node:
            if isinstance(v, (dict, list)):
                _join_prose(v)
    return node


def raw(text: str) -> dict:
    """A definition's text as data, remarks and all (JSON, a skill as Markdown, or TOML as it was): what an editor changes and writes
    back with :func:`dumps`. A text that does not read is a :class:`TextError`."""
    if is_json(text):
        try:
            doc = json.loads(text, object_pairs_hook=_no_duplicates)
        except json.JSONDecodeError as exc:
            raise TextError(f"not valid JSON: {exc.msg} (line {exc.lineno}, column {exc.colno})") from None
        except RecursionError:
            raise TextError("not valid JSON: nested too deeply") from None
        return _join_prose(doc)
    if text_files.is_markdown(text):
        return text_files.read(text)
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise TextError(f"not valid TOML: {exc}") from None


def strip(node, path: str = "", top: bool = True):
    """The data with every ``remark`` and ``added_by`` key taken out of every table (and the top's ``$schema``), in place.
    A remark that is not text is a ``RemarkError`` naming where it is."""
    if isinstance(node, dict):
        if top:
            node.pop(SCHEMA, None)
        if REMARK in node:
            if not isinstance(node[REMARK], str):
                raise RemarkError(f"{path or 'the top'}: remark is text (\"remark\": \"...\"), not "
                                  f"{type(node[REMARK]).__name__}")
            del node[REMARK]
        if isinstance(node.get(ADDED_BY), str):
            del node[ADDED_BY]
        for k, v in node.items():
            if isinstance(v, (dict, list)):
                strip(v, f"{path}.{k}" if path else str(k), False)
    elif isinstance(node, list):
        for i, v in enumerate(node):
            if isinstance(v, (dict, list)):
                strip(v, f"{path}[{i}]", False)
    return node


def loads(text: str) -> dict:
    """A definition's text as data, with its remarks left out. The one place a definition is parsed."""
    doc = raw(text)
    if REMARK in text or ADDED_BY in text or SCHEMA in text:
        strip(doc)
    return doc


def shown(text: str) -> str:
    """A stored text as it is shown to be edited: in the writer's layout (a text stored as TOML is shown as JSON). A text
    that does not read is shown as it is."""
    try:
        return dumps(raw(text))
    except TextError:
        return text


def meaning(text: str):
    """What a text says, apart from how: its data without remarks (``None`` for a text that does not read)."""
    try:
        return loads(text)
    except TextError:
        return None


def same_meaning(a: str, b: str) -> bool:
    """The two texts say the same: equal data once remarks, comments, spacing, format (TOML or JSON) and the order of
    keys are set aside, and the empty lines a skill's instructions end with (:func:`with_end`). Texts that do not read are the same
    only when they are the same text."""
    if a == b:
        return True
    ma, mb = _ended(meaning(a)), _ended(meaning(b))
    return ma is not None and ma == mb


def _ended(data, end: str = ""):
    text = data.get("instructions") if isinstance(data, dict) else None
    return {**data, "instructions": text.strip() + end} if isinstance(text, str) else data


def with_end(text: str) -> str:
    """A skill's text as JSON whose instructions end with an empty line, as many were written: no agent is told it, and Markdown does
    not say it, so a skill that was written so and is Markdown now is the one it was."""
    try:
        data = raw(text)
        return text if (ended := _ended(data, "\n")) is data else dumps(ended)
    except TextError:
        return text


def canonical(data) -> str:
    """Data as the one text its meaning has: sorted keys, no spacing. What a hash over meaning is taken of."""
    return json.dumps(data, sort_keys=True, default=str, ensure_ascii=False, separators=(",", ":"))


def meaning_sha256(text: str) -> str:
    """A hash of what a text says (not how), so the same meaning is the same hash."""
    m = meaning(text)
    body = canonical(m) if m is not None else (text or "").strip()
    return hashlib.sha256(body.encode()).hexdigest()


# ------------------------------------------------------------------------------------------------------ the writer
def _scalar(v) -> str:
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        raise TextError("a number that JSON cannot say (not a number, or infinite)")
    return json.dumps(v, ensure_ascii=False)


def _emit(v, key, col: int, pad: str) -> str:
    """The text of ``v`` (the value of ``key``) that goes at column ``col``, its nested lines indented from ``pad``."""
    if isinstance(v, dict):
        if not v:
            return "{}"
        inner = pad + "  "
        return "{\n" + ",\n".join(f"{inner}{json.dumps(str(k), ensure_ascii=False)}: "
                                   f"{_emit(x, k, len(inner) + len(json.dumps(str(k), ensure_ascii=False)) + 2, inner)}"
                                   for k, x in v.items()) + f"\n{pad}}}"
    if isinstance(v, (list, tuple)):
        if not v:
            return "[]"
        if all(not isinstance(x, (dict, list, tuple)) for x in v):
            line = "[" + ", ".join(_scalar(x) for x in v) + "]"
            if col + len(line) + 1 <= WIDTH:
                return line
        inner = pad + "  "
        return "[\n" + ",\n".join(inner + _emit(x, None, len(inner), inner) for x in v) + f"\n{pad}]"
    if key in PROSE and isinstance(v, str) and "\n" in v:
        inner = pad + "  "
        return "[\n" + ",\n".join(inner + _scalar(line) for line in v.split("\n")) + f"\n{pad}]"
    return _scalar(v)


def dumps(data: dict) -> str:
    """The one text a definition's data is written as: JSON, two spaces to a level, keys in their order, a list of plain
    values on one line when it fits, the lines of long prose (:data:`PROSE`) one to a line of a list, a newline at the end.
    Writing what :func:`raw` read gives the same text again."""
    if not isinstance(data, dict):
        raise TextError("a definition is a JSON object")
    return _emit(data, None, 0, "") + "\n"


def string_lines(text: str) -> set[int]:
    """The lines of a text (counted from 0) that start inside a multi-line string: what they say is text, never a key or a
    table header."""
    return set() if not is_toml(text) else {k - 1 for k in _walk(text)[1]}


# the line a remark starts on: ``remark = "..."`` at the left of a line, not inside a string
_REMARK_LINE = re.compile(r"[ \t]*remark[ \t]*=")


def remark_spans(text: str) -> list[tuple[int, int]]:
    """Where the remark keys of a text are, as ``(first line, last line)`` counted from 0: a ``remark = ...`` at the left of
    a line outside a string, with the lines its multi-line value runs over."""
    if REMARK not in text or not is_toml(text):
        return []
    inside = _walk(text)[1]
    lines = text.split("\n")
    out, i = [], 0
    while i < len(lines):
        if i + 1 not in inside and _REMARK_LINE.match(lines[i]):
            j = i
            while j + 2 in inside:  # the next line starts inside the value's string
                j += 1
            out.append((i, j))
            i = j + 1
        else:
            i += 1
    return out


def without_remarks(text: str) -> str:
    """The text without its remarks: what an agent is shown. A JSON text is written again without them (:func:`dumps`); a TOML
    one has its remark lines left out and every other line as it was."""
    if not is_toml(text):
        try:
            return dumps(strip(raw(text))) if REMARK in text else text
        except TextError:
            return text
    spans = remark_spans(text)
    if not spans:
        return text
    drop = {k for a, b in spans for k in range(a, b + 1)}
    return "\n".join(ln for k, ln in enumerate(text.split("\n")) if k not in drop)


def without_head_remark(text: str) -> str:
    """The text without a ``remark`` written before its first table. For a fragment that is put after other text (a
    module's additions to a definition), where such a key would fall into the table that comes before it. (A TOML text:
    what a module adds is data now, ``nova/definitions.py``.)"""
    spans = remark_spans(text)
    if not spans:
        return text
    inside = _walk(text)[1]
    lines = text.split("\n")
    first = next((k for k, ln in enumerate(lines) if k + 1 not in inside and ln.lstrip().startswith("[")), len(lines))
    drop = {k for a, b in spans if a < first for k in range(a, b + 1)}
    return "\n".join(ln for k, ln in enumerate(lines) if k not in drop) if drop else text
