import decimal
import re

LIVE = ("drafting", "review", "approved", "released")
FILLING = ("template-missing", "template-coming", "researching", "dossier-failed", "filling", "finding", "to-research", "next")
PRICE, CAP = "total_price", "price_cap"
SHOWN, COUNTED, ASKS = 10, 6, 140   # in every submission: how many are listed, files whose pages are counted, documents looked into
ONLY = "It counts only the documents you may open, and not those left blank on purpose."
MARK = "{REQUIRES INPUT}"
SIGNS = re.compile(r"(?<![a-z])(?:signatures?|signed[\s_-]+(?:by|on|for)|date[\s_-]+signed|sign[\s_-]+here|certify|certifies|attests?)(?![a-z])", re.I)
AMOUNT = re.compile(r"\$?\s*(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")
ADDED = re.compile(r"^(.+)\.row(\d+)$")
OFFICE = ("docx", "xlsx", "pptx")
NOT_WORD, FAILED = "Not a Word document, so not counted", "The office editor could not count the pages (it may not be set up)"
LATER = "Not counted here: its own page counts them"


def some(n, one):
    return f"{n} {one}{'' if n == 1 else 's'}"


def both(words):
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def money(value):
    return f"{value:,.2f}".removesuffix(".00")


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


def cell(got):
    if got.get("problem"):
        return {"why": got["problem"]}
    words, kind = got["value"], got["kind"]
    if MARK in words or MARK in got.get("note", ""):
        return {"why": f"holds {MARK}"}
    if not words:
        return {"why": "is empty, or the workbook has not worked it out yet"}
    if kind == "error":
        return {"why": f"shows {words}: a cell it is worked out from holds no number"}
    if kind == "text" and not AMOUNT.fullmatch(words):
        return {"why": "holds no number"}
    try:
        return {"value": decimal.Decimal(re.sub(r"[\s,$]", "", words))}
    except decimal.InvalidOperation:
        return {"why": "holds no number"}


def every(nova, kind, where=None):
    """All that match, or nothing done: a list that was cut would have the answer decide on part of them."""
    found = nova.records.find(kind, where=where, limit=200, whole=True)
    if found is None:
        raise ValueError(f"Nothing was done: more than 200 records of type {kind} would have to be looked through. Ask whoever keeps these records.")
    return found


def documents(ref, nova):
    found = every(nova, "Document", {"owned_by": ref})
    return sorted((d for d in found if not d["fields"].get("left_blank")), key=lambda d: (len(d["key"] or ""), d["key"] or "", d["ref"]))


def look(ref, record, nova, state, found, room):
    """What each document of the submission has open, and what its workbooks name as price and cap. ``room``: how many more page counts."""
    defs = definitions(record, nova)
    agent, person = people(record, nova)
    if state not in FILLING:
        agent = ""
    most = {str(k).strip().casefold(): int(v) for k, v in ((record.get("limits") or {}).get("pages") or {}).items()}
    docs, cells = [], []
    for d in found:
        title = d["fields"].get("title") or ""
        key = d["key"] or ""
        name = f"{key} {title}" if key and key not in title else title or key
        file_name = (d["fields"].get("file") or {}).get("name") or ""
        ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
        fields = nova.fields(d["ref"], "file") if ext in OFFICE else None
        one = {"name": name, "open": {}, "may": 0, "unread": ext in OFFICE and fields is None,
               "most": most.get(title.strip().casefold()), "pages": None, "why": ""}
        for f in fields or []:
            if f["state"] == "filled":
                continue
            said = definition(defs, f["key"])
            if said and not said["required"]:
                one["may"] += 1
                continue
            theirs = f["state"] == "marked" or (said or {}).get("by") == "person" or SIGNS.search(f["key"]) or SIGNS.search(f["title"])
            one["open"].setdefault(person if theirs or not agent else agent, []).append(f["title"])
        if one["most"]:
            if ext != "docx":
                one["why"] = NOT_WORD
            elif not room[0]:
                one["why"] = LATER
            else:
                room[0] -= 1
                one["pages"] = nova.pages(d["ref"], "file")
                one["why"] = "" if one["pages"] is not None else FAILED
        if ext == "xlsx" and fields is not None:
            named = nova.cells(d["ref"], "file")
            got = {PRICE: {"why": "cannot be read"}} if named is None else {}
            for n, held in (named or {}).items():
                want = n.casefold().removeprefix("fill_")
                if want in (PRICE, CAP) and want not in got:
                    got[want] = cell(held)
            if "value" in got.get(PRICE, {}):
                got[PRICE]["marked"] = sum(1 for f in fields if f["state"] == "marked")
            if got:
                cells.append((name, got))
        docs.append(one)
    return agent, docs, cells


def row(about, says, tone, detail):
    return {"about": about, "says": says, "tone": tone, "detail": detail}


def still_open(record, agent, docs):
    by = {}
    for d in docs:
        for who, fields in d["open"].items():
            by[who] = by.get(who, 0) + len(fields)
    n, held = sum(by.values()), sum(1 for d in docs if d["open"])
    may, unread = sum(d["may"] for d in docs), [d["name"] for d in docs if d["unread"]]
    said = [f"In {some(held, 'document')}, for {both([f'{w} ({c})' for w, c in sorted(by.items(), key=lambda x: (-x[1], x[0]))])}."] if n else []
    if n and not record.get("every_field_required"):
        said.append("It may be sent on with fields open.")
    if may:
        said.append(f"{some(may, 'more field' if n else 'field')} may stay empty.")
    if unread:
        said.append(f"{both(unread)} could not be read.")
    if n:
        return row("Fields still to fill", f"{n} open", "waiting" if set(by) == {agent} else "attention", " ".join(said))
    return row("Fields still to fill", "Not known", "attention", " ".join(said))


def price(cells):
    title = "Price against the cap"
    prices = [(name, c[PRICE]) for name, c in cells if PRICE in c]
    caps = [(name, c[CAP]) for name, c in cells if CAP in c]
    known = [(n, c["value"]) for n, c in prices if "value" in c]
    if not known:
        return row(title, "Not known", "attention", f"The cell {PRICE} of {prices[0][0]} {prices[0][1]['why']}.")
    if len({v for _, v in known}) > 1:
        return row(title, "Two prices", "attention", f"The workbooks differ: {both([f'{money(v)} in {n}' for n, v in known])}.")
    asked, limit = known[0][1], next((c["value"] for _, c in caps if "value" in c), None)
    n = next((c["marked"] for _, c in prices if c.get("marked")), 0)
    short = f" {n} cell{' is' if n == 1 else 's are'} left empty for a person to fill, so the total may be short." if n else ""
    if limit is None:
        why = f"The cell {CAP} of {caps[0][0]} {caps[0][1]['why']}." if caps else f"No workbook here has a cell named {CAP}."
        return row(title, f"{money(asked)}, cap not known", "waiting", f"From {known[0][0]}. {why}{short}")
    if asked > limit:
        return row(title, f"{money(asked - limit)} over", "attention", f"{money(asked)}, and the cap is {money(limit)}. From {known[0][0]}.{short}")
    if short:
        return row(title, f"{money(asked)} of {money(limit)} so far", "attention", f"From {known[0][0]}.{short}")
    return row(title, f"{money(asked)} of {money(limit)}", "done", f"From {known[0][0]}.")


def pages(docs):
    asked = [d for d in docs if d["most"]]
    over = [d for d in asked if d["pages"] is not None and d["pages"] > d["most"]]
    said = [both([f"{d['name']}: {d['pages']} of {d['most']}" for d in over]) + "."]
    dark = [d for d in asked if d["pages"] is None]
    for why in dict.fromkeys(d["why"] for d in dark):
        said.append(f"{why}: {both([f'{d['name']} (at most {d['most']})' for d in dark if d['why'] == why])}.")
    return row("Pages against the limit", f"{some(len(over), 'document')} over", "attention", " ".join(said))


def under_way(record, state):
    status = state if state in LIVE else "drafting" if state in FILLING else state
    return status in LIVE and not record.get("submitted_on") and not record.get("result")


def rows_of(ref, record, state, found, room, nova):
    agent, docs, cells = look(ref, record, nova, state, found, room)
    rows = []
    if any(d["open"] or d["unread"] for d in docs):
        rows.append(still_open(record, agent, docs))
    if any(PRICE in c for _, c in cells):
        rows.append(price(cells))
    if any(d["most"] and d["pages"] is not None and d["pages"] > d["most"] for d in docs):
        rows.append(pages(docs))
    return rows


def run(input, nova):
    here, room = input["record"], [COUNTED]
    if here:
        one = nova.records.one(here["ref"])
        if one is None or not under_way(one["fields"], one["state"]):
            return {"rows": []}
        rows = rows_of(here["ref"], one["fields"], here.get("stage") or one["state"], documents(here["ref"], nova), room, nova)
        return {"rows": [{"submission": None, **r} for r in rows], "notes": [ONLY] if rows else []}
    mine = [r for r in every(nova, "SbirPackage") if under_way(r["fields"], r["state"])]
    mine.sort(key=lambda r: (str(r["fields"].get("close_date") or "9999"), r["ref"]))
    out, looked_into, shown = [], 0, 0
    for r in mine:
        if shown == SHOWN or looked_into >= ASKS:
            break
        found = documents(r["ref"], nova)
        looked_into += len(found)
        shown += 1
        out += [{"submission": r["ref"], **row_} for row_ in rows_of(r["ref"], r["fields"], r["state"], found, room, nova)]
    notes = [ONLY] if out else []
    if len(mine) > shown:
        notes.append(f"The {shown} that close first are here: {some(len(mine) - shown, 'more submission')} can be read on {'its' if len(mine) - shown == 1 else 'their'} own page.")
    return {"rows": out, "notes": notes}
