"""Rows added to a table of a Word document: one more row after a given one, in its look, its cells filled.

A template draws a table of items (tasks, risks, milestones) with a row or two of fill-in fields, and the items are often more.
:func:`lists` finds the tables that are such a list, by their shape and with nothing marked in the file: a row of column headings and,
under it, rows whose every cell is one fill-in field and nothing else (a cell that only counts the rows, ``1`` or ``Task 1``, or is
empty, may be among them). A row with words of its own (``Total``, ``Technical volume``) is no item: it ends the list, so a new row
goes above it, and a form of labels and answers is no list at all. :func:`add_row` puts one row in after a given one.

A new row is a copy of the row it follows, so it has its height, borders, alignment and type. Its fields are fields of their own:
each has a tag no other has (``<the tag above>.row3``, see :func:`added_to`), a title that says its row, and an id. A row that holds
merged cells, a repeated heading, a table, a picture or a change nobody has settled is refused, in words, with a :class:`RowError`.

The part is edited as text, as ``word_controls`` does it, and only tables of the document's body are looked at (not one in a text
box, nor one inside a table). Standard library only."""

import re
from xml.sax.saxutils import escape

TAG_CHARS = 64       # characters Word takes in a field's tag or title
_TOKEN = re.compile(r"<(/?)w:(tbl|tr|tc|sdt|txbxContent)(?=[\s/>])[^<>]*?(/?)>")
_ADDED = re.compile(r"^(.+)\.row(\d+)$")
_ADDED_TITLE = re.compile(r" \(row \d+\)$")
_HEADER = re.compile(r'<w:tblHeader(?![^<>]*w:val="(?:0|false|off)")[^<>]*>')
_MERGED = re.compile(r"<w:(?:vMerge|hMerge)(?=[\s/>])")
_SPAN = re.compile(r'<w:gridSpan\s+w:val="(\d+)"')
_CHANGES = re.compile(r"<w:(?:ins|del|moveFrom|moveTo|cellIns|cellDel|cellMerge|\w+PrChange)(?=[\s/>])")
_OTHER = re.compile(r"<w:(?:drawing|pict|object|fldChar|fldSimple|footnoteReference|endnoteReference|sectPr)(?=[\s/>])")
_COUNTER = re.compile(r"(?:[^\W\d_]+\.?\s*)?\(?(\d{1,3})[.):]?")   # "3", "3.", "(3)", "Task 3"
_WORDS = re.compile(r"(<w:t(?:\s[^>]*)?>)([^<]*)(</w:t>)")
_CONTROL_ID = re.compile(r'<w:id\s+w:val="(-?\d+)"\s*/>')
_TAG = re.compile(r'(<w:tag\s+w:val=")[^"]*(")')
_ALIAS = re.compile(r'(<w:alias\s+w:val=")[^"]*(")')
# what a copy of a row leaves behind: marks that are of one place alone, and what Word works out again by itself
_OF_ONE_PLACE = re.compile(r"<w:(?:bookmarkStart|bookmarkEnd|permStart|permEnd|proofErr|cnfStyle|lastRenderedPageBreak)(?=[\s/>])[^<>]*?"
                           r"(?:/>|>\s*</w:(?:bookmarkStart|bookmarkEnd|permStart|permEnd|proofErr|cnfStyle|lastRenderedPageBreak)>)"
                           r"|<w(?:15)?:dataBinding(?=[\s/>])[^<>]*?/>")
_PARAGRAPH_IDS = re.compile(r'\sw14:(?:paraId|textId)="[^"]*"')


class RowError(ValueError):
    """Why a row is not added, in words that follow "the row"."""


class _Row:
    def __init__(self, start: int, wrapped: bool):
        self.start, self.end, self.wrapped, self.nested = start, start, wrapped, False
        self.cells: list[tuple[int, int]] = []


def added_to(tag) -> str:
    """The tag a new row's field was made from (``task_2`` of ``task_2.row3``); empty for any other tag."""
    m = _ADDED.match(str(tag or ""))
    return m.group(1) if m else ""


def _tables(xml: str) -> list[list[_Row]]:
    """The rows of each table of the body, in order: not of a table inside another, nor of one in a text box."""
    out, open_, boxed = [], [], 0
    for m in _TOKEN.finditer(xml):
        closing, name, closed = m.groups()
        if closed:
            continue
        if name == "txbxContent":
            boxed += -1 if closing else 1
            continue
        if boxed:
            continue
        if closing:
            if open_:
                open_.pop()
            depth = open_.count("tbl")
            if depth == 1 and out and out[-1]:
                row = out[-1][-1]
                if name == "tr":
                    row.end = m.end()
                elif name == "tc" and row.cells:
                    row.cells[-1] = (row.cells[-1][0], m.end())
            continue
        depth = open_.count("tbl")
        if name == "tbl":
            if depth == 0:
                out.append([])
            elif out and out[-1]:
                out[-1][-1].nested = True
        elif depth == 1 and name == "tr":
            out[-1].append(_Row(m.start(), open_[-1] != "tbl"))
        elif depth == 1 and name == "tc" and out[-1]:
            out[-1][-1].cells.append((m.start(), m.end()))
            out[-1][-1].wrapped |= open_[-1] != "tr"
        open_.append(name)
    return out


def _plain(xml: str) -> str:
    return lib.word_controls._plain(xml)   # noqa: F821 - lib/word_controls.py


def _count_of(cell: str) -> re.Match | None:
    """The place of the number in a cell that only counts the rows (``Task 2``), when it is in one piece; None for any other."""
    if not (m := _COUNTER.fullmatch(_plain(cell))):
        return None
    held = [t for t in _WORDS.finditer(cell) if re.search(r"\d", t.group(2))]
    if len(held) != 1 or re.findall(r"\d+", held[0].group(2)) != [m.group(1)]:
        return None
    return held[0]


def _read(xml: str, row: _Row, controls: list) -> tuple[list, str]:
    """``(its cells, why no row can follow it)``: for each cell the fill-in field that is all it holds, else None (a cell that is empty
    or only counts the rows); the reason, in words, is empty when a row can."""
    wc = lib.word_controls   # noqa: F821 - lib/word_controls.py
    body = xml[row.start:row.end]
    if row.wrapped:
        return [], "is inside a field that holds whole rows or cells"
    if row.nested:
        return [], "holds another table"
    if _HEADER.search(body):
        return [], "is a heading, which is repeated on each page"
    if _MERGED.search(body):
        return [], "has cells merged with those of other rows"
    if _CHANGES.search(body):
        return [], "holds a tracked change that nobody has accepted or declined yet"
    cells = []
    for start, end in row.cells:
        cell = xml[start:end]
        mine = [c for c in controls if c.start >= start and c.end <= end]
        around = xml[start:mine[0].start] + xml[mine[0].end:end] if mine else cell
        if _OTHER.search(cell) or len(mine) > 1 or (mine and not wc.is_field(mine[0])):
            return [], "has a cell that holds something other than one fill-in field"
        if (words := _plain(around)) and (mine or not _count_of(cell)):
            return [], f"has words of its own (\u201c{words[:40]}\u201d), so it is not one of a list"
        cells.append(mine[0] if mine else None)
    held = [c.tag for c in cells if c]
    if not held:
        return [], "has no fill-in field"
    if any(sum(1 for c in controls if c.tag == tag) > 1 for tag in held):
        return [], "repeats a field that is in another place too"
    return cells, ""


def _layout(xml: str, row: _Row) -> list[int]:
    """How many columns of the table's grid each cell of a row spans."""
    return [int(m.group(1)) if (m := _SPAN.search(xml, start, end)) else 1 for start, end in row.cells]


def _heading(xml: str, rows: list[_Row], first: int, cells: list) -> list[str]:
    """The column headings of the list whose first row is ``rows[first]``: the words of the nearest row above it that has as many cells,
    no field and words in each cell (but over one that holds no field); ``[]`` when there is none."""
    for row in reversed(rows[:first]):
        body = xml[row.start:row.end]
        if row.wrapped or row.nested or "<w:sdt" in body or _layout(xml, row) != _layout(xml, rows[first]):
            continue
        words = [_plain(xml[start:end]) for start, end in row.cells]
        if all(w or c is None for w, c in zip(words, cells)):
            return words
    return []


def lists(xml: str) -> list[dict]:
    """The tables of a document's body (``word_write.main_xml``) that are a list and can take more rows, in order: ``{"columns": [the
    heading over each column of fields], "rows": [[the tag of each field of the row], ...]}``. A table whose rows of fields are parted by
    a row with words of its own is two lists. A new row goes after the last one, with :func:`add_row` and any tag of it."""
    controls, out = lib.word_controls.scan(xml), []   # noqa: F821
    for rows in _tables(xml):
        runs, last = [], None
        for i, row in enumerate(rows):
            cells, why = _read(xml, row, controls)
            shape = None if why else ([c is None for c in cells], _layout(xml, row))
            if shape and shape == last:
                runs[-1][1].append(cells)
            elif shape:
                runs.append((i, [cells]))
            last = shape
        for first, run in runs:
            if (words := _heading(xml, rows, first, run[0])):
                out.append({"columns": [w for w, c in zip(words, run[0]) if c], "rows": [[c.tag for c in cells if c] for cells in run]})
    return out


def _named(value: str) -> str:
    return escape(value, {'"': "&quot;"})


def add_row(xml: str, tag: str, cells: list, bold: bool = False) -> tuple[str, list[str]]:
    """``(xml, the tags of the new row's fields)``: ``xml`` with one row more after the row that holds the field ``tag``, a copy of it whose
    fields hold ``cells``, the words for each from the left. An empty one is marked for a person (``word_controls.MARK``, in red). A cell that
    counts the rows goes on by one. A :class:`RowError`, and nothing changed, when that row cannot be followed by one like it (``the row``
    and why), when the cells are not as many as its fields, or when they hold no words."""
    wc = lib.word_controls   # noqa: F821
    controls = wc.scan(xml)
    at = next((c for c in controls if c.tag == tag and wc.is_field(c)), None)
    if at is None:
        raise RowError(f"cannot be found: the document has no field {tag}")
    rows, i = next(((rows, i) for rows in _tables(xml) for i, r in enumerate(rows) if r.start < at.start and at.end <= r.end), (None, 0))
    if rows is None:
        raise RowError("cannot be found: the field is in no table of the document's body")
    held, why = _read(xml, rows[i], controls)
    if why:
        raise RowError(why)
    fields = [c for c in held if c]
    words = [" ".join(str(w or "").split()) for w in cells]
    if len(words) != len(fields):
        raise RowError(f"has {len(fields)} field{'' if len(fields) == 1 else 's'}, and {len(words)} cell{' was' if len(words) == 1 else 's were'} given")
    if not any(words):
        raise RowError("has nothing to say: every cell given is empty")
    taken = {c.tag for c in controls}
    base = [added_to(c.tag) or c.tag for c in fields]
    n = 2
    for row in reversed(rows[:i]):   # its number: one after the rows of the list so far
        if [c is None for c in _read(xml, row, controls)[0]] != [c is None for c in held]:
            break
        n += 1
    while any(f"{b}.row{n}" in taken for b in base):
        n += 1
    tags = [f"{b}.row{n}" for b in base]
    if any(len(t) > TAG_CHARS for t in tags):
        raise RowError("has a field whose tag is too long to be given to another row")
    ids, free = {int(x) for x in _CONTROL_ID.findall(xml)}, 0
    new = _PARAGRAPH_IDS.sub("", _OF_ONE_PLACE.sub("", wc._without_marks(xml[rows[i].start:rows[i].end])[0]))
    for k in range(len(fields) - 1, -1, -1):   # the last first: what comes before stays where it is
        c = wc.scan(new)[k]
        while (free := free + 1) in ids:
            pass
        title = f"{_ADDED_TITLE.sub('', c.alias or base[k])[:TAG_CHARS - len(f' (row {n})')]} (row {n})"
        props = _CONTROL_ID.sub(f'<w:id w:val="{free}"/>', c.props)
        props = _TAG.sub(lambda m: m.group(1) + _named(tags[k]) + m.group(2), props)
        props = _ALIAS.sub(lambda m: m.group(1) + _named(title) + m.group(2), props)
        new = new[:c.open_end] + props + new[c.open_end + len(c.props):]
        made = wc.set_text(new, wc.scan(new)[k], words[k] or wc.MARK, red=not words[k], bold=bold)
        if made is None:
            raise RowError("has a field that cannot be written")
        new = made
    for start, end in reversed(_tables(f"<w:tbl>{new}</w:tbl>")[0][0].cells):
        start, end = start - len("<w:tbl>"), end - len("<w:tbl>")
        if "<w:sdt" not in new[start:end] and (m := _count_of(new[start:end])):
            said = re.sub(r"\d+", lambda d: str(int(d.group(0)) + 1), m.group(2))
            new = new[:start + m.start(2)] + said + new[start + m.end(2):]
    return xml[:rows[i].end] + new + xml[rows[i].end:], tags
