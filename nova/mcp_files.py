"""Files and lists over MCP (#790): a person's chat attaches a small text or table file it is given the text of, and brings in a list of
records given as CSV. A chat can't press a file button, and fetches no file from an address: for anything else the answer is the record's
page. Each through the Hub function the page calls, and marked a model's words as any write of one is.

A person's tools, and a model's acting for one, never an agent's."""

from __future__ import annotations

import csv
import hashlib
import io
import json

from . import importer, remarks, schema
from .hub import Invalid

CALLS = ("attach", "import")
TEXT_KINDS = {"txt": "text/plain", "md": "text/markdown", "csv": "text/csv", "tsv": "text/tab-separated-values"}
MOST = 200_000      # characters of a file or a list given as text in a call
THERE = "Attach the file there"


def tools(obj, write: dict, change: dict, record: dict) -> list[dict]:
    return [
        {"name": "attach_file", "title": "Attach a file",
         "description": f"Attach or replace a file of a record. Give the text of a {', '.join(TEXT_KINDS)} file as content, with its name "
                        "and the record's version. For any other file leave content out: the answer is the page to attach it on.",
         "inputSchema": obj({"record": record, "name": {"type": "string", "maxLength": 200, "description": "the file's name, with its ending"},
                             "content": {"type": "string", "maxLength": MOST, "description": "the file's text"},
                             "field": {"type": "string", "maxLength": 100, "description": "the file field, where the record has several"},
                             "version": {"type": "string", "description": "the version you read (meta.versionId)"}}, ["record", "name"]),
         "annotations": {**change, "title": "Attach a file"}, "_call": ("attach", None)},
        {"name": "import_records", "title": "Import a list",
         "description": "Make or change records of one type from CSV text, checked row by row as the import page does: all or none. Without "
                        "confirm nothing is written: the answer says what it would do, and asks.",
         "inputSchema": obj({"type": {"type": "string", "maxLength": 100, "description": "the record type"},
                             "csv": {"type": "string", "maxLength": MOST, "description": "the list, with a header line"},
                             "mapping": {"type": "string", "maxLength": 20000,
                                         "description": "which column fills which field, as the import page's (left out: its usual one)"},
                             "confirm": {"type": "string", "description": "the mark the question gave, once the person has agreed"}},
                            ["type", "csv"]),
         "annotations": {**change, "title": "Import a list"}, "_call": ("import", None)}]


def attach(hub, member: dict, a: dict, seq: int) -> dict:
    ref, name = a["record"], a["name"].strip()
    rec = hub.read_record(member, ref, stored=True)   # refused as opening it is
    rt = hub.type_for(hub.record_type_for_reading(ref.split("/", 1)[0]), rec)
    fields = {f["name"]: f for f in hub.attachable(rt)}
    field = a.get("field") or (next(iter(fields)) if len(fields) == 1 else "")
    if field not in fields:
        raise Invalid("pick the field to attach the file to" + (f": {', '.join(fields)}" if fields else ""))
    kind = TEXT_KINDS.get(name.rpartition(".")[2].lower()) if "." in name else None
    if a.get("content") is None or kind is None:
        hub.require_writer(member, ref, f"attach files to {hub.records_words(rt.id)}")
        link = f"/records/{ref}"
        return {"ref": ref, "attached": False, "link": link, "_text": f"{THERE}: {link}"}
    if not a.get("version"):
        raise Invalid("the arguments have problems", ["version: is required"])
    out = hub.attach(member, ref, field, a["content"].encode(), name, kind, expected_version=a["version"], cause=seq)
    return {"ref": ref, "attached": True, "field": field, "version": str((out.get("meta") or {}).get("versionId", "")),
            "_text": f"attached {name} to {ref}"}


def _usual(hub, rt, text: str) -> dict:
    """The mapping the import page starts with, its state's column too, of the columns the list has."""
    spec = remarks.raw(importer.template(rt, hub, own_states=True))
    header = [h.strip() for h in next(csv.reader(io.StringIO(text.lstrip("\ufeff"))), [])]
    columns = {k: v for k, v in (spec.get("columns") or {}).items() if v in header}
    keys = spec.get("match") or []
    if not all(k == "id" and "id" in columns or k != "id" and rt.field(k)["path"] in columns
               for k in ([keys] if isinstance(keys, str) else keys)):
        spec = {k: v for k, v in spec.items() if k not in ("match", "on_match")}   # (as the page: no key, every row is new)
    return {**spec, "columns": columns}


def import_list(hub, member: dict, a: dict) -> dict:
    tid = a["type"].strip()
    rt = hub.record_type(tid)
    if rt is None or not hub.may_read(member, tid):
        raise Invalid(f"there is no record type {tid} to import")
    mapping, data = a.get("mapping") or _usual(hub, rt, a["csv"]), a["csv"].encode()
    if not a.get("mapping") and not mapping["columns"]:   # not one heading is a field's
        raise Invalid("nothing is imported: " + importer.no_heading(hub, rt, a["csv"]))
    if importer.parse_mapping(hub, mapping, tid).format != "csv":
        raise Invalid("a list given here is CSV")
    name = f"{tid.lower()}.csv"

    def go(dry: bool, agreed: str | None) -> dict:
        return importer.run(hub, member, mapping, data, name=name, dry_run=dry, of=tid, agreed=agreed)

    got = go(True, None)
    if got["problems"]:
        raise Invalid(f"nothing is imported: {len(got['problems'])} of the rows have a problem",
                      [*([got["note"]] if got["note"] else []), *got["problems"]])
    counts = {k: len(got[k]) for k in ("created", "updated", "unchanged", "skipped")}
    said = [member["id"], tid, mapping, a["csv"], counts, got["updated"], got["confirm"]]
    mark = hashlib.sha256(json.dumps(said, default=str).encode()).hexdigest()[:16]
    words = ", ".join(f"{n} {k}" for k, n in counts.items() if n) or "no change"
    if a.get("confirm") != mark:
        moves = [f"{x['rows']}: {x['title']} {' '.join(x['says'])}" for x in got["asks"]]
        ask = f"The {got['rows']} row(s) would give {words} of {schema.mid_sentence(rt.plural)}. Import them?"
        if unread := got["unread"][:12]:   # said first: what the file says under it is in none of the records
            one, noun = len(unread) == 1, schema.mid_sentence(rt.label if counts["created"] == 1 else rt.plural)
            gives = f"{counts['created']} {noun} would be created" if words == f"{counts['created']} created" else \
                f"The {got['rows']} row(s) would give {words} of {schema.mid_sentence(rt.plural)}"
            ask = (f"The column{'' if one else 's'} {', '.join(map(repr, unread))} {'is' if one else 'are'} not read. "
                   f"{gives} without {'it' if one else 'them'}. Import them?")
        note = [got["note"]] if got["note"] else []
        return {"done": False, "question": ask, **({"moves": moves} if moves else {}), **({"note": note[0]} if note else {}), "confirm": mark,
                "_text": " ".join([ask, *note, *moves, f"Nothing is written yet. Ask the person; if they agree, call again with confirm {mark!r}."])}
    got = go(False, got["confirm"])
    if not got["written"]:
        raise Invalid("nothing is imported: it changed while it was being asked about; ask again", got["problems"])
    return {"done": True, "rows": got["rows"], **counts, "records": [*got["created"], *got["updated"]][:50],
            **({"note": got["note"]} if got["note"] else {}), "_text": " ".join([f"imported: {words}", *([got["note"]] if got["note"] else [])])}
