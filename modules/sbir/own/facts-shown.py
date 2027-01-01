import re

# as lib/facts.py: the tabs it knows by name, the characters of each a chunk is given, and the rows it may be given
PROFILE, COMPLIANCE, PAST, CAPABILITY, README = "Company Profile", "Compliance", "Past Performance", "Capability Statements", "Read Me"
CAPS = {PROFILE: 8000, COMPLIANCE: 8000, PAST: 12000, CAPABILITY: 8000, README: 6000}
VERIFIED, VERIFY_PAPER = "verified", "verify paper"
MARK = "[VERIFY PAPER: flag this for a person to check against the contract paper before it is cited] "
NOTE = ("Unknown, or no status at all, means not established: it is never Yes. A past performance row marked VERIFY PAPER may be "
        "used only with a check note on the field that uses it. A row of the workbook that is neither shown nor named here is not to be "
        "cited, also when a search finds it.")


def f(text):
    return " ".join(str(text or "").split()).casefold()


def column(table, *words):
    return next((h for h in table["headers"] if all(w in f(h) for w in words)), None)


def line(table, row, replace=None):
    put = {**row, **(replace or {})}
    heads = table["headers"]
    first = put.get(heads[0], "") if heads else ""
    rest = "; ".join(f"{h}: {' '.join(str(put[h]).split())}" for h in heads[1:] if str(put.get(h, "")).strip())
    return f"- {first}" + (f" ({rest})" if rest and first else rest if rest else "")


def held(lines, cap, names=None):
    out, used = [], 0
    for i, one in enumerate(lines):
        if used + len(one) + 1 > cap:
            more = f"{len(lines) - i} more rows"
            return "\n".join(out + [f"({more} may be used but do not fit here: {', '.join(names[i:])}. The search over the documents can find them)"
                                    if names else f"({more} are not shown here: the search over the documents can find them)"])
        out.append(one)
        used += len(one) + 1
    return "\n".join(out)


def name(table, row, marked=False):
    return " ".join(str(row.get(table["headers"][0]) or "").split())[:60] + (" (VERIFY PAPER)" if marked else "")


def tables_of(ref, nova):
    """``{tab: {"headers", "rows"}}`` of the tabs known by name. A tab whose first row is not its row 1 has no headers."""
    blocks = (nova.blocks(ref, "file") or {}).get("blocks") or []
    known = {f(t): t for t in CAPS}
    out, n = {}, 0
    for i, b in enumerate(blocks):
        if b["level"] != 1:
            continue
        n += 1
        title = known.get(f(b["text"]))
        if not title or title in out:
            continue
        rows = nova.table(ref, "file", n) or []
        # an agent given the tab in part (agent_reads) is told so in the line after its name, and its rows are not numbered
        partial = i + 1 < len(blocks) and blocks[i + 1]["text"].startswith("(agents are given this sheet")
        if not rows or not (partial or i + 2 < len(blocks) and blocks[i + 2]["text"].startswith("1 |")):
            rows = []
        heads = {}
        for at, cell in enumerate(rows[0] if rows else []):
            h = " ".join(cell.split())
            if h and h.casefold() not in {x.casefold() for x in heads.values()}:
                heads[at] = h
        records = [{h: row[at].strip() if at < len(row) else "" for at, h in heads.items()} for row in rows[1:]]
        out[title] = {"headers": list(heads.values()), "rows": [r for r in records if any(r.values())]}
    return out


def past_rows(tables):
    t = tables.get(PAST)
    col = column(t, "verif") if t else None
    status = [f(r.get(col)) for r in t["rows"]] if t and col else []
    return [(i, s == VERIFY_PAPER) for i, s in enumerate(status) if s in (VERIFIED, VERIFY_PAPER)]


def claim_rows(tables):
    t = tables.get(CAPABILITY)
    past = tables.get(PAST)
    key = {i: f(past["rows"][i].get(past["headers"][0])) for i, _ in past_rows(tables)}
    ids, marked = set(key.values()), {key[i] for i, paper in past_rows(tables) if paper}
    col = column(t, "past performance") or column(t, "backing") if t else None
    out = []
    for i, r in enumerate(t["rows"] if t and col else []):
        refs = [" ".join(p.split()) for p in re.split(r"[,;\n/]+", r.get(col, "")) if p.strip()]
        if given := [x for x in refs if f(x) in ids]:
            out.append((i, ", ".join(given), any(f(x) in marked for x in given)))
    return col, out


def facts(tables):
    """The sections the fill is given, each ``(its name, its words)``."""
    names = []
    for sheet in (PROFILE, COMPLIANCE):
        t = tables.get(sheet)
        value = column(t, "value") if t and sheet == PROFILE else None
        names += [n for r in (t["rows"] if t else []) if (not value or str(r.get(value) or "").strip()) and (n := name(t, r))]
    out = [("names", ", ".join(dict.fromkeys(names)))]
    for sheet, part in ((PROFILE, "profile"), (COMPLIANCE, "compliance")):
        t = tables.get(sheet)
        if t:
            status = column(t, "status") if sheet == COMPLIANCE else None
            out.append((part, held([line(t, r, {status: r[status].strip() or "Unknown"} if status else None) for r in t["rows"]], CAPS[sheet])))
    t = tables.get(PAST)
    if t:
        rows = [(t["rows"][i], paper) for i, paper in past_rows(tables)]
        out.append(("past_performance", held([line(t, r).replace("- ", "- " + (MARK if paper else ""), 1) for r, paper in rows], CAPS[PAST],
                                             [name(t, r, paper) for r, paper in rows])))
    t = tables.get(CAPABILITY)
    if t:
        col, claims = claim_rows(tables)
        rows = [(t["rows"][i], shown, paper) for i, shown, paper in claims]
        out.append(("capability_statements", held([line(t, r, {col: shown}).replace("- ", "- " + (MARK if paper else ""), 1)
                                                   for r, shown, paper in rows], CAPS[CAPABILITY], [name(t, r, paper) for r, _, paper in rows])))
    t = tables.get(README)
    if t:
        out.append(("rules", held([" \u2014 ".join(" ".join(str(r[h]).split()) for h in t["headers"] if str(r.get(h, "")).strip())
                                   for r in t["rows"]], CAPS[README])))
    return out + [("note", NOTE)]


def run(input, nova):
    title = " ".join(str(((input.get("organization") or {}).get("dms") or {}).get("facts_workbook") or "").split())[:200]
    sme = str((input["record"] or {}).get("fields", {}).get("sme") or "")
    if not title or not sme or not nova.active("sme"):
        return {"sections": []}
    found = nova.records.find("Document", {"title": title}, limit=200) or []
    mine = [d for d in found if d["state"] == "released" and f(d["fields"].get("title")) == f(title) and d["fields"].get("file")]
    if not mine:
        return {"sections": []}
    book = sorted(mine, key=lambda d: (len(d["key"] or ""), d["key"] or "", d["ref"]))[0]
    try:
        tables = tables_of(book["ref"], nova)
    except Exception as e:
        return {"sections": [{"title": "problem", "text": f"The facts workbook {book['key']} could not be read: {str(e)[:200].rstrip('.')}."}]}
    revision = book["fields"].get("revision")
    sections = [("facts workbook", f"{book['key']}" + (f" revision {revision}" if revision is not None else "")), *facts(tables)]
    return {"sections": [{"title": t, "text": words} for t, words in sections if words]}
