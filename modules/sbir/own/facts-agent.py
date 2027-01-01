import re

# as lib/facts.py (agent_part): the two tabs an agent is given only rows of, and which rows those are
PAST, CAPABILITY = "Past Performance", "Capability Statements"
VERIFIED, VERIFY_PAPER = "verified", "verify paper"
# as lib/xlsx_write.read_tables of document control: past these the workbook is not read as tables, and none of it is given
SHEETS, ROWS, COLUMNS, CELLS = 40, 5000, 60, 100000


def f(text):
    return " ".join(str(text or "").split()).casefold()


def column(table, *words):
    return next((h for h in table["heads"].values() if all(w in f(h) for w in words)), None)


def table_of(sheet):
    """A sheet as ``{"sheet", "heads": {column number: header}, "rows": [(row number, {header: words})]}``: the headers are row 1's."""
    heads, rows = {}, []
    for number, cells in sheet["rows"]:
        if number == 1:
            for at, cell in enumerate(cells, 1):
                h = " ".join(cell.split())
                if h and h.casefold() not in {x.casefold() for x in heads.values()}:
                    heads[at] = h
            continue
        record = {h: cells[at - 1].strip() if at <= len(cells) else "" for at, h in heads.items()}
        if any(record.values()):
            rows.append((number, record))
    return {"sheet": sheet["name"], "heads": heads, "rows": rows}


def run(input):
    title = f(((input.get("organization") or {}).get("dms") or {}).get("facts_workbook"))[:200]
    if not title or f((input["record"] or {}).get("fields", {}).get("title")) != title:
        return {"sheets": None}
    sheets = input["sheets"]
    if sheets is None:
        raise ValueError("the facts workbook cannot be read as tables")
    if len(sheets) > SHEETS or sum(1 for s in sheets for _, cells in s["rows"] for c in cells if c) > CELLS \
            or any(n > ROWS + 1 or len(cells) > COLUMNS for s in sheets for n, cells in s["rows"]):
        raise ValueError("the facts workbook is more than is read as tables")
    tables = [table_of(s) for s in sheets]
    out = {t["sheet"]: {} for t in tables if f(t["sheet"]) in (f(PAST), f(CAPABILITY))}
    past, caps = (next((t for t in tables if f(t["sheet"]) == f(name)), None) for name in (PAST, CAPABILITY))
    ids, status = set(), column(past, "verif") if past else None
    if past:
        given = [(n, r) for n, r in past["rows"] if status and f(r[status]) in (VERIFIED, VERIFY_PAPER)]
        ids = {f(r[next(iter(past["heads"].values()))]) for _, r in given} if given else set()
        out[past["sheet"]] = {1: {}, **{n: {} for n, _ in given}}
    if caps:
        backing = column(caps, "past performance") or column(caps, "backing")
        at = next((i for i, h in caps["heads"].items() if h == backing), None)
        out[caps["sheet"]] = {1: {}}
        for n, r in caps["rows"] if backing else []:
            refs = [" ".join(p.split()) for p in re.split(r"[,;\n/]+", r[backing]) if p.strip()]
            if shown := [x for x in refs if f(x) in ids]:
                out[caps["sheet"]][n] = {at: ", ".join(shown)}
    return {"sheets": out}
