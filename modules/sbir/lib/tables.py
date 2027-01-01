"""The topics table of an SBIR batch in its Word document, with a drop-down of people in its Assignee column, and what people chose
read back, as two actions the batch's workflow calls (the settings are the edges' params, so the workflow editor sets them).

``sbir.write-table`` is document control's table writing (``modules/dms/lib/tables.py``, whose words say what the columns are), for the
run's record or ``record``.

``sbir.read-assignees`` reads the drop-downs of one column back from the record's Word file into the row field of the table
field, row by row by key: the person chosen (checked: an active person in the ``group``) becomes the row's value, and
"not assigned" empties it. It refuses in words, naming each row by its key and its ``title`` field, before it writes anything.

This is where the batch's assignment is read: the lead chooses in the Word document, and the accept edge's read puts the choices in the
rows (``guards.decision`` applies the same read before the lead's decision is taken)."""

from nova import hooks, schema

ALL_CHOSEN = "Correct the choices in the Word document, then try again."


def dms(hub):
    """The document control module's lib: the Word reading and writing, the file checks."""
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib


def _one(text) -> str:
    return " ".join(str(text or "").split())


def _record(hub, run, params) -> tuple[str, dict]:
    ref = schema.ref_text(params.get("record")) or str(run.get("record") or "").strip()
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None:
        raise ValueError("Name the record whose Word file holds the table: Type/<id>.")
    return ref, rec


# ------------------------------------------------------------------------- what document control's table writing holds
def table_of(hub, rec: dict, field: str) -> tuple[dict, dict]:
    return dms(hub).tables.table_of(hub, rec, field)


def file_as_left(hub, ref: str, file_field: str) -> tuple[dict, bytes | None]:
    return dms(hub).tables.file_as_left(hub, ref, file_field)


def shown(hub, spec: dict, v, at: str = "") -> str:
    return dms(hub).tables.shown(hub, spec, v, at)


def choose(lib, data: bytes, tag: str, value: str) -> bytes:
    return lib.tables.choose(lib, data, tag, value)


def fields(lib, data: bytes) -> list[dict]:
    return lib.tables.fields(lib, data)


def act_write_table(engine, run, step, params, actor):
    """``sbir.write-table``: the rows of a table field of the run's record, or of ``record``, written into its Word file by document
    control's table writing (``modules/dms/lib/tables.py``)."""
    ref, rec = _record(engine.hub, run, params)
    return dms(engine.hub).tables.write(engine, run, params, actor, ref, rec)


def current_file(hub, ref: str, rec: dict, file_field: str) -> bytes | None:
    """The record's Word file as people have it now, for a read that writes nothing: the copy open in the office editor that is
    not yet a version (what has been written but not saved), else the file the record holds; None when it holds none."""
    att = rec.get(file_field)
    blob = att.get("blob") if isinstance(att, dict) else None
    if not (isinstance(blob, str) and blob):
        return None
    if (typed := hooks.working_copy(hub, ref, file_field, blob)) is not None:
        return typed
    got = hub.db.get_file(blob)
    return got[0] if got else None


# ------------------------------------------------------------------------------------------------ reading the choices back
def read_choices(hub, rec: dict, data: bytes | None, spec: dict, params: dict) -> tuple[list[dict], list[str], list[str]]:
    """``(rows, problems, chosen)`` for the table field ``spec`` of ``rec`` and its Word file ``data``: the rows with the chosen member
    id in the row field ``column`` (taken out where "not assigned" is chosen), each problem in words naming the row by its key and its
    ``title`` field, and the keys of the rows with a person chosen."""
    lib = dms(hub)
    column, group = _one(params.get("column")), lib.tables.group_of(params)
    key, extra, title = _one(params.get("key")), _one(params.get("key_extra")), _one(params.get("title"))
    by_name = {c["name"]: c for c in spec.get("columns") or []}
    label = _one((by_name.get(column) or {}).get("label")) or column
    rows = [dict(r) for r in rec.get(spec["name"]) or [] if isinstance(r, dict)]
    keys = lib.tables.keys_of(rows, key, extra)
    index = {k.casefold(): i for i, k in enumerate(keys)}
    missing = _one(params.get("missing")) or (f"The Word document has no drop-down lists for {label}: it was made without them, "
                                              f"so nothing can be read from it.")
    if data is None:
        return rows, [f"The record has no Word file to read the {label} choices from."], []
    try:
        lists = [f for f in lib.tables.fields(lib, data) if f["kind"] == "drop-down-list" and f["tag"].startswith(f"{column}:")]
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
    """``sbir.read-assignees``: see this file's words. Refused in words, nothing written, when a choice is wrong, a drop-down is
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
