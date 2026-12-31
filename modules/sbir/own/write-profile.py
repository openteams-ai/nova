import json
import re

# The module's solicitation.parse and what it needs, as written there: held to it by a test (tests/test_sbir_profile_own.py).
PHASES = {"i": "I", "1": "I", "phase i": "I", "phase 1": "I", "ii": "II", "2": "II", "phase ii": "II", "phase 2": "II"}
KEYS = {"agency", "title", "max_proposals", "font", "font_size", "font_size_max", "margins_in", "header", "sections", "page_limits", "portal_parts", "options", "criteria"}
TABLES = {"sections": {"phase", "order", "heading", "guidance", "max_words"}, "page_limits": {"phase", "document", "max_pages"},
          "portal_parts": {"phase", "name", "what", "limit"}, "options": {"phase", "months", "what"},
          "criteria": {"phase", "order", "name", "asks", "weight"}}
MAX_ROWS = {"sections": 60, "page_limits": 40, "portal_parts": 40, "options": 20, "criteria": 24}
SHORT = {"agency": 200, "title": 300, "font": 60, "header": 500, "heading": 200, "document": 200, "name": 200, "limit": 200}
LONG = {"guidance": 2000, "what": 1000, "asks": 2000}
MAX_PROFILE = 60000
MAX_GAPS = 4000
MAX_CRITERIA = 12
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)


def kind(value):
    """What a JSON value is, by the name the module's refusal gives it."""
    named = ((bool, "bool"), (int, "int"), (float, "float"), (list, "list"), (dict, "dict"))
    return next((name for t, name in named if isinstance(value, t)), "str")


def phase_of(value):
    """``"I"`` or ``"II"`` for Phase I, I, 1 (and the same for two), else None."""
    return PHASES.get(" ".join(str(value if value is not None else "").lower().split()))


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def parse(raw) -> tuple[dict, list[str]]:
    """``(the profile as the record holds it, the problems in words)``: ``raw`` is the JSON text (or the object) the analyst gave."""
    if isinstance(raw, dict):
        data = raw
    else:
        text = str(raw or "").strip()
        if len(text) > MAX_PROFILE:
            return {}, [f"the profile is {len(text)} characters: keep it under {MAX_PROFILE}"]
        try:
            data = json.loads(text)
        except ValueError:
            return {}, ["the profile is not one JSON object: write {\"sections\": [...], ...} and nothing else"]
    if not isinstance(data, dict):
        return {}, ["the profile is not one JSON object: write {\"sections\": [...], ...} and nothing else"]
    problems, out = [], {}
    for k in data:
        if k not in KEYS:
            problems.append(f"{str(k)[:40]!r} is not a key of the profile (use {', '.join(sorted(KEYS))})")

    def text_ok(where, v, cap):
        if not isinstance(v, str):
            problems.append(f"{where} is words, not {kind(v)}")
        elif len(v) > cap:
            problems.append(f"{where} is {len(v)} characters: keep it under {cap}")
        elif HTML.search(v):
            problems.append(f"{where} has raw HTML: write plain words")
        elif ADDRESS.search(v):
            problems.append(f"{where} has a web address: say where to look in words")
        else:
            return True
        return False

    for k in ("agency", "title", "font", "header"):
        if data.get(k) is not None and text_ok(k, data[k], SHORT[k]):
            out[k] = data[k].strip()
    for k, whole in (("max_proposals", True), ("font_size", False), ("font_size_max", False), ("margins_in", False)):
        v = data.get(k)
        if v is None:
            continue
        if not _num(v) or v <= (0 if k != "margins_in" else -1) or (whole and v != int(v)) or v > 1000:
            problems.append(f"{k} is a positive number{' (whole)' if whole else ''}, not {str(v)[:30]!r}")
        else:
            out[k] = int(v) if whole else v
    if "font_size" in out and "font_size_max" in out and out["font_size_max"] < out["font_size"]:
        problems.append("font_size_max (the largest font size) is below font_size (the smallest)")
    for table, cols in TABLES.items():
        rows = data.get(table)
        if rows is None:
            continue
        if not isinstance(rows, list):
            problems.append(f"{table} is a list of rows")
            continue
        if len(rows) > MAX_ROWS[table]:
            problems.append(f"{table} has {len(rows)} rows: at most {MAX_ROWS[table]}")
            continue
        made, orders = [], set()
        for n, r in enumerate(rows, 1):
            where = f"{table} row {n}"
            if not isinstance(r, dict):
                problems.append(f"{where} is an object of {', '.join(sorted(cols))}")
                continue
            extra = sorted(set(r) - cols)
            if extra:
                problems.append(f"{where} has {', '.join(map(str, extra[:3]))}, which {table} does not take")
            row = {}
            ph = phase_of(r.get("phase"))
            if ph is None:
                problems.append(f"{where}: the phase is I or II, not {str(r.get('phase'))[:20]!r}")
                continue
            row["phase"] = ph
            for c in cols - {"phase"}:
                v = r.get(c)
                if v is None:
                    continue
                if c in ("order", "max_words", "max_pages", "months", "weight"):
                    if not _num(v) or v <= 0 or v != int(v) or v > 100000:
                        problems.append(f"{where}: {c} is a positive whole number, not {str(v)[:30]!r}")
                    else:
                        row[c] = int(v)
                elif text_ok(f"{where}: {c}", v, SHORT.get(c) or LONG[c]):
                    row[c] = v.strip()
            need = {"sections": "heading", "page_limits": "document", "portal_parts": "name", "criteria": "name"}.get(table)
            if need and not row.get(need):
                problems.append(f"{where}: give its {need}")
            if table == "sections":
                if "order" not in row:
                    problems.append(f"{where}: give its order (1, 2, 3 ...)")
                elif (ph, row["order"]) in orders:
                    problems.append(f"{where}: order {row['order']} is used twice in phase {ph}: orders are unique within a phase")
                else:
                    orders.add((ph, row["order"]))
            if table == "criteria":
                if "order" not in row:
                    problems.append(f"{where}: give its order (1 is the most important; two that count the same share one)")
                if row.get("name"):
                    if (ph, row["name"].casefold()) in orders:
                        problems.append(f"{where}: {row['name'][:60]} is there twice in phase {ph}")
                    orders.add((ph, row["name"].casefold()))
            made.append(row)
        for ph in ("I", "II") if table == "criteria" else ():
            mine = [r for r in made if r["phase"] == ph]
            if len(mine) > MAX_CRITERIA:
                problems.append(f"criteria has {len(mine)} rows of phase {ph}: at most {MAX_CRITERIA}")
            if len({"weight" in r for r in mine}) > 1:
                problems.append(f"criteria: some of phase {ph} have a weight and some have none: give each its weight, or none when the solicitation gives only an order")
        out[table] = made
    return out, problems


def run(input, nova):
    params, record = input["params"], input["record"]
    data, problems = parse(params.get("profile"))
    if problems:
        raise ValueError("The profile cannot be written: " + "; ".join(problems[:5]))
    answer = {"set": data}
    gaps = str(params.get("gaps") or "").strip()
    if gaps:
        said = "what is still not known" if str(params.get("by_kind") or "") == "person" else "what the analyst agent could not establish"
        answer["comments"] = [{"ref": record["ref"], "body": f"{said}. {gaps}"[:MAX_GAPS + 200]}]
    wrote = ", ".join(f"{len(data[t])} {t.replace('_', ' ')}" for t in TABLES if t in data)
    answer["output"] = {"summary": f"Wrote the profile into {record['key'] or record['ref']}: {wrote}."}
    return answer
