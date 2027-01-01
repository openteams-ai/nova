"""What is still open in a submission, for the person who opens it: a card on the submission's own page (``PANELS`` ``sbir.still-open``) and one
page with the whole list (``PAGES`` ``sbir.still-open``, at ``/pages/sbir/still-open``).

The page says six things of each submission that is not yet with the agency, the nearest closing date first, one line each: the days to the closing
date, the fields still to fill and who must answer them, the price against the cap, the pages against their limit, the signatures still missing, and
the score; and under it each document with something open, by who must answer. ``?of=SBIR-12`` shows that one alone. The card has only what is open or
over, and the price: the rest is on the submission's page beside it (its details, the strip of its workflow, document control's score). With
nothing to say, or before there are documents, there is no card.

Nothing here is kept, and nothing is worked out a second way. Each figure is read when the page is drawn, from what the checks of the workflow read:

* a field is open as document control's own check has it (``package_fields.file_fields``, with the template's definitions for what may stay empty
  and who answers), a page count is the one that check makes (``package_fields.pdf_pages``) against the submission's own ``limits``;
* the price and the cap are two cells of the submission's workbook, named ``total_price`` and ``price_cap`` (:data:`PRICE`, :data:`CAP`), as the
  workbook itself worked them out: Nova adds nothing up;
* the signatures are the workflow's (each step a person signs) and the record's; the score is document control's (``scores.total``).

What is not known is said in words, never as a 0. A document the reader may not open is left out without a word: no title, and no count.

A file is read once for its content, whoever asks (:data:`_READ`, by the file's hash, which changes with its bytes). Counting pages makes the
office editor lay the document out, which takes seconds: only the page does it, at most :data:`COUNTED` files at a time, and the card shows the
count once it is known. Nothing here writes a record, and no model is asked: the hub's own note that a person saw the submission is all that is kept."""

import re
from datetime import date
from decimal import Decimal, InvalidOperation

from nova import clock, views_words, visibility
from nova.hub import Invalid, NotFound

TYPE, FLOW = "SbirPackage", "sbir-submission"
PAGE = "sbir.still-open"
LIVE = ("drafting", "review", "approved", "released")   # the package's states in which something may still be open
# the workflow's states before the analyst agent has filled all it can (finding, to-research and next: of a submission that began before sbir 7)
FILLING = ("template-missing", "template-coming", "researching", "dossier-failed", "filling", "finding", "to-research", "next")
PRICE, CAP = "total_price", "price_cap"   # the names of the two cells a cost workbook gives Nova (each may begin with fill_)
SOON, NEAR = 3, 10    # days to the closing date from which it is marked: management's and the SME's own due dates (the workflow's)
LISTED = 12           # fields named on one line of the page: past this it says how many more
SHOWN = 10            # submissions on the page: past this it says how many more
COUNTED = 6           # files one view of the page has the office editor lay out to count their pages
LATER, NOT_WORD, FAILED = ("Not counted yet", "Not a Word document, so not counted",   # why a page count is not known
                           "The office editor could not count the pages (it may not be set up)")
KEPT = 2000           # files whose reading is kept
_AMOUNT = re.compile(r"\$?\s*(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")
_PLACE = re.compile(r"(?:'((?:[^']|'')+)'|([^'!]+))!\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?")   # as a name points to a cell: 'Cost sheet'!$B$12, or a merged one, $B$12:$C$12
_READ: dict = {}      # {(blob, name, type): what the file says (``_reading``)}
_PAGES: dict = {}     # {blob: its pages}


def _lb():
    return lib   # noqa: F821 - the module's files, by name


def _dms(hub):
    return next(m.module for m in hub.pack.modules if m.id == "dms").lib


def _some(n: int, one: str) -> str:
    return f"{n} {one}{'' if n == 1 else 's'}"


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def _day(value) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except ValueError:
        return None


# ---------------------------------------------------------------------------------------------------------------- one file
def _keep(cache: dict, key, value):
    while len(cache) >= KEPT:
        cache.pop(next(iter(cache), None), None)   # another thread may have taken it out already
    cache[key] = value
    return value


def _cell(xf, book, place: str) -> dict:
    """What the one cell a name points to holds: ``{"value": Decimal}``, or ``{"why": words}`` for one that holds no number."""
    at = _PLACE.fullmatch(place)
    name = (at.group(1).replace("''", "'") if at.group(1) else at.group(2)).casefold() if at else None
    part = next((p for n, p in book.sheets if n.casefold() == name), None)
    if part is None:
        return {"why": "names no cell of the workbook"}
    sheet, row, col = book.sheet(part), int(at.group(4)), xf.col_number(at.group(3))
    if at.group(5) and sheet.merge_at(col, row) != (col, row, xf.col_number(at.group(5)), int(at.group(6))):
        return {"why": "names more than one cell"}
    _, kind, value, _ = sheet.cells.get((row, col)) or (0, "", None, False)
    words = (book.cell_text(sheet, row, col) if kind in ("s", "str", "inlineStr") else value or "").strip()
    if xf.MARK in words or (row, col) in book.marked(part):   # in the cell, or in the note on it while it is empty
        return {"why": f"holds {xf.MARK}"}
    if not words:
        return {"why": "is empty, or the workbook has not worked it out yet"}
    if kind == "e":
        return {"why": f"shows {words}: a cell it is worked out from holds no number"}
    if kind not in ("", "n") and not _AMOUNT.fullmatch(words):   # words in a cell: a number only when it can be read one way
        return {"why": "holds no number"}
    try:
        return {"value": Decimal(re.sub(r"[\s,$]", "", words))}
    except InvalidOperation:
        return {"why": "holds no number"}


def _cells(xf, flat, data: bytes) -> dict:
    """What the cells a workbook names :data:`PRICE` and :data:`CAP` hold (:func:`_cell`), each only when it has the name."""
    class Whole(xf.Book):   # each sheet to its end: a total may stand below the last field, past which a Book keeps no cell
        def sheet(self, part, limit=(0, 0)):
            return super().sheet(part, (1048576, 16384))

    book, cells = Whole(flat.template_to_document(data, "xltx")[0]), {}
    for name in book.names:
        want = name.name.casefold().removeprefix("fill_")
        if want in (PRICE, CAP) and want not in cells:
            cells[want] = _cell(xf, book, name.text)
    if "value" in cells.get(PRICE, {}) and (n := sum(len(book.marked(part)) for _, part in book.sheets)):
        cells[PRICE]["marked"] = n   # cells left empty for a person: the total is of the others
    return cells


def _reading(hub, doc: dict) -> dict | None:
    """What a document's own file says: ``{"ext", "fields": [{"key", "title", "state"}] or None when it cannot be read, "cells": {...}}``. None for
    a document with no Word document, workbook or presentation: it has no field."""
    dms = _dms(hub)
    att = doc.get("file") if isinstance(doc.get("file"), dict) else {}
    key = (att.get("blob"), att.get("name"), att.get("contentType"))
    if key in _READ:
        return _READ[key]
    got = dms.package_fields.document_file(hub, doc)
    if got is None:
        return None
    data, ext = got
    said = {"ext": ext, "fields": dms.package_fields.file_fields(data, ext), "cells": {}}
    if ext == "xlsx" and said["fields"] is not None:
        try:
            said["cells"] = _cells(dms.xlsx_fill, dms.office_flip, data)
        except (dms.office_flip.OfficeError, ValueError, KeyError):   # a sheet no field stands on is missing from the file
            said["cells"] = {PRICE: {"why": "cannot be read"}}
    return _keep(_READ, key, said)


def _pages(hub, doc: dict, ext: str, room: list | None) -> tuple[int | None, str]:
    """``(the pages of a Word document, why they are not known)``. ``ext``: what its file is. ``room``: how many more files may be laid out in this
    view (a list of one number, counted down), None on the card, which lays out none."""
    if ext != "docx":
        return None, NOT_WORD
    blob = doc["file"]["blob"]
    if blob in _PAGES:
        return _PAGES[blob], ""
    if room is None or room[0] <= 0:
        return None, LATER
    room[0] -= 1
    pf = _dms(hub).package_fields
    got = pf.document_file(hub, doc)
    n = pf.pdf_pages(*got) if got else None
    if n is None:
        return None, FAILED
    return _keep(_PAGES, blob, n), ""


# --------------------------------------------------------------------------------------------------------------- who
def _name(hub, mid) -> str:
    row = hub.db.members.get(mid) if mid else None
    if not row:
        return ""
    return f"the {row['name']}" if row.get("kind") == "agent" else row["name"]


def _anyone(hub, role) -> str:
    """Who work waits for that is given to a group: "anyone in SBIR manager", or its agent when only agents hold it."""
    try:
        got = hub.role(role)
    except Exception:  # noqa: BLE001 - a group since removed
        return "someone"
    held = got.get("holders") or []
    if held and all(m.get("kind") == "agent" for m in held):
        return f"the {held[0]['name']}" if len(held) == 1 else "an agent"
    return f"anyone in {got.get('name') or role}"


def _sme(hub, rec: dict) -> str:
    return _name(hub, rec.get("sme")) or _anyone(hub, "sbir-sme")


def _now_at(hub, member, ref: str) -> dict:
    """Where the submission's workflow has it, as ``member`` may know it: ``{"run", "wf", "state", "label", "item", "who", "title", "due", "late", "stuck"}``;
    ``who`` is "Nova" while no one holds a step of it; ``stuck``: one of its steps failed, and nothing goes on until it is tried again. Empty when no work of it goes on, or the member may not see that work."""
    run = next((r for r in hub.engine.runs(record=ref, status="running") if r["workflow_id"] == FLOW), None)
    if run is None:
        return {}
    wf, _ = hub.workflow_of(run)
    steps = {s.id: s for s in wf.steps}
    at = [steps[k] for k, v in run["steps"].items() if k in steps and v.get("state") in ("active", "waiting", "queued") and steps[k].at_state]
    state = at[0].at_state if at else run.get("at")
    item = next(iter(hub.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"}, "status": {"$in": ["open", "claimed", "held"]}})), None)
    label = next((s.get("label") or s["id"] for s in (wf.shape or {}).get("states") or [] if s["id"] == state), "")
    out = {"run": run, "wf": wf, "state": state, "label": label, "item": item, "who": "Nova", "title": "", "due": "", "late": False,
           "stuck": item is None and any(v.get("state") == "failed" and not v.get("failed_over") for v in run["steps"].values())}
    if item is None:
        return out
    if not visibility.may_see_item(hub, member, item, run):
        return {**out, "item": None, "who": ""}
    out["who"] = _name(hub, item.get("claimed_by") or item.get("assignee")) or _anyone(hub, item.get("role"))
    out["title"] = steps[item["step_id"]].title if item.get("step_id") in steps else ""
    if item.get("due_at"):
        out["due"] = clock.shown(item["due_at"], hub.engine.zone())
        out["late"] = out["due"] < hub.engine.now().strftime("%Y-%m-%d %H:%M")
    return out


def _filler(hub, at: dict) -> str:
    """The analyst agent, while it still has the submission to fill; ``""`` once it is done, or when a person was given its work."""
    if at.get("state") not in FILLING:
        return ""
    item = at.get("item") or {}
    given = hub.db.members.get(item["assignee"]) if item.get("assignee") else None
    if item.get("step_id") == "fill" and (item.get("persons_only") or (given or {}).get("kind") == "person"):
        return ""
    agents = hub.engine.agents_that_could(at["wf"].step("fill"))
    return "" if not agents else f"the {agents[0]['name']}" if len(agents) == 1 else "an agent"


# ---------------------------------------------------------------------------------------------------- one submission, read
def _documents(hub, member, ref: str) -> list[tuple[str, dict]]:
    """The documents of the submission that ``member`` may read, in the package's order, but for those marked as left blank: read in one query, and as
    the hub shows them to that person (of one being revised, the revision in force, unless they have a part in the revision). One they may not
    read is not in it, and nothing says that there is one."""
    refs = [r for r in hub.package_contents(ref) if hub.is_a(r.split("/", 1)[0], "Document") and hub.may_read(member, r.split("/", 1)[0])]
    got = hub.records.read_many(refs)
    force = hub.in_force_rows(list(got.values()))
    face = lambda r: {**force[r]["data"], "meta": got[r].get("meta")} if r in force and not hub.sees_draft(member, r) else got[r]   # noqa: E731
    seen = hub.redact_all(member, [face(r) for r in refs if r in got])
    blank = _dms(hub).left_blank.is_blank
    return [(f"{d['resourceType']}/{d['id']}", d) for d in hub.reachable(seen) if not blank(d)]


def _called(hub, doc: dict) -> str:
    key, title = (doc.get("meta") or {}).get("key") or "", hub.short_title(doc)
    return f"{key} {title}" if key and key not in title else title or key


def look(hub, member, ref: str, rec: dict, room: list | None = None) -> dict:
    """What is open in the submission ``rec`` (as ``member`` may read it): ``{"at", "documents": [...], "price", "limits"}``. Each document is
    ``{"ref", "name", "open": {who: [field title]}, "may": n that may stay empty, "unread": bool, "most", "pages", "why", "ideas": n}``."""
    dms = _dms(hub)
    pf = dms.package_fields
    at = _now_at(hub, member, ref)
    defs = pf.definitions_of(hub, rec)
    agent, person = _filler(hub, at), _sme(hub, rec)
    limits = rec.get("limits") if isinstance(rec.get("limits"), dict) else {}
    most = {str(k).strip().casefold(): int(v) for k, v in (limits.get("pages") or {}).items()}
    ideas = [s for s in dms.scores.assessment_of(rec)["suggestions"] if s.get("state") == "open" and s.get("n")]
    out, cells = [], []
    for dref, doc in _documents(hub, member, ref):
        said = _reading(hub, doc)
        one = {"ref": dref, "name": _called(hub, doc), "open": {}, "may": 0, "unread": bool(said) and said["fields"] is None,
               "most": None, "pages": None, "why": "", "ideas": sum(1 for s in ideas if s["document"] == dref)}
        for f in (said or {}).get("fields") or []:
            if f["state"] == "filled":
                continue
            d = pf.definition_of(defs, f["key"])
            if d and not d["required"]:   # as document control's check leaves it out
                one["may"] += 1
                continue
            theirs = f["state"] == "marked" or (d or {}).get("by") == "person" or _lb().fill.signs(f["key"], f["title"])
            one["open"].setdefault(person if theirs or not agent else agent, []).append(f["title"])
        one["most"] = most.get(str(doc.get("title") or "").strip().casefold()) or most.get(hub.short_title(doc).strip().casefold())
        if one["most"]:
            one["pages"], one["why"] = _pages(hub, doc, (said or {}).get("ext", ""), room)
        if (said or {}).get("cells"):
            cells.append((one["name"], said["cells"]))
        out.append(one)
    return {"at": at, "agent": agent, "documents": out, "cells": cells, "limits": limits, "ideas": sum(d["ideas"] for d in out),
            "wrong": sum(1 for s in ideas if s.get("wrong") and any(d["ref"] == s["document"] for d in out))}


# --------------------------------------------------------------------------------------------------------- the six facts
def _row(text: str, tag: str, tone: str = "", detail: str = "", **more) -> dict:
    return {"text": text, "tags": [{"text": tag, "tone": tone}], "detail": detail, **more}


def _closing(hub, rec: dict) -> dict:
    day, today = _day(rec.get("close_date")), hub.engine.now().date()   # the organization's own day
    if day is None:
        return _row("Closing date", "Not known", "attention", "No closing date is written on this submission.")
    left = (day - today).days
    words = f"In {_some(left, 'day')}" if left > 0 else "Today" if left == 0 else f"{_some(-left, 'day')} ago"
    return _row("Closing date", words, "attention" if left <= SOON else "waiting" if left <= NEAR else "", day.isoformat())


def _open(hub, rec: dict, got: dict) -> dict:
    title, docs = "Fields still to fill", got["documents"]
    if not docs:
        state, who = got["at"].get("state"), got["at"].get("who")
        if state == "finding":
            return _row(title, "No documents yet", "waiting", "Nova is looking for the template of its agency and phase.")
        if state == "template-missing":
            return _row(title, "No documents yet", "attention", "No released template is for its agency and phase" + (f": {who} has to choose one." if who else "."))
        if state == "template-coming":
            return _row(title, "No documents yet", "waiting", "A new template for its agency and phase is being made" + (f": {who} has it released." if who else "."))
        return _row(title, "Not known", "", "There is no document here that you may open.")
    by: dict[str, int] = {}
    for d in docs:
        for who, fields in d["open"].items():
            by[who] = by.get(who, 0) + len(fields)
    n, held, may, unread = sum(by.values()), sum(1 for d in docs if d["open"]), sum(d["may"] for d in docs), [d["name"] for d in docs if d["unread"]]
    said = [f"In {_some(held, 'document')}, for {_and([f'{w} ({c})' for w, c in sorted(by.items(), key=lambda x: (-x[1], x[0]))])}."] if n else []
    if n and not rec.get("every_field_required"):
        said.append("It may be sent on with fields open.")
    if may:
        said.append(f"{_some(may, 'more field' if n else 'field')} may stay empty.")
    if unread:
        said.append(f"{_and(unread)} could not be read.")
    if n:   # only an agent's: nobody has to do anything about it yet
        return _row(title, f"{n} open", "waiting" if set(by) == {got["agent"]} else "attention", " ".join(said))
    return _row(title, "Not known", "attention", " ".join(said)) if unread else _row(title, "None", "done", " ".join(said))


def _money(value: Decimal) -> str:
    return f"{value:,.2f}".removesuffix(".00")


def _price(hub, rec: dict, got: dict) -> dict:
    title = "Price against the cap"
    prices = [(name, c[PRICE]) for name, c in got["cells"] if PRICE in c]
    caps = [(name, c[CAP]) for name, c in got["cells"] if CAP in c]
    known = [(n, c["value"]) for n, c in prices if "value" in c]
    if not prices:
        return _row(title, "Not known", "", f"No workbook here has a cell named {PRICE}.")
    if not known:
        return _row(title, "Not known", "attention", f"The cell {PRICE} of {prices[0][0]} {prices[0][1]['why']}.")
    if len({v for _, v in known}) > 1:
        return _row(title, "Two prices", "attention", f"The workbooks differ: {_and([f'{_money(v)} in {n}' for n, v in known])}.")
    price, limit = known[0][1], next((c["value"] for _, c in caps if "value" in c), None)
    n = next((c["marked"] for _, c in prices if c.get("marked")), 0)
    short = f" {n} cell{' is' if n == 1 else 's are'} left empty for a person to fill, so the total may be short." if n else ""
    if limit is None:
        why = f"The cell {CAP} of {caps[0][0]} {caps[0][1]['why']}." if caps else f"No workbook here has a cell named {CAP}."
        return _row(title, f"{_money(price)}, cap not known", "waiting", f"From {known[0][0]}. {why}{short}")
    if price > limit:
        return _row(title, f"{_money(price - limit)} over", "attention", f"{_money(price)}, and the cap is {_money(limit)}. From {known[0][0]}.{short}")
    if short:
        return _row(title, f"{_money(price)} of {_money(limit)} so far", "attention", f"From {known[0][0]}.{short}")
    return _row(title, f"{_money(price)} of {_money(limit)}", "done", f"From {known[0][0]}.")


def _no_limit(hub, member, rec: dict) -> str:
    """Why a submission has no page limit, in words: its solicitation names none, has no approved profile, or had none when this was made."""
    sol = _lb().solicitation
    if not hub.may_read(member, "SbirSolicitation"):
        return "No page limit is written on this submission."
    profile = sol.profile_for(hub, rec.get("solicitation_number"), f"{TYPE}/{rec['id']}")
    if profile is None:
        return "Its solicitation has no approved profile, so no page limit is known."
    if sol.limits_for(profile, rec.get("phase"))["pages"]:
        return "The solicitation names page limits, but its profile was approved after this submission was made: nothing checks them here."
    return "No page limit is named in the solicitation."


def _over(d: dict) -> bool:
    return bool(d["most"]) and d["pages"] is not None and d["pages"] > d["most"]


def _page_limits(hub, member, rec: dict, got: dict, card: bool) -> dict:
    title = "Pages against the limit"
    if not got["limits"].get("pages"):
        return _row(title, "No limit known", "", _no_limit(hub, member, rec))
    asked = [d for d in got["documents"] if d["most"]]
    if not asked:
        return _row(title, "Not known", "", "The solicitation's page limits name none of the documents you may open here.")
    known = [d for d in asked if d["pages"] is not None]
    over, dark = [d for d in known if _over(d)], [d for d in asked if d["pages"] is None]
    counted = over if card else over + [d for d in known if d not in over]   # the card names what is in the way, the page all of them
    said = [_and([f"{d['name']}: {d['pages']} of {d['most']}" for d in counted]) + "."] if counted else []
    for why in dict.fromkeys(d["why"] for d in dark):
        those = [d for d in dark if d["why"] == why]
        if card and why == LATER:
            said.append(f"{_some(len(those), 'document')} with a limit {'is' if len(those) == 1 else 'are'} not counted yet: the page linked above counts {'it' if len(those) == 1 else 'them'}.")
        else:
            said.append(f"{why}: {_and([f'{d['name']} (at most {d['most']})' for d in those])}.")
    if over:
        return _row(title, f"{_some(len(over), 'document')} over", "attention", " ".join(said))
    if dark:
        return _row(title, "Not all counted" if known else "Not counted", "waiting", " ".join(said))
    return _row(title, "Within it", "done", " ".join(said) or f"{_some(len(known), 'document')} {'has' if len(known) == 1 else 'have'} a limit.")


def _signatures(hub, member, ref: str, got: dict) -> dict:
    """The signatures its workflow asks for (each step a person signs) and which of them this pass of the work has: one given before it was sent back
    does not count, nor one whose record changed since."""
    title, at = "Signatures", got["at"]
    if not at:
        return _row(title, "Not known", "", "No work goes on for this submission that you may see.")
    missing, said = 0, []
    signed = hub.signatures(member, ref)   # the member's own read: the hub writes down that they saw the submission, once in a while, as its page does
    sees = visibility.Viewer(hub, member)
    for step in at["wf"].steps:
        if step.kind != "gate" or not step.meaning or not sees.step_visible(at["wf"], step.id)[0]:
            continue
        mine = next((s for s in signed if s["step"] == step.id and s["run"] == at["run"]["id"] and s["meaning"] == step.meaning), None)
        if mine and mine["current"] and mine["valid"]:
            said.append(f"{mine['name']} signed \u201c{step.meaning}\u201d on {clock.shown(mine['at'], hub.engine.zone())[:10]}.")
            continue
        item = at.get("item") or {}
        # who has the step now, who signed it in this pass, else its group: the person is picked anew each time it is sent on
        who = at["who"] if item.get("step_id") == step.id else mine["name"] if mine else _anyone(hub, step.role)
        missing += 1
        said.append(f"{who[:1].upper()}{who[1:]} has to sign \u201c{step.meaning}\u201d" + (": what was signed has changed since." if mine else "."))
    if not said:
        return _row(title, "None asked for")
    if missing:
        return _row(title, f"{missing} missing", "waiting", " ".join(said))
    return _row(title, "All given", "done", " ".join(said))


def _score(hub, rec: dict, got: dict) -> dict:
    """The latest total, and how many suggestions are open."""
    scores = _dms(hub).scores
    held = scores.tidy(hub, scores.assessment_of(rec))
    _, after = scores.compared(held)
    ideas = f"{_some(got['ideas'], 'suggestion')} open" + (f", {got['wrong']} about a statement that may be wrong" if got["wrong"] else "") + "." if got["ideas"] else ""
    if after is None:
        now = "It is being scored." if scores.open_round(rec) else held["note"] if held.get("note") else "No agent has scored it."
        return _row("Score", "Not scored", "", " ".join(x for x in (now, ideas) if x))
    value, scored = scores.total(after)
    part = f"{scored} of {len(after['criteria'])} criteria scored." if scored < len(after["criteria"]) else ""
    return _row("Score", f"{value} of 5", "", " ".join(x for x in ("An agent's estimate.", part, ideas or "No suggestion is open.") if x))


def facts(hub, member, ref: str, rec: dict, got: dict) -> list[dict]:
    """The page's six rows, in the order they decide."""
    return [_closing(hub, rec), _open(hub, rec, got), _price(hub, rec, got), _page_limits(hub, member, rec, got, card=False),
            _signatures(hub, member, ref, got), _score(hub, rec, got)]


# ------------------------------------------------------------------------------------------------------------- the card
ONLY = "It counts only the documents you may open, and not those left blank on purpose."


def with_us(rec: dict) -> bool:
    """Whether something may still be open in a submission: it is not withdrawn, and the agency does not have it yet."""
    return rec.get("status") in LIVE and not rec.get("submitted_on") and not rec.get("result")


def panel(hub, member, ref: str, rec: dict) -> dict | None:
    """The card of a submission's page: the fields still to fill, the price where a workbook has one, and the pages of a document over its limit.
    None when there is none of these, before there are documents, and once the agency has it or it is withdrawn."""
    if not with_us(rec):
        return None
    got = look(hub, member, ref, rec)
    docs, rows = got["documents"], []
    if any(d["open"] or d["unread"] for d in docs):
        rows.append(_open(hub, rec, got))
    if any(PRICE in cells for _, cells in got["cells"]):
        rows.append(_price(hub, rec, got))
    if any(_over(d) for d in docs):
        rows.append(_page_limits(hub, member, rec, got, card=True))
    return {"title": "Ready in time?", "page": PAGE, "rows": rows, "note": ONLY} if rows else None


# ------------------------------------------------------------------------------------------------------------- the page
def _listed(fields: list[str]) -> str:
    more = len(fields) - LISTED
    return ", ".join(fields[:LISTED]) + (f" and {more} more" if more > 0 else "")


def _document_rows(got: dict) -> list[dict]:
    rows = []
    for d in got["documents"]:
        n = sum(len(f) for f in d["open"].values())
        over = _over(d)
        tags = [t for t in ({"text": f"{n} open", "tone": "attention"} if n else None,
                            {"text": f"{d['pages']} pages, limit {d['most']}", "tone": "attention"} if over else None,
                            {"text": "Could not be read", "tone": "attention"} if d["unread"] else None,
                            {"text": _some(d["ideas"], "suggestion")} if d["ideas"] else None) if t]
        if tags:
            rows.append({"ref": d["ref"], "text": d["name"], "tags": tags,
                         "lines": [f"{who[:1].upper()}{who[1:]}: {_listed(fields)}" for who, fields in d["open"].items()]})
    return rows


def _over_words(rec: dict) -> str:
    said = {"selected": "The agency selected it for award.", "not-selected": "The agency did not select it.",
            "withdrawn": "It was withdrawn after it was submitted."}.get(str(rec.get("result") or ""))
    if said:
        return said
    if rec.get("submitted_on"):
        return f"It was submitted to the agency on {str(rec['submitted_on'])[:10]}. The agency has not answered yet."
    return "It was withdrawn." if rec.get("withdrawn_reason") or rec.get("withdrawn_because") else "It is no longer worked on."


def _has(hub, at: dict) -> str:
    """Who has the submission now, in the words a view's column of who has the work says it, with what they have to do and
    by when. Empty when no work of it goes on, or the person looking may not see that work."""
    if at.get("stuck"):
        return f"{views_words.STUCK}."
    if at.get("item") is None:
        return f"{views_words.NOVA}." if at.get("who") else ""
    said = views_words.Holding(hub).said(at["run"], at["item"])
    if said == views_words.STUCK:
        return f"{said}."
    return said + (f": {at['title']}" if at["title"] else "") + (f", due {at['due']}" if at["due"] else "") + "."


def _sections(hub, member, ref: str, rec: dict, room: list) -> list[dict]:
    name = _called(hub, rec)
    if not with_us(rec):
        return [{"title": name, "rows": [{"ref": ref, "text": "The submission", "detail": f"{_over_words(rec)} Nothing is open."}]}]
    got = look(hub, member, ref, rec, room)
    at = got["at"]
    first = {"ref": ref, "text": "The submission", "detail": _has(hub, at),
             "tags": [t for t in ({"text": at["label"], "tone": "active"} if at.get("label") else None, {"text": "Late", "tone": "attention"} if at.get("late") else None) if t]}
    rows, docs = _document_rows(got), got["documents"]
    rest = len(docs) - len(rows)
    out = [{"title": name, "rows": [first, *facts(hub, member, ref, rec, got)]}]
    if docs:
        said = f"{_some(rest, 'document')} {'has' if rest == 1 else 'have'} nothing open and {'is' if rest == 1 else 'are'} not listed." if rest and rows else "No document has anything open." if not rows else ""
        out.append({"title": f"{(rec.get('meta') or {}).get('key') or 'Its'} documents, and who must answer", "lines": [said], "rows": rows})
    return out


def _one(hub, member, asked: str) -> tuple[str, dict]:
    """The submission ``asked`` names (its key, or its reference), as ``member`` may read it. One that is not there and one they may not read are told apart by nothing."""
    ref = asked if asked.startswith(f"{TYPE}/") else (hub.find_key(member, asked) or {}).get("ref") or ""
    rec = hub.records.read(*ref.split("/", 1)) if ref.startswith(f"{TYPE}/") else None
    if rec is None or not _dms(hub).folders.may_read_record(hub, member, ref, rec):
        raise NotFound("there is no such submission")
    return ref, hub.redact(member, rec)


def show(hub, member, query: dict) -> dict:
    """The page: the submission ``of`` names, or each one that is not yet with the agency, the nearest closing date first (one with none last)."""
    asked, room = str((query or {}).get("of") or "").strip(), [COUNTED]
    if asked:
        ref, rec = _one(hub, member, asked)
        return {"lines": [ONLY], "sections": _sections(hub, member, ref, rec, room)}
    mine = [r for r in hub.reachable(hub.search_records(member, TYPE, limit=None)) if with_us(r)]
    mine.sort(key=lambda r: (_day(r.get("close_date")) or date.max, str(r.get("topic_number") or ""), r["id"]))
    if not mine:
        return {"lines": ["No submission is being worked on."]}
    more = len(mine) - SHOWN
    return {"lines": [ONLY, f"The {SHOWN} that close first are here: {more} more {'says' if more == 1 else 'say'} what is open on {'its' if more == 1 else 'their'} own page." if more > 0 else ""],
            "sections": [s for r in mine[:SHOWN] for s in _sections(hub, member, f"{TYPE}/{r['id']}", r, room)]}


def may(hub, member) -> bool:
    return member.get("kind") == "person" and hub.may_read(member, TYPE)


def act(hub, member, verb: str, fields: dict) -> str:
    raise Invalid("this page only shows what is open: nothing is changed here")


PANELS = {PAGE: {"of": TYPE, "show": panel}}
PAGES = {PAGE: {"title": "What is still open in each submission", "show": show, "act": act, "exists": lambda hub: hub.record_type(TYPE) is not None,
                "may": may, "list_of": TYPE}}
