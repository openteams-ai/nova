"""Facts a package's fields are filled from when it is made (dms 67): a workbook of the organization's standing facts, kept as a
released Document, and a field whose definition names a row of it.

**The facts workbook** is a Document the organization keeps (a controlled workbook, revised and approved like any other) and
names by its title in the setting ``facts_workbook`` of the group ``dms`` (``organization.dms.facts_workbook``; Settings > Document
control). Each sheet is a table: its first row names the columns and each row after it is one fact, found by the words in its
first column (the **key column**, ``Field`` for instance). What a fact holds is in its **value column**: the first column headed
``Value`` (case and spacing aside), else the second column. A sheet's name and a row's key are compared with case and spacing
aside. Nothing in the workbook is run: a formula cell is the value last saved in it, and it is read by :func:`lib.xlsx_write.read_tables`
within its bounds (a workbook past them is not used, and the package says so).

**A field names its fact** in the ``Source`` column of its definition (``field_definitions.py``): ``<Sheet> / <Row>``, for
instance ``Company Profile / Registration number``. Any other Source is words for a person, as ever; one that names no sheet
or row of the workbook fills nothing.

**Filling happens when a package is made** (:func:`fill_package`, called by ``dms.use-template`` once its documents are made),
from the revision of the workbook that was released then: a later revision reaches the next package made, never one already made.
A field is filled only when its row is there with a value (a value that its definition's kind, limit or choices refuse is left as
well), and a row found twice with two different values is left, since either could be wrong. What is left stays for a person, as
before. The document's history says "Filled by Nova from DOC-14 revision 3: <fields>.", the workbook's key and revision. A
field a document already holds is never written over. Standard library only."""

from nova.store import DESC

SETTING_GROUP = "dms"
SETTING_NAME = "facts_workbook"
BY = "Nova"            # who the history says wrote a fact into a field
SOURCE_SEPARATOR = "/"


def _one(text) -> str:
    """Words as compared: case and spacing aside."""
    return " ".join(str(text or "").split()).casefold()


def title_of(hub) -> str:
    """The title of the facts workbook (``organization.dms.facts_workbook``), one line; empty when the organization names none."""
    group = (hub.organization or {}).get(SETTING_GROUP)
    named = group.get(SETTING_NAME) if isinstance(group, dict) else ""
    return " ".join(str(named or "").split())[:200]


def is_workbook(hub, rec: dict | None) -> bool:
    """Whether the record is the facts workbook the organization names: the Document of that title, in whatever state."""
    title = title_of(hub)
    return bool(title) and (rec or {}).get("resourceType") == "Document" and _one(rec.get("title")) == _one(title)


def named_by(source) -> tuple[str, str] | None:
    """``(sheet, row)`` when a definition's Source names a fact (``Company Profile / Registration number``: the words before the
    first ``/`` are the sheet, the rest is the row), else None: both parts must have words. A sheet's name has no ``/`` in
    Excel, so the first one divides them; a row's key may have any."""
    sheet, sep, row = str(source or "").partition(SOURCE_SEPARATOR)
    sheet, row = " ".join(sheet.split()), " ".join(row.split())
    return (sheet, row) if sep and sheet and row else None


def value_column(headers: list[str]) -> str | None:
    """The column a sheet's facts are held in: the first headed ``Value``, else the second column; None when it has neither."""
    for h in headers:
        if _one(h) == "value":
            return h
    return headers[1] if len(headers) > 1 else None


def lookup(tables: list[dict], sheet: str, row: str) -> str:
    """The value of the fact ``row`` of the sheet ``sheet`` in the tables :func:`lib.xlsx_write.read_tables` reads: the value
    column's words of the row whose first column is ``row``. Empty when there is no such sheet or row, when the row's value is
    empty, or when the row is there more than once with different values."""
    for table in tables:
        if _one(table["sheet"]) != _one(sheet):
            continue
        headers = table["headers"]
        key, value = (headers[0] if headers else None), value_column(headers)
        if not key or not value:
            return ""
        found = {" ".join(r[value].split()) for r in table["rows"] if _one(r[key]) == _one(row) and r[value].strip()}
        return found.pop() if len(found) == 1 else ""
    return ""


def _candidates(hub, title: str) -> list[dict]:
    """The documents that carry ``title`` and are not put aside (superseded or discarded), by id. A template's own are not among them:
    what it holds is a form to fill in, never what the organization says of itself."""
    rows = hub.without_patterns(hub.records.search("Document", text=title, limit=None))
    return sorted((d for d in rows if _one(d.get("title")) == _one(title)
                   and not (hub.marked(d, "finished") and not hub.marked(d, "in_force"))), key=lambda d: str(d["id"]))


def released_data(hub, doc: dict) -> dict | None:
    """What the document held when it was last released, or None when it never was: a document in force is that, one being
    revised is its last released version, never the draft."""
    if hub.marked(doc, "in_force"):
        return doc
    own = hub.type_for(hub.record_type(doc.get("resourceType") or "Document"), doc)
    for v in hub.db.record_versions.find({"type": doc.get("resourceType") or "Document", "id": doc["id"]}, sort=[("version", DESC)]):
        if own.is_marked((v.get("data") or {}).get("status"), "in_force"):
            return v["data"]
    return None


def released(hub, title: str) -> dict | None:
    """The facts workbook titled ``title`` as it was last released: ``{"ref", "key", "revision", "data"}`` (``data``: its file's
    bytes), or None when no document of that title has been released with a workbook for its file."""
    for doc in _candidates(hub, title):
        data = released_data(hub, doc)
        att = (data or {}).get("file")
        got = hub.db.get_file(att["blob"]) if isinstance(att, dict) and att.get("blob") else None
        if got is not None:
            ref = f"Document/{doc['id']}"
            return {"ref": ref, "key": hub.key_of(ref) or ref, "revision": (data or {}).get("revision"), "data": got[0]}
    return None


def source_of(found: dict) -> str:
    """What the history says the facts came from: the workbook's key and revision, ``DOC-14 revision 3``."""
    return f"{found['key']} revision {found['revision']}" if found.get("revision") is not None else str(found["key"])


def fill_package(hub, actor: dict, package: str, reader: dict | None = None, run_id=None) -> dict:
    """Fill the fields of a package's draft documents whose definitions name a fact (see the top of this file), once, as the
    package is made. ``reader``: who the package is made for; the workbook is used only when they may read it, and only when no
    limit keeps it from others who may open the package. ``{filled: n, from: the source's words, problem: why the workbook could
    not be used}``: ``filled`` 0 and no ``problem`` when the organization names no workbook, none of that title is released, or no
    field names a fact. Never raises for a workbook that cannot be read: that is the ``problem``."""
    out = {"filled": 0, "from": "", "problem": ""}
    title = title_of(hub)
    pf = lib.package_fields   # noqa: F821 - lib/package_fields.py
    defs = pf.definitions_of(hub, package) if title else {}
    wanted = {k: n for k, d in defs.items() if (n := named_by(d.get("source")))}
    if not wanted:
        return out
    found = released(hub, title)
    if found is None:
        return out
    if reader is not None and not lib.folders.may_read_record(hub, reader, found["ref"], hub.records.read(*found["ref"].split("/", 1))):   # noqa: F821
        return out
    if hub.kept_closer([found["ref"]], package):   # everybody who opens the package reads what is filled in it (dms 112)
        return out
    try:
        tables = lib.xlsx_write.read_tables(found["data"])   # noqa: F821 - lib/xlsx_write.py
    except (ValueError, OSError, KeyError) as e:
        return {**out, "problem": f"The facts workbook {found['key']} could not be read, so no field was filled from it: {str(e)[:200].rstrip('.')}."}
    facts = {k: lookup(tables, *n) for k, n in wanted.items()}
    src = source_of(found)
    for ref, doc in pf.package_documents(hub, package):
        values = {}
        for f in pf.document_fields(hub, doc) or []:
            d = pf.definition_of(defs, f["key"])
            value = facts.get(pf._folded(f["key"]), "") if d else ""
            if f["state"] != "filled" and value and not lib.field_definitions.value_problems(d, value):   # noqa: F821
                values[f["key"]] = value
        if values:
            got = pf.fill_document(hub, actor, ref, doc, values, run_id=run_id, source={k: [src] for k in values}, by=BY)
            out["filled"] += len(got["filled"]) if got else 0
    return {**out, "from": src if out["filled"] else ""}
