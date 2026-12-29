"""What every chunk of a submission's fill is given of the company's bid workbook (the facts workbook of document control's
setting ``facts_workbook``, a released Document, read as tables by ``lib/xlsx_write.read_tables``), so the analyst no longer
searches for the same facts again in each chunk (#269).

The workbook's tabs are the organization's own. This module knows five of them by name and gives them as plain lines:

* Company Profile and Compliance, whole (a Compliance row with no status is shown as Unknown: missing data never clears);
* Past Performance, filtered by Nova and not by the model: a row whose verification status is Verified is given, a row marked
  Verify paper is given with a mark that says to flag it, and every other row (Gap, Unverified, empty, anything else) is never
  given. A workbook with no verification column gives no past performance at all;
* Capability Statements, whose claims are given only while a past-performance row that is given backs them (a claim with no
  backing row given, or whose backing column cannot be found, is left out; one that rests on a Verify paper row is marked);
* Read Me, the workbook's own rules for citing and what never to say, whole, taken from the workbook and never copied here.

What the two filtered tabs leave out is one answer, asked twice: :func:`past_rows` and :func:`claim_rows` say which rows may be given, for the
chunk here and for whatever an agent finds or reads in the workbook itself (:func:`agent_part`, the module's ``AGENT_READS``). A person
finds and reads the whole workbook.

The company's own words, not words from outside, so nothing here is framed as untrusted. Each tab is held to a cap, and what
does not fit is said (the search over the documents still finds it): of the two tabs that are filtered, each row left out for
room is named, so a row that is withheld is never taken for one of them. ``names`` lists the facts of the two short tabs.
Nothing is given when the organization names no workbook, none is released, the SME the step reads for may not read it, or it
cannot be read."""

import re

PROFILE, COMPLIANCE, PAST, CAPABILITY, README = "Company Profile", "Compliance", "Past Performance", "Capability Statements", "Read Me"
CAPS = {PROFILE: 8000, COMPLIANCE: 8000, PAST: 12000, CAPABILITY: 8000, README: 6000}   # characters of each tab given to a chunk
VERIFIED, VERIFY_PAPER = "verified", "verify paper"
MARK = "[VERIFY PAPER: flag this for a person to check against the contract paper before it is cited] "
NOTE = ("Unknown, or no status at all, means not established: it is never Yes. A past performance row marked VERIFY PAPER may be "
        "used only with a check note on the field that uses it. A row of the workbook that is neither shown nor named here is not to be "
        "cited, also when a search finds it.")


def _f(text) -> str:
    return " ".join(str(text or "").split()).casefold()


def _dms(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib


def _table(tables: list[dict], sheet: str) -> dict | None:
    return next((t for t in tables if _f(t["sheet"]) == _f(sheet)), None)


def _column(table: dict, *words: str) -> str | None:
    """The first header of the table that holds every one of ``words`` (case and spacing aside)."""
    return next((h for h in table["headers"] if all(w in _f(h) for w in words)), None)


def _line(table: dict, row: dict, replace: dict | None = None) -> str:
    """One row as one line: the first column's words, then each other column that has words, ``Header: words``."""
    put = {**row, **(replace or {})}
    heads = table["headers"]
    first = put.get(heads[0], "") if heads else ""
    rest = "; ".join(f"{h}: {' '.join(str(put[h]).split())}" for h in heads[1:] if str(put.get(h, "")).strip())
    return f"- {first}" + (f" ({rest})" if rest and first else rest if rest else "")


def _held(lines: list[str], cap: int, names: list[str] | None = None) -> str:
    """The lines that fit in ``cap`` characters, in order, and a sentence that says how many did not. ``names``: what each row is called,
    for a tab Nova filters: the sentence names those left out for room, so that they are told from the rows that are never given."""
    out, used = [], 0
    for i, line in enumerate(lines):
        if used + len(line) + 1 > cap:
            more = f"{len(lines) - i} more rows"
            return "\n".join(out + [f"({more} may be used but do not fit here: {', '.join(names[i:])}. The search over the documents can find them)"
                                    if names else f"({more} are not shown here: the search over the documents can find them)"])
        out.append(line)
        used += len(line) + 1
    return "\n".join(out)


def _name(table: dict, row: dict, marked: bool = False) -> str:
    """What a row is called, short: the words of its first column, with the mark in brief when it is one to check against the paper."""
    return " ".join(str(row.get(table["headers"][0]) or "").split())[:60] + (" (VERIFY PAPER)" if marked else "")


def names(tables) -> list[str]:
    """What each fact given whole is called: the rows of Company Profile that hold a value and the items of Compliance. Before the agent
    answers, it searches with what it was given cut to fit, long texts first; a list of short names is never cut, so there too it
    can see which facts it has and need not look for."""
    out = []
    for sheet in (PROFILE, COMPLIANCE):
        t = _table(tables, sheet)
        value = _column(t, "value") if t and sheet == PROFILE else None
        out += [n for r in (t["rows"] if t else []) if (not value or str(r.get(value) or "").strip()) and (n := _name(t, r))]
    return list(dict.fromkeys(out))


def whole(tables, sheet, cap, unknown: bool = False) -> str:
    t = _table(tables, sheet)
    if not t:
        return ""
    status = _column(t, "status") if unknown else None
    lines = [_line(t, r, {status: r[status].strip() or "Unknown"} if status else None) for r in t["rows"]]
    return _held(lines, cap)


def past_rows(tables) -> list[tuple[int, bool]]:
    """The past performance rows an agent may have, by their place in the tab, each with whether it is one to check against the paper."""
    t = _table(tables, PAST)
    col = _column(t, "verif") if t else None
    status = [_f(r.get(col)) for r in t["rows"]] if t and col else []
    return [(i, s == VERIFY_PAPER) for i, s in enumerate(status) if s in (VERIFIED, VERIFY_PAPER)]   # not Gap, Unverified, empty or anything unforeseen


def _ids(tables) -> tuple[set, set]:
    """What the rows of :func:`past_rows` are called (their first column), and which of them are to be checked against the paper."""
    t, rows = _table(tables, PAST), past_rows(tables)
    key = {i: _f(t["rows"][i].get(t["headers"][0])) for i, _ in rows}
    return set(key.values()), {key[i] for i, paper in rows if paper}


def claim_rows(tables) -> tuple[str | None, list[tuple[int, str, bool]]]:
    """The backing column of the capability statements, and the claims an agent may have: each by its place in the tab, the past
    performance rows behind it that may be given, and whether one of those is to be checked against the paper."""
    t, (ids, marked) = _table(tables, CAPABILITY), _ids(tables)
    col = _column(t, "past performance") or _column(t, "backing") if t else None
    out = []
    for i, r in enumerate(t["rows"] if t and col else []):
        refs = [" ".join(p.split()) for p in re.split(r"[,;\n/]+", r.get(col, "")) if p.strip()]
        if given := [x for x in refs if _f(x) in ids]:
            out.append((i, ", ".join(given), any(_f(x) in marked for x in given)))
    return col, out


def past_performance(tables) -> str:
    """The rows the verification status lets through, those to check against the paper with the mark."""
    t = _table(tables, PAST)
    rows = [(t["rows"][i], paper) for i, paper in past_rows(tables)]
    return _held([_line(t, r).replace("- ", "- " + (MARK if paper else ""), 1) for r, paper in rows], CAPS[PAST],
                 [_name(t, r, paper) for r, paper in rows])


def capability(tables) -> str:
    t, (col, claims) = _table(tables, CAPABILITY), claim_rows(tables)
    rows = [(t["rows"][i], shown, paper) for i, shown, paper in claims]
    return _held([_line(t, r, {col: shown}).replace("- ", "- " + (MARK if paper else ""), 1) for r, shown, paper in rows], CAPS[CAPABILITY],
                 [_name(t, r, paper) for r, _, paper in rows])


def agent_part(hub, record, file, data) -> dict | None:
    """``AGENT_READS["sbir.bid-workbook"]``: of the bid workbook, whatever an agent searches or reads it with, the header and the rows
    of the two filtered tabs that a chunk may be given, a claim with the past performance rows that may be given; every other tab
    whole. A workbook that cannot be read as tables raises, and none of it is given."""
    lib = _dms(hub)
    if not lib.facts.is_workbook(hub, record):
        return None
    tables = lib.xlsx_write.read_tables(data(), numbered=True)
    out = {t["sheet"]: {} for t in tables if _f(t["sheet"]) in (_f(PAST), _f(CAPABILITY))}
    t = _table(tables, PAST)
    if t:
        out[t["sheet"]] = {1: {}, **{t["numbers"][i]: {} for i, _ in past_rows(tables)}}
    t, (col, claims) = _table(tables, CAPABILITY), claim_rows(tables)
    if t:
        out[t["sheet"]] = {1: {}, **{t["numbers"][i]: {t["columns"][col]: shown} for i, shown, _ in claims}}
    return out


def rules(tables) -> str:
    t = _table(tables, README)
    if not t:
        return ""
    return _held([" — ".join(" ".join(str(r[h]).split()) for h in t["headers"] if str(r.get(h, "")).strip()) for r in t["rows"]], CAPS[README])


def provide(engine, run, step, member) -> dict:
    """``PROVIDERS["sbir-facts"]``: the workbook's tabs as the fill is given them (see the top of this file):
    ``{"found": bool, "key", "revision", "names", "profile", "compliance", "past_performance", "capability_statements", "rules", "note",
    "problem"}``. The same at every chunk of a submission's fill, so it is not ``per_visit``. Read for the submission's SME."""
    hub = engine.hub
    lib = _dms(hub)
    title = lib.facts.title_of(hub)
    ref = str(run.get("record") or "")
    sub = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirPackage/") else None
    row = hub.db.members.get(str((sub or {}).get("sme") or "")) if sub else None
    found = lib.facts.released(hub, title) if title and row and row.get("kind", "person") == "person" and row.get("status") == "active" else None
    if found is None:
        return {"found": False}
    reader = hub.member(str(sub["sme"]))
    if not lib.folders.may_read_record(hub, reader, found["ref"], hub.records.read(*found["ref"].split("/", 1))):
        return {"found": False}
    if hub.kept_closer([found["ref"]], ref):   # its facts would stand in documents that more people open than it
        return {"found": False}
    try:
        tables = lib.xlsx_write.read_tables(found["data"])
    except (ValueError, OSError, KeyError) as e:
        return {"found": False, "problem": f"The facts workbook {found['key']} could not be read: {str(e)[:200].rstrip('.')}."}
    return {"found": True, "key": found["key"], "revision": found.get("revision"), "names": names(tables),
            "profile": whole(tables, PROFILE, CAPS[PROFILE]), "compliance": whole(tables, COMPLIANCE, CAPS[COMPLIANCE], unknown=True),
            "past_performance": past_performance(tables), "capability_statements": capability(tables), "rules": rules(tables), "note": NOTE}
