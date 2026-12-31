import re

LIVE = ("drafting", "review", "approved", "released")
LISTED = 12
FILLING = ("template-missing", "template-coming", "researching", "dossier-failed", "filling", "finding", "to-research", "next")
SIGNS = re.compile(r"(?<![a-z])(?:signatures?|signed[\s_-]+(?:by|on|for)|date[\s_-]+signed|sign[\s_-]+here|certify|certifies|attests?)(?![a-z])", re.I)
ADDED = re.compile(r"^(.+)\.row(\d+)$")
OFFICE = ("docx", "xlsx", "pptx")


def some(n, one):
    return f"{n} {one}{'' if n == 1 else 's'}"


def fold(tag):
    return str(tag or "").strip().casefold().removeprefix("fill_")


def definitions(record, nova):
    made = record.get("made_from") or {}
    template = made.get("reference") if isinstance(made, dict) else made
    if not template:
        return {}
    try:
        rows = nova.table(template, "field_definitions", 1) or []
    except Exception:
        return {}
    if not rows:
        return {}
    heads = [str(h).strip().casefold() for h in rows[0]]
    out = {}
    for row in rows[1:]:
        got = {h: str(v).strip() for h, v in zip(heads, row)}
        if got.get("tag"):
            out[fold(got["tag"])] = {"required": got.get("required", "").casefold() not in ("no", "n", "false", "0", "optional"),
                                     "by": got.get("answered by", "").casefold()}
    return out


def definition(defs, key):
    added = ADDED.match(str(key or ""))
    return defs.get(fold(key)) or defs.get(fold(added.group(1) if added else ""))


def people(record, nova):
    """Who the analyst agent's open fields wait for while it fills, and who the rest wait for."""
    sme = next((m for m in nova.group("sbir-sme") if m["id"] == record.get("sme")), None)
    person = "anyone in SBIR SME" if sme is None else f"the {sme['name']}" if sme["kind"] == "agent" else sme["name"]
    agents = [m for m in nova.group("sbir-analyst") if m["kind"] == "agent"]
    agent = "" if not agents else f"the {agents[0]['name']}" if len(agents) == 1 else "an agent"
    return agent, person


def every(nova, kind, where=None):
    """All that match, or nothing done: a list that was cut would have the answer decide on part of them."""
    found = nova.records.find(kind, where=where, limit=200, whole=True)
    if found is None:
        raise ValueError(f"Nothing was done: more than 200 records of type {kind} would have to be looked through. Ask whoever keeps these records.")
    return found


def documents(ref, nova):
    found = every(nova, "Document", {"owned_by": ref})
    return sorted((d for d in found if not d["fields"].get("left_blank")), key=lambda d: (len(d["key"] or ""), d["key"] or "", d["ref"]))


def looked(d, defs, agent, person, most, nova):
    """What one document has open: ``(who has which fields to answer, its pages where over, whether its file could not be read)``."""
    title = d["fields"].get("title") or ""
    file_name = (d["fields"].get("file") or {}).get("name") or ""
    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    fields = nova.fields(d["ref"], "file") if ext in OFFICE else None
    waits = {}
    for f in fields or []:
        said = definition(defs, f["key"])
        if f["state"] == "filled" or said and not said["required"]:
            continue
        theirs = f["state"] == "marked" or (said or {}).get("by") == "person" or SIGNS.search(f["key"]) or SIGNS.search(f["title"])
        waits.setdefault(person if theirs or not agent else agent, []).append(f["title"])
    limit, over = most.get(title.strip().casefold()), ""
    if limit and ext == "docx":
        pages = nova.pages(d["ref"], "file")
        over = f"{pages} pages, limit {limit}" if pages is not None and pages > limit else ""
    return waits, over, ext in OFFICE and fields is None


def listed(fields):
    more = len(fields) - LISTED
    return ", ".join(fields[:LISTED]) + (f" and {more} more" if more > 0 else "")


def row(document, open_, tone, who):
    return {"document": document, "open": open_, "tone": tone, "who": who}


def run(input, nova):
    record = input["record"]
    if not record:
        return {"rows": []}
    held, state = record["fields"], record["state"]
    status = state if state in LIVE else "drafting" if state in FILLING else state
    if status not in LIVE or held.get("submitted_on") or held.get("result"):
        return {"rows": []}
    defs = definitions(held, nova)
    agent, person = people(held, nova)
    if state not in FILLING:
        agent = ""
    most = {str(k).strip().casefold(): int(v) for k, v in ((held.get("limits") or {}).get("pages") or {}).items()}
    ideas = [s["document"] for s in (held.get("assessment") or {}).get("suggestions") or [] if s.get("state") == "open" and s.get("n")]
    rows, docs = [], documents(record["ref"], nova)
    for d in docs:
        waits, over, unread = looked(d, defs, agent, person, most, nova)
        n, m = sum(len(f) for f in waits.values()), ideas.count(d["ref"])
        tags = [t for t in (f"{n} open" if n else "", over, "Could not be read" if unread else "") if t]
        tone = "attention" if tags else ""
        tags += [some(m, "suggestion")] if m else []
        if tags:
            who = "; ".join(f"{name[:1].upper()}{name[1:]}: {listed(fields)}" for name, fields in waits.items())
            rows.append(row(d["ref"], "; ".join(tags), tone, who))
    rest = len(docs) - len(rows)
    if docs and not rows:
        rows.append(row(None, None, None, "No document has anything open."))
    elif rest:
        rows.append(row(None, None, None, f"{some(rest, 'document')} {'has' if rest == 1 else 'have'} nothing open and {'is' if rest == 1 else 'are'} not listed."))
    return {"rows": rows}
