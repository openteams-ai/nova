"""The topics table of an SBIR batch in its Word document, with a drop-down of people in its Assignee column, and what people chose
read back, as two actions the batch's workflow calls (the settings are the edges' params, so the workflow editor sets them).

``openteams.sbir-write-table`` writes the rows of a table field of the record (the run's, or ``record``) into the record's Word file
(``file``, the field that holds it) as a table: in the place tagged ``place`` (a template's field on a line of its own), or at the end
of the file under ``heading`` when the file has no such place. Each column is a ``label`` and the row's ``field`` it shows; a column may
also have a ``link`` (the row's field holding an address, which makes its words a link), a ``group`` (a drop-down of the active
people in it, shown by name, their member id the value, and an empty choice ``none`` first; ``role`` is its older name) and a
``weight`` (its relative width). The first column's cell holds its words in a field tagged ``<key field>:<key>`` so a row is found again by its
key (the key field's words, or ``<key_extra field>/<key>`` for a row whose key another row has too), never by its place in the table.
Called again, it updates the table it finds in place: each row's cells are set from the row's values (a value that is empty
leaves the cell as it is, and never replaces a choice a person made), and only the columns the call lists are touched; with
``make`` false it never makes a table. What people left open in the office editor is saved first, as the record's own writes do.

``openteams.sbir-read-assignees`` reads the drop-downs of one column back from the record's Word file into the row field of the table
field, row by row by key: the person chosen (checked: an active person in the ``group``) becomes the row's value, and
"not assigned" empties it. It refuses in words, naming each row by its key and its ``title`` field, before it writes anything.

This is where the batch's assignment is read: the lead chooses in the Word document, and the accept edge's read puts the choices in the
rows (``sbir_guards.decision`` applies the same read before the lead's decision is taken). The Word primitives it builds on (the file's
parts, editing them as text, the controls' scan) are the document control module's, reached through :func:`dms`; what is here is the
table's own writing (``put_table``, ``set_row_cells``), the drop-down lists of people (``dropdown``, ``dropdowns``, ``choose``, ``fields``)
and the actions over them."""

import html
import json
import re

from nova import schema

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ALL_CHOSEN = "Correct the choices in the Word document, then try again."
NONE_WORDS = "Not assigned"


def dms(hub):
    """The document control module's lib: the Word reading and writing, the office editor's save, the file checks."""
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib


# ----------------------------------------------------------------------------------------------------------- the params
def _one(text) -> str:
    return " ".join(str(text or "").split())


def _list(raw, what: str) -> list[dict]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else []
        except ValueError:
            raise ValueError(f"{what} is a list of columns, as JSON.") from None
    if not isinstance(raw, list) or not all(isinstance(c, dict) and _one(c.get("label")) and _one(c.get("field")) for c in raw):
        raise ValueError(f"{what} is a list of columns, each with a label and the row's field it shows.")
    return raw


def _record(hub, run, params) -> tuple[str, dict]:
    ref = schema.ref_text(params.get("record")) or str(run.get("record") or "").strip()
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None:
        raise ValueError("Name the record whose Word file holds the table: Type/<id>.")
    return ref, rec


def table_of(hub, rec: dict, field: str) -> tuple[dict, dict]:
    """``(the table field's spec, its columns by name)``."""
    rt = hub.type_for(hub.record_type(rec["resourceType"]), rec)
    spec = rt.field(_one(field)) if field else None
    if spec is None or spec.get("type") != "table":
        raise ValueError(f"{(rt.label or rt.id)} has no table field named {field!r}.")
    return spec, {c["name"]: c for c in spec.get("columns") or []}


def keys_of(rows: list[dict], key: str, extra: str = "") -> list[str]:
    """What names each row, parallel to ``rows``: its ``key`` field's words, or ``<extra field>/<key>`` when another row of the table
    has the same words (two rows are never named alike)."""
    count: dict = {}
    for r in rows:
        k = _one(r.get(key)).casefold()
        count[k] = count.get(k, 0) + 1
    return [_one(r.get(key)) if count[_one(r.get(key)).casefold()] == 1 or not extra else f"{_one(r.get(extra))}/{_one(r.get(key))}"
            for r in rows]


# ------------------------------------------------------------------------------------------- the record's Word file
def save_open_edits(hub, ref: str) -> None:
    """What people are writing in the record's Word file in the office editor, saved as a version now (as the last of them to change
    it, as the editor's own save would be), so what is written next starts from it. It never fails: a copy that cannot be saved
    here stays for the editor to save."""
    from nova.hub import HubError
    from nova.integrations import wopi
    w = None
    for sess in list(hub.db[wopi.DRAFTS].find({"ref": ref, "working": {"$ne": None}})):
        who = sess.get("editors") or sess.get("joined") or []
        try:
            m = hub.member(who[-1]) if who else None
            if m and m.get("status") == "active":
                w = w or wopi.Wopi(hub, None)
                w.commit(m, sess, reason="before the workflow's write")
        except HubError:
            pass


def file_as_left(hub, ref: str, file_field: str) -> tuple[dict, bytes | None]:
    """``(the record, its Word file's bytes)`` as people left them: what was open in the office editor saved first; the bytes are None
    when the record holds no readable file."""
    save_open_edits(hub, ref)
    rec = hub.records.read(*ref.split("/", 1)) or {}
    att = rec.get(file_field)
    blob = att.get("blob") if isinstance(att, dict) else None
    got = hub.db.get_file(blob) if isinstance(blob, str) and blob else None
    return rec, (got[0] if got else None)


def current_file(hub, ref: str, rec: dict, file_field: str) -> bytes | None:
    """The record's Word file as people have it now, for a read that writes nothing: the copy open in the office editor that is
    not yet a version (what has been written but not saved), else the file the record holds; None when it holds none."""
    from nova.integrations import wopi
    att = rec.get(file_field)
    blob = att.get("blob") if isinstance(att, dict) else None
    if not (isinstance(blob, str) and blob):
        return None
    for sess in hub.db[wopi.DRAFTS].find({"ref": ref, "field": file_field, "base": blob}):
        got = hub.db.get_file(sess["working"]) if sess.get("working") else None
        if got:
            return got[0]
    got = hub.db.get_file(blob)
    return got[0] if got else None


def _is_word(rec: dict, file_field: str) -> bool:
    att = rec.get(file_field)
    return isinstance(att, dict) and str(att.get("name") or "").lower().endswith((".docx", ".docm"))


# ----------------------------------------------------------------------------------------------------- what a cell says
def _member_name(hub, v) -> str:
    mid = _one(v.get("reference") if isinstance(v, dict) else v).removeprefix("member:").removeprefix("Member/")
    if not mid:
        return ""
    try:
        return _one(hub.member(mid)["name"]) or mid
    except Exception:  # noqa: BLE001 - a member that is gone: its id says who
        return mid


def shown(hub, spec: dict, v) -> str:
    """A row value as the words of a cell: yes or no, a person's name, a record's key, a choice with its first letter capital."""
    if v in (None, "", []):
        return ""
    kind = (spec or {}).get("type")
    if kind == "boolean":
        return "Yes" if v is True else "No"
    if kind == "member":
        return _member_name(hub, v)
    if kind == "reference":
        ref = v.get("reference") if isinstance(v, dict) else v
        return (hub.key_of(ref) or str(ref).split("/", 1)[-1]) if isinstance(ref, str) and "/" in ref else _one(ref)
    text = _one(v)
    return text[:1].upper() + text[1:] if kind == "choice" else text


def group_of(spec: dict) -> str:
    """The group a column or a call names: ``group``, or ``role``, its older name."""
    return _one(spec.get("group")) or _one(spec.get("role"))


def people(hub, group: str) -> list[dict]:
    """The active people in ``group``, by member id."""
    return sorted(hub.active_holders(group, persons_only=True), key=lambda m: str(m["id"]))


def choices_for(hub, group: str, none: str) -> list[tuple[str, str]]:
    """What a drop-down of the people in ``group`` offers, ``(words, member id)``: ``none`` (value empty) first, then each person by
    name (two people with the same name are told apart by their id)."""
    out = [(none, "")]
    names = [_one(m.get("name")) or str(m["id"]) for m in people(hub, group)]
    for m, name in zip(people(hub, group), names):
        out.append((f"{name} ({m['id']})" if names.count(name) > 1 else name, str(m["id"])))
    return out


# ------------------------------------------------------------------------------------------------------ writing a table
def act_write_table(engine, run, step, params, actor):
    """``openteams.sbir-write-table``: see this file's words. Never fails for a record with no Word file, or a file whose table cannot be
    written: it says what it did not do."""
    hub = engine.hub
    ref, rec = _record(hub, run, params)
    lib = dms(hub)
    ww, wc, flat = lib.word_write, lib.word_controls, lib.office_flip
    file_field = _one(params.get("file")) or "file"
    spec, by_name = table_of(hub, rec, params.get("field"))
    columns = _list(params.get("columns"), "columns")
    key, extra = _one(params.get("key")), _one(params.get("key_extra"))
    rows = [r for r in rec.get(spec["name"]) or [] if isinstance(r, dict)]
    if not rows:
        return {"written": False, "summary": f"The {spec.get('label') or spec['name']} table has no rows, so none was written."}
    rec, data = file_as_left(hub, ref, file_field)
    if data is None or not _is_word(rec, file_field):
        return {"written": False, "summary": "The record has no Word file to write the table in."}
    keys = keys_of(rows, key, extra) if key else [""] * len(rows)
    held = set()
    try:
        zf = flat.open_zip(data, "The Word file")
        held = {c.tag for c in wc.scan(ww._main(zf)[1]) if c.tag}
    except flat.OfficeError as exc:
        return {"written": False, "summary": f"The table was not written: {exc}"}
    meet = [(i, k) for i, k in enumerate(keys) if key and f"{key}:{k}" in held]
    placed = 0
    try:
        if meet:   # the table is there already: its cells are set in place, a row by its key
            for i, k in meet:
                row, words, pick = rows[i], {}, []
                for col in columns:
                    cs = by_name.get(col["field"]) or {}
                    if group_of(col):
                        if _one(row.get(col["field"])):
                            pick.append((f"{col['field']}:{k}", str(row[col["field"]])))
                    elif col["field"] != key:
                        text = shown(hub, cs, row.get(col["field"]))
                        if text:
                            words[_one(col["label"])] = text
                if words:
                    data = set_row_cells(lib, data, f"{key}:{k}", words)
                for tag, value in pick:
                    if tag in held:
                        data = choose(lib, data, tag, value)
            placed = len(meet)
            what = f"Updated {placed} row(s) of the table in the Word file."
        elif params.get("make") is False:
            return {"written": False, "summary": "The Word file has no such table, so none was made."}
        else:
            header = [_one(c["label"]) for c in columns]
            built = []
            for i, row in enumerate(rows):
                cells = []
                for n, col in enumerate(columns):
                    cs = by_name.get(col["field"]) or {}
                    if group_of(col):
                        pick = {"tag": f"{col['field']}:{keys[i]}", "alias": f"{_one(col['label'])} for {keys[i] or i + 1}",
                                "items": choices_for(hub, group_of(col), _one(col.get("none")) or NONE_WORDS),
                                "value": _one(row.get(col["field"]))}
                        cells.append({"choose": pick})
                        continue
                    cell = {"text": shown(hub, cs, row.get(col["field"]))}
                    if _one(col.get("link")) and _one(row.get(col["link"])):
                        cell["link"] = _one(row[col["link"]])
                    if n == 0 and key and col["field"] == key:
                        cell.update(tag=f"{key}:{keys[i]}", alias=f"{_one(col['label'])} {keys[i]}")
                    cells.append(cell)
                built.append({"cells": cells})
            weights = [int(c.get("weight") or 0) or 10 for c in columns]
            data = put_table(lib, data, _one(params.get("place")), header, built,
                                heading=_one(params.get("heading")) or _one(spec.get("label")),
                                size=int(float(params.get("size") or 9) * 2), weights=weights)
            what = f"Wrote the {spec.get('label') or spec['name']} table in the Word file: {len(rows)} row(s)."
    except (flat.OfficeError, ValueError, KeyError) as exc:
        why = _one(" ".join(getattr(exc, "problems", None) or [str(exc)]))[:300]
        return {"written": False, "summary": f"The table in the Word file was left as it was: {why}"}
    att = rec[file_field]
    new = hub.add_file(actor, rec["resourceType"], data, att.get("name") or "document.docx", DOCX)
    hub.update_record(actor, ref, {file_field: new}, run_id=run.get("id"), comment=what)
    return {"written": True, "summary": what}


# ------------------------------------------------------------------------------------------------ reading the choices back
def read_choices(hub, rec: dict, data: bytes | None, spec: dict, params: dict) -> tuple[list[dict], list[str], list[str]]:
    """``(rows, problems, chosen)`` for the table field ``spec`` of ``rec`` and its Word file ``data``: the rows with the chosen member
    id in the row field ``column`` (taken out where "not assigned" is chosen), each problem in words naming the row by its key and its
    ``title`` field, and the keys of the rows with a person chosen."""
    lib = dms(hub)
    column, group = _one(params.get("column")), group_of(params)
    key, extra, title = _one(params.get("key")), _one(params.get("key_extra")), _one(params.get("title"))
    by_name = {c["name"]: c for c in spec.get("columns") or []}
    label = _one((by_name.get(column) or {}).get("label")) or column
    rows = [dict(r) for r in rec.get(spec["name"]) or [] if isinstance(r, dict)]
    keys = keys_of(rows, key, extra)
    index = {k.casefold(): i for i, k in enumerate(keys)}
    missing = _one(params.get("missing")) or (f"The Word document has no drop-down lists for {label}: it was made without them, "
                                              f"so nothing can be read from it.")
    if data is None:
        return rows, [f"The record has no Word file to read the {label} choices from."], []
    try:
        lists = [f for f in fields(lib, data) if f["kind"] == "drop-down-list" and f["tag"].startswith(f"{column}:")]
    except lib.office_flip.OfficeError as exc:   # noqa: F821
        return rows, [f"The Word file could not be read: {exc}"], []
    if not lists:
        return rows, [missing], []
    holders = {m["id"] for m in hub.active_holders(group)} if group else None
    group_name = group
    if group:
        try:
            group_name = _one(hub.role(group).get("name")) or group
        except Exception:  # noqa: BLE001 - a group no longer defined: its id
            group_name = group
    members = {str(m["id"]).casefold(): m["id"] for m in hub.members()}
    problems, chosen, seen = [], [], {}
    for f in lists:
        name = f["tag"][len(column) + 1:]
        i = index.get(name.casefold())
        if i is None:
            problems.append(f"A drop-down in the Word document is for {name}, which is not a row of the table: put it back as it was.")
            continue
        words = f"{keys[i]}, {_one(rows[i].get(title))}" if title and _one(rows[i].get(title)) else keys[i]
        if i in seen:
            problems.append(f"{keys[i]} has two drop-downs for {label} in the Word document: keep one.")
            continue
        seen[i] = True
        if f["value"] is None:
            problems.append(f"The {label} choice for {words} cannot be read: choose again from the list.")
            continue
        if not f["value"]:
            rows[i].pop(column, None)
            continue
        mid = members.get(f["value"].casefold(), f["value"])
        try:
            m = hub.member(mid)
        except Exception:  # noqa: BLE001 - an id of nobody
            m = None
        who = _one((m or {}).get("name")) or f["value"]
        if m is None or m.get("status") != "active" or m.get("kind") != "person":
            problems.append(f"{who} ({label} for {words}) is not an active person of the organization: choose a person who is.")
        elif holders is not None and m["id"] not in holders:
            problems.append(f"{who} ({label} for {words}) is not in the {group_name} group: choose someone who is.")
        else:
            rows[i][column] = m["id"]
            chosen.append(keys[i])
    return rows, problems, chosen


def check_choices(hub, rec: dict, data: bytes | None, spec: dict, params: dict) -> tuple[list[dict], list[str], str]:
    """``(rows, chosen, refusal)``: :func:`read_choices` with the refusal made whole, in words (``refusal`` leading it, ``none`` when
    nobody is chosen); "" when nothing is refused."""
    rows, problems, chosen = read_choices(hub, rec, data, spec, params)
    none = _one(params.get("none"))
    if not problems and not chosen and none:
        problems = [none]
    if not problems:
        return rows, chosen, ""
    only_none = not chosen and problems == [none]
    return rows, chosen, " ".join(x for x in [_one(params.get("refusal")), *problems, "" if only_none else ALL_CHOSEN] if x)


def act_read_table_choices(engine, run, step, params, actor):
    """``openteams.sbir-read-assignees``: see this file's words. Refused in words, nothing written, when a choice is wrong, a drop-down is
    not a row's, the file holds none (``missing`` says so in the workflow's words), or nobody is chosen when ``none`` says what to
    do about it (the refusal is that text). ``refusal`` leads each refusal."""
    hub = engine.hub
    ref, rec = _record(hub, run, params)
    spec, _ = table_of(hub, rec, params.get("field"))
    rec, data = file_as_left(hub, ref, _one(params.get("file")) or "file")
    rows, chosen, refusal = check_choices(hub, rec, data, spec, params)
    if refusal:
        raise ValueError(refusal)
    hub.update_record(actor, ref, {spec["name"]: rows}, run_id=run.get("id"),
                      comment=f"Read the choices in the Word document: {len(chosen)} chosen")
    return {"chosen": chosen, "summary": f"Read the {_one(params.get('column'))} choices in the Word document: {len(chosen)} chosen."}


# ---------------------------------------------------------------------------------------------- Word: drop-downs of people
def dropdown(wc, c) -> dict:
    """What a drop-down list control holds: ``{tag, alias, items, shown, value}``. ``value`` is the value of the choice whose words it
    shows (two choices that show the same words are told apart by the ``lastValue`` Word keeps); ``None`` when it cannot be told."""
    items = wc.list_items(c)
    shown = " ".join(html.unescape(c.shown).split())
    head = wc._LIST_TAG.search(c.props)
    last = wc._ATTR_LAST.search(head.group(0)) if head else None
    last = html.unescape(last.group(1)) if last else None
    same = [v for words, v in items if " ".join(words.split()) == shown]
    if len(same) == 1:
        value = same[0]
    elif same:
        value = last if last in same else None
    else:
        value = last if last is not None and last in [v for _, v in items] and not shown else None
    return {"tag": c.tag, "alias": c.alias, "items": items, "shown": shown, "value": value}


def dropdowns(wc, xml: str) -> list[dict]:
    """Every tagged drop-down list of ``xml``, in order (:func:`dropdown` of each)."""
    return [dropdown(wc, c) for c in wc.scan(xml) if c.kind == "drop-down-list" and c.tag]


def _size(half_points) -> str:
    return f'<w:sz w:val="{half_points}"/><w:szCs w:val="{half_points}"/>' if half_points else ""


def _cell_runs(ww, text: str, size, bold: bool = False, link: str = "", ctx=None) -> str:
    lines = re.split(r"\r\n|\r|\n", ww._BAD.sub("", str(text or "")))
    linked = bool(link and ctx is not None and ww._SAFE_URL.match(link) and any(lines))
    plain = ("<w:b/><w:bCs/>" if bold else "") + _size(size)
    props = ('<w:rStyle w:val="Hyperlink"/>' if linked else "") + plain
    rpr = f"<w:rPr>{props}</w:rPr>" if props else ""
    body = "".join(("<w:r><w:br/></w:r>" if n else "") + (f"<w:r>{rpr}{ww._t(l)}</w:r>" if l else "") for n, l in enumerate(lines))
    if linked:
        ctx.styles.add("Hyperlink")
        return f'<w:hyperlink r:id="{ctx.rel(link)}" w:history="1">{body}</w:hyperlink>'
    return body


def _control_props(ww, sdt_id: int, alias: str, tag: str, kind: str) -> str:
    return f'<w:sdtPr><w:alias w:val="{ww.esc(alias)}"/><w:tag w:val="{ww.esc(tag)}"/><w:id w:val="{sdt_id}"/>{kind}</w:sdtPr>'


def _cell_body(ww, cell: dict, size, ids, ctx, bold: bool = False) -> str:
    """The inside of a cell's paragraph."""
    pick = cell.get("choose")
    if pick:
        items = pick["items"]
        value = pick.get("value") if pick.get("value") in [v for _, v in items] else (items[0][1] if items else "")
        words = next((w for w, v in items if v == value), "")
        listed = "".join(f'<w:listItem w:displayText="{ww.esc(w)}" w:value="{ww.esc(v)}"/>' for w, v in items)
        rpr = f"<w:rPr>{_size(size)}</w:rPr>" if size else ""
        kind = f'<w:dropDownList w:lastValue="{ww.esc(value)}">{listed}</w:dropDownList>'
        props = _control_props(ww, next(ids), pick.get("alias") or pick["tag"], pick["tag"], kind)
        return f"<w:sdt>{props}<w:sdtContent><w:r>{rpr}{ww._t(words)}</w:r></w:sdtContent></w:sdt>"
    runs = _cell_runs(ww, cell.get("text", ""), size, bold, cell.get("link") or "", ctx)
    if cell.get("tag"):
        return (f'<w:sdt>{_control_props(ww, next(ids), cell.get("alias") or cell["tag"], cell["tag"], "<w:text/>")}'
                f'<w:sdtContent>{runs or "<w:r/>"}</w:sdtContent></w:sdt>')
    return runs


def _grid_table(ww, header: list[str], rows: list[dict], ctx, ids, size, weights) -> str:
    ctx.styles.update({"HouseTable", "TableText", "TableGap"})
    def words(c: dict) -> str:
        if c.get("choose"):
            return max((w for w, _ in c["choose"]["items"]), key=len, default="")
        return str(c.get("text", ""))
    texts = [list(map(str, header))] + [[words(c) for c in r["cells"]] for r in rows]
    if weights and len(weights) == len(header):
        total = sum(weights)
        widths = [ww.TEXT_W * w // total for w in weights]
        widths[-1] += ww.TEXT_W - sum(widths)
    else:
        widths = ww._widths(texts)
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    out = [f'<w:tbl><w:tblPr><w:tblStyle w:val="HouseTable"/><w:tblW w:w="{ww.TEXT_W}" w:type="dxa"/>{ww._borders()}'
           '<w:tblLayout w:type="fixed"/><w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="0" '
           f'w:lastColumn="0" w:noHBand="1" w:noVBand="1"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>']
    pstyle = '<w:pPr><w:pStyle w:val="TableText"/></w:pPr>'
    head = "".join(f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="{ww.HEAD_FILL}"/></w:tcPr>'
                   f'<w:p>{pstyle}{_cell_runs(ww, h, size, True)}</w:p></w:tc>' for w, h in zip(widths, header))
    out.append(f"<w:tr><w:trPr><w:cantSplit/><w:tblHeader/></w:trPr>{head}</w:tr>")
    rpr = f"<w:rPr>{_size(size)}</w:rPr>" if size else ""
    ppr = f'<w:pPr><w:pStyle w:val="TableText"/>{rpr}</w:pPr>'
    for r in rows:
        cells = "".join(f'<w:tc><w:tcPr><w:tcW w:w="{w}" w:type="dxa"/></w:tcPr><w:p>{ppr}{_cell_body(ww, c, size, ids, ctx)}</w:p></w:tc>'
                        for w, c in zip(widths, r["cells"]))
        out.append(f"<w:tr><w:trPr><w:cantSplit/></w:trPr>{cells}</w:tr>")
    out.append("</w:tbl>")
    return "".join(out) + ww._para("", ctx, "TableGap")


def put_table(lib, data: bytes, place: str, header: list[str], rows: list[dict], *, heading: str = "", size: int = 18,
              weights: list[int] | None = None, link=None) -> bytes:
    """The file with a table of ``rows`` (``header``: the column heads, in the house style, ``size`` in half-points) written in the
    place tagged ``place`` (as :func:`fill_place` writes a body), or, when the file has no such place (or ``place`` is empty) at
    the end of the file under ``heading`` (a heading of its own; none when empty). ``weights``: the columns' relative widths."""
    ww, wc = lib.word_write, lib.word_controls
    import itertools

    def change(xml, ctx, styles):
        table = _grid_table(ww, header, rows, ctx, itertools.count(ww._next_sdt_id(xml)), size, weights)
        found = [c for c in wc.scan(xml) if place and c.tag == place]
        for c in sorted(found, key=lambda c: not c.block):
            new = wc.put_block(xml, c, table)
            if new is not None:
                return new
        body_end = xml.rfind("</w:body>")
        at = xml.rfind("<w:sectPr", 0, body_end)
        if at < 0 or xml.rfind("</w:p>", 0, body_end) > at or xml.rfind("</w:tbl>", 0, body_end) > at:
            at = body_end
        return xml[:at] + (ww._body(f"## {heading}", ctx) if heading.strip() else "") + table + xml[at:]
    return ww._edit(data, change, link=link)


def _row_span(ww, xml: str, c) -> tuple[int, int, int]:
    """``(where the row holding control c starts, where it ends, where its table starts)``; OfficeError when it is in no row."""
    starts = [m.start() for m in re.finditer(r"<w:tr[\s>]", xml[:c.start])]
    end = xml.find("</w:tr>", c.end)
    tables = [m.start() for m in re.finditer(r"<w:tbl>", xml[:c.start])]
    if not starts or end < 0 or not tables:
        raise ww._flip().OfficeError(f'The field "{c.tag}" is not in a table row of the Word file.')
    return starts[-1], end + len("</w:tr>"), tables[-1]


_CELL = re.compile(r"<w:tc[\s>].*?</w:tc>", re.S)


def _cell_words(cell: str) -> str:
    return " ".join(html.unescape("".join(re.findall(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>", cell))).split())


def _with_words(ww, cell: str, text: str) -> str:
    """A table cell holding ``text`` (a paragraph for each line) in place of its words, its properties and the look of the
    paragraph and run it held kept."""
    m = re.match(r"(<w:tc[^>]*>)(<w:tcPr>.*?</w:tcPr>)?(.*)</w:tc>$", cell, re.S)
    head, props, body = m.group(1), m.group(2) or "", m.group(3)
    ppr = re.search(r"<w:pPr>.*?</w:pPr>", body, re.S)
    run = re.search(r"<w:r(?:\s[^>]*)?>\s*(<w:rPr>.*?</w:rPr>)", body, re.S)
    mark = re.search(r"<w:pPr>.*?(<w:rPr>.*?</w:rPr>)\s*</w:pPr>", body, re.S)
    rpr = run.group(1) if run else (mark.group(1) if mark else "")
    ppr_text = ppr.group(0) if ppr else ""
    lines = [l for l in re.split(r"\r\n|\r|\n", ww._BAD.sub("", str(text))) if l.strip()]
    paras = "".join(f"<w:p>{ppr_text}<w:r>{rpr}{ww._t(l)}</w:r></w:p>" for l in lines) or f"<w:p>{ppr_text}</w:p>"
    return f"{head}{props}{paras}</w:tc>"


def set_row_cells(lib, data: bytes, tag: str, values: dict[str, str]) -> bytes:
    """The file with, in the table row that holds the field tagged ``tag``, each cell whose column head (the first row of the table,
    case aside) is a key of ``values`` holding that text. The row is found by the tag, never by its place in the table. An
    :class:`OfficeError`, in words, when no field has the tag or a column head is not in the table."""
    ww, wc = lib.word_write, lib.word_controls

    def change(xml, ctx, styles):
        found = [c for c in wc.scan(xml) if c.tag == tag]
        if not found:
            raise ww._flip().OfficeError(f'The Word file has no row marked "{tag}".')
        start, end, table = _row_span(ww, xml, found[0])
        first = re.search(r"<w:tr[\s>].*?</w:tr>", xml[table:], re.S)
        heads = [_cell_words(c).casefold() for c in _CELL.findall(first.group(0))] if first else []
        row = xml[start:end]
        cells = list(_CELL.finditer(row))
        out, at = [], 0
        want = {str(k).casefold(): v for k, v in values.items()}
        for name in want:
            if name not in heads:
                raise ww._flip().OfficeError(f'The table in the Word file has no column headed "{name}".')
        for k, m in enumerate(cells):
            if k < len(heads) and heads[k] in want:
                out += [row[at:m.start()], _with_words(ww, m.group(0), want[heads[k]])]
                at = m.end()
        out.append(row[at:])
        return xml[:start] + "".join(out) + xml[end:]
    return ww._edit(data, change)


def choose(lib, data: bytes, tag: str, value: str) -> bytes:
    """The file with the drop-down list tagged ``tag`` showing the choice whose value is ``value``. An :class:`OfficeError`, in words,
    when the file has no such list or it has no such choice."""
    ww, wc = lib.word_write, lib.word_controls

    def change(xml, ctx, styles):
        found = [c for c in wc.scan(xml) if c.tag == tag and c.kind == "drop-down-list"]
        if not found:
            raise ww._flip().OfficeError(f'The Word file has no drop-down list named "{tag}".')
        new = wc.choose(xml, found[0], value)
        if new is None:
            raise ww._flip().OfficeError(f'The drop-down list "{tag}" has no choice "{value}".')
        return new
    return ww._edit(data, change)


def fields(lib, data: bytes) -> list[dict]:
    """The tagged fields of the file's main part, in order, as ``{tag, kind, words}``, and for a drop-down list its ``items`` and
    chosen ``value`` too (:func:`dropdown`)."""
    ww, wc = lib.word_write, lib.word_controls
    zf = ww._flip().open_zip(data, "The Word file")
    _, xml = ww._main(zf)
    out = []
    for c in wc.scan(xml):
        if not c.tag:
            continue
        got = {"tag": c.tag, "kind": c.kind, "words": " ".join(__import__("html").unescape(c.shown).split())}
        if c.kind == "drop-down-list":
            got.update(items=dropdown(wc, c)["items"], value=dropdown(wc, c)["value"])
        out.append(got)
    return out
