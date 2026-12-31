"""The two files an action describes and Nova writes, outside the sandbox (#770): a Word document by its blocks and an Excel sheet by its rows.

    {"name": "x.docx", "document": {"title": "Invoices", "blocks": [["h1", "Invoices"], ["table", ["No", "Amount"], [["A-1", 40]]]]}}
    {"name": "x.xlsx", "sheet": {"name": "Invoices", "header": ["No", "Amount"], "rows": [["A-1", 40]]}}

The blocks are those of ``office_write.docx``: ``["h1" | "h2" | "p" | "note", words]``, ``["kv", [[label, words], ...]]`` and ``["table", header, rows]``.
A value is a text, a number, true or false (written Yes or No) or None (empty). Text stays text: ``office_write`` escapes it, and no cell is a formula.
One check, :func:`problem`, is asked of what a run gives and of what the code writes out (:func:`written`), where what the code works out is left alone.
"""

from __future__ import annotations

import ast
import math

from . import decimals, office_write

KINDS = {"document": "docx", "sheet": "xlsx"}   # the form's key, and the ending its name has
MAX_BLOCKS, MAX_COLUMNS, MAX_ROWS = 2000, 200, 20_000   # rows: of all the tables of one file together
MAX_CELLS, MAX_CHARS = 400_000, 5_000_000   # of one file: what Nova builds in its own memory
WORDS = ("h1", "h2", "p", "note")
ANY = object()   # what the code works out: nothing is said of it


class _Wrong(ValueError):
    pass


class _Seen:
    def __init__(self):
        self.rows = self.cells = self.chars = 0

    def value(self, v, where: str, longest: int = MAX_CHARS) -> None:
        if v is ANY or v is None or isinstance(v, bool):
            return
        if isinstance(v, str):
            if len(v) > longest:
                raise _Wrong(f"{where}: a text of {len(v)} characters, and at most {longest} fit")
            self.chars += len(v)
        elif isinstance(v, (int, float, decimals.Decimal)):
            if isinstance(v, (float, decimals.Decimal)) and not math.isfinite(v) or abs(v) >= 10**30:
                raise _Wrong(f"{where}: a number too large to write, or not a number")
        else:
            raise _Wrong(f"{where}: a text or a number, not {'a list' if isinstance(v, list) else 'a table' if isinstance(v, dict) else type(v).__name__}")
        if self.chars > MAX_CHARS:
            raise _Wrong(f"{where}: at most {MAX_CHARS} characters in one file")

    def row(self, row, where: str, most: int, longest: int = MAX_CHARS) -> None:
        self.rows += 1
        if self.rows > MAX_ROWS:
            raise _Wrong(f"{where}: at most {MAX_ROWS} rows in one file")
        if row is ANY:
            return
        if not isinstance(row, (list, tuple)):
            raise _Wrong(f"{where}: a row is a list of values")
        if len(row) > most:
            raise _Wrong(f"{where}: {len(row)} values, and there are {most} columns")
        self.cells += len(row)
        if self.cells > MAX_CELLS:
            raise _Wrong(f"{where}: at most {MAX_CELLS} cells in one file")
        for i, v in enumerate(row, 1):
            self.value(v, f"{where}, column {i}", longest)


def _list(v, where: str, what: str):
    if v is not ANY and not isinstance(v, (list, tuple)):
        raise _Wrong(f"{where}: {what}")
    return () if v is ANY else v


def _table_of(form, where: str, keys: tuple) -> None:
    if not isinstance(form, dict):
        raise _Wrong(f"{where}: a table of {', '.join(keys)}")
    if more := [k for k in form if k not in keys]:
        raise _Wrong(f"{where}: {more[0]!r} is not one of {', '.join(keys)}")


def _columns(header, where: str) -> int:
    if header is ANY:
        return MAX_COLUMNS
    n = len(_list(header, where, "the header is a list of words"))
    if n > MAX_COLUMNS:
        raise _Wrong(f"{where}: at most {MAX_COLUMNS} columns")
    return n


def _document(form, seen: _Seen) -> None:
    _table_of(form, "document", ("title", "blocks"))
    seen.value(form.get("title"), "document.title")
    if "blocks" not in form:
        raise _Wrong("document: it has no blocks")
    blocks = _list(form["blocks"], "document.blocks", "a list of blocks")
    if len(blocks) > MAX_BLOCKS:
        raise _Wrong(f"document.blocks: at most {MAX_BLOCKS} blocks")
    for i, b in enumerate(blocks, 1):
        where = f"block {i}"
        if b is ANY:
            continue
        if not isinstance(b, (list, tuple)) or not b:
            raise _Wrong(f'{where}: a list that begins with its kind, as in ["p", "Words"]')
        kind = b[0]
        if kind is ANY:
            continue
        if kind not in (*WORDS, "kv", "table"):
            raise _Wrong(f"{where}: there is no kind of block {str(kind)[:40]!r} (one of {', '.join((*WORDS, 'kv', 'table'))})")
        takes = 3 if kind == "table" else 2
        if len(b) != takes:
            raise _Wrong(f"{where} ({kind}): it is written [{kind!r}, " + ("header, rows]" if kind == "table" else "[[label, words], ...]]" if kind == "kv" else "words]"))
        if kind in WORDS:
            seen.value(b[1], f"{where} ({kind})")
        elif kind == "kv":
            for j, pair in enumerate(_list(b[1], f"{where} (kv)", "a list of [label, words]"), 1):
                if pair is not ANY and (not isinstance(pair, (list, tuple)) or len(pair) != 2):
                    raise _Wrong(f"{where} (kv), row {j}: [label, words]")
                seen.row(pair, f"{where} (kv), row {j}", 2)
        else:
            n = _columns(b[1], f"{where} (table)")
            if n == 0:
                raise _Wrong(f"{where} (table): its header names no column")
            if b[1] is not ANY:
                seen.row(b[1], f"{where} (table), header", n)
            for j, row in enumerate(_list(b[2], f"{where} (table)", "the rows are a list of rows"), 1):
                seen.row(row, f"{where} (table), row {j}", n)


def _sheet(form, seen: _Seen) -> None:
    _table_of(form, "sheet", ("name", "header", "rows"))
    if not isinstance(name := form.get("name", ""), str) and name is not ANY:
        raise _Wrong("sheet.name: a text")
    header = form.get("header", [])
    _columns(header, "sheet.header")
    if header is not ANY:
        seen.row(header, "sheet.header", MAX_COLUMNS, office_write.MAX_CELL)
    for j, row in enumerate(_list(form.get("rows", []), "sheet.rows", "a list of rows"), 1):
        seen.row(row, f"row {j}", MAX_COLUMNS, office_write.MAX_CELL)


def problem(name, kind: str, form) -> str | None:
    """What is wrong with the file ``name`` written as ``kind`` (``document`` or ``sheet``), in words that say where, or None."""
    try:
        if name is not ANY and not (isinstance(name, str) and name.strip().lower().endswith("." + KINDS[kind])):
            raise _Wrong(f"a {kind} is a .{KINDS[kind]} file, and its name is {str(name)[:60]!r}")
        if form is not ANY:
            (_document if kind == "document" else _sheet)(form, _Seen())
    except _Wrong as exc:
        return str(exc)
    return None


def build(kind: str, form: dict) -> bytes:
    """The bytes of a form :func:`problem` finds nothing wrong with."""
    def said(v):
        return ("Yes" if v else "No") if isinstance(v, bool) else "" if v is None else decimals.text(v) if isinstance(v, decimals.Decimal) else v
    if kind == "sheet":
        return office_write.xlsx(form.get("name") or "Sheet1", [said(v) for v in form.get("header", [])], [list(r) for r in form.get("rows", [])])
    blocks = []
    for b in form["blocks"]:
        if b[0] == "kv":
            blocks.append(("kv", [(said(k), said(v)) for k, v in b[1]]))
        elif b[0] == "table":
            head = [said(v) for v in b[1]]
            blocks.append(("table", head, [[*map(said, r), *[""] * (len(head) - len(r))] for r in b[2]]))
        else:
            blocks.append((b[0], said(b[1])))
    return office_write.docx(str(said(form.get("title"))), blocks)


# ------------------------------------------------------------------------------------------------ what the code writes out
def _literal(node):
    """What a piece of code says as written; :data:`ANY` for what it works out."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, (ast.List, ast.Tuple)):
        return ANY if any(isinstance(e, ast.Starred) for e in node.elts) else [_literal(e) for e in node.elts]
    if isinstance(node, ast.Dict):
        keys = [k.value if isinstance(k, ast.Constant) else ANY for k in node.keys]
        return ANY if ANY in keys or None in keys else {k: _literal(v) for k, v in zip(keys, node.values)}
    return ANY


def written(tree) -> list[tuple[int, str]]:
    """``(line, what is wrong)`` for each file the code writes out as one of the two forms: a table of ``name`` and ``document`` or ``sheet`` whose name
    ends as such a file's does, or whose form has its blocks, header or rows."""
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Dict):
            continue
        keys = {k.value: v for k, v in zip(n.keys, n.values) if isinstance(k, ast.Constant)}
        for kind, ending in KINDS.items():
            if set(keys) != {"name", kind} or len(n.keys) != 2:
                continue
            name, form = _literal(keys["name"]), _literal(keys[kind])
            ours = isinstance(name, str) and name.lower().endswith((".docx", ".xlsx")) or isinstance(form, dict) and bool({"blocks", "header", "rows"} & set(form))
            if ours and (why := problem(name, kind, form)):
                out.append((n.lineno, why))
    return out
