import datetime
import json
import re

# The parts of each topic's assessment, in the order the document writes them (the review step's in_parts.notes).
NOTES = {"asks": "What the topic asks for", "matches": "Past work that matches", "angle": "The angle the company could take",
         "missing": "What is missing", "rules_out": "What could rule the company out", "award": "The award and the time left",
         "fit": "Fit", "recommend": "Recommended", "reason": "Why"}
HEAD = re.compile(r"^[ \t]*#+[ \t]*", re.M)
REDO = "redo: "   # the redraft's sections of the scratchpad
DOC_LINK = re.compile(r"\[\[([^\[\]\n|]{1,200})(?:\|([^\[\]\n]{1,200}))?\]\]")
NO_DOCUMENT = "(a document could not be confirmed)"


def confirmed(sections, nova):
    """The sections with each ``[[...]]`` that names no document the analyst was shown a passage of replaced by words that say so: a review
    holds no key a model made up."""
    if not any("[[" in words for sec in sections for words in sec["parts"].values()):
        return sections
    shown = {k.casefold() for work in ("review", "redo") for k in nova.shown(work)["keys"]}
    kept = lambda m: m.group(0) if " ".join(m.group(1).split()).casefold() in shown else NO_DOCUMENT
    return [{**sec, "parts": {n: DOC_LINK.sub(kept, words) for n, words in sec["parts"].items()}} for sec in sections]


def one(value):
    return " ".join(str(value or "").split())


def first_word(text, choices):
    m = re.match(r"[^a-z]*([a-z]+)", str(text or "").casefold())
    return m.group(1) if m and m.group(1) in choices else None


def row_ids(rows):
    """Its topic number, or SOLICITATION/TOPIC when another row of the batch has the same number."""
    numbers = [str(r.get("topic_number") or "").casefold() for r in rows]
    return [str(r.get("topic_number") or "") if numbers.count(str(r.get("topic_number") or "").casefold()) == 1
            else f"{r.get('solicitation_number') or ''}/{r.get('topic_number') or ''}" for r in rows]


def sections_of(kept, rows, ids):
    """What the agent kept for each topic whose section holds every part, in the batch's order."""
    try:
        data = json.loads(kept or "[]")
    except ValueError:
        return []
    held = {one(s.get("section")).removeprefix(REDO).casefold(): s.get("parts") or {} for s in data}
    out = []
    for ident, row in zip(ids, rows):
        parts = held.get(one(ident).casefold()) or {}
        if all(str(parts.get(n) or "").strip() for n in NOTES):
            out.append({"topic": ident, "title": one(row.get("title")), "parts": {n: HEAD.sub("", str(parts[n])).strip() for n in NOTES}})
    return out


def notes_of(sections, assessments):
    """Each topic's fit, recommendation and reason: from what the agent kept, or from the lines a person wrote
    (``TOPIC | fit | yes or no | reason``)."""
    out = []
    if sections:
        for sec in sections:
            fit = first_word(sec["parts"]["fit"], ("strong", "possible", "weak"))
            pursue = first_word(sec["parts"]["recommend"], ("yes", "no"))
            if fit and pursue:
                out.append({"topic": sec["topic"], "fit": fit, "pursue": pursue == "yes", "reason": one(sec["parts"]["reason"])})
        return out
    for raw in assessments or []:
        parts = [p.strip() for p in str(raw).split("|")]
        if len(parts) >= 4 and parts[1].casefold() in ("strong", "possible", "weak") and parts[2].casefold() in ("yes", "no", "true", "false"):
            out.append({"topic": parts[0], "fit": parts[1].casefold(), "pursue": parts[2].casefold() in ("yes", "true"),
                        "reason": one(" | ".join(parts[3:]))})
    return out


def review(params, sections, notes, ids):
    headline = one(params.get("title"))
    text = (f"**{headline}**\n\n" if headline else "") + str(params.get("body") or "").strip()
    if sections:
        text += "\n\n## Topics\n\n" + "\n\n".join(
            f"### {sec['topic']}" + (f": {sec['title']}" if sec["title"] else "")
            + "".join(f"\n\n**{NOTES[n]}**\n\n{sec['parts'][n]}" for n in NOTES) for sec in sections)
    if notes:
        text += "\n\n## Why, topic by topic\n\n" + "\n".join(
            f"- **{n['topic']}** ({n['fit']}, {'recommended' if n['pursue'] else 'not recommended'}): {n['reason']}" for n in notes)
    assessed = {n["topic"].casefold() for n in notes} | {sec["topic"].casefold() for sec in sections}
    missed = [i for i in ids if i.casefold() not in assessed]
    if missed and (notes or sections):
        text += ("\n\n## Not assessed\n\nThe analyst did not assess these topics (it could not finish them, or the month held more than it works through "
                 "in one review): " + ", ".join(missed) + ". Read them yourself before you decide.")
    gaps = str(params.get("gaps") or "").strip()
    return text + (f"\n\n## What it could not establish\n\n{gaps}" if gaps else "")


def month_of(fields):
    """``2026-12`` as ``December 2026``, with the batch's run after it when it has one."""
    year, _, month = str(fields.get("period") or "").partition("-")
    if not (year.isdigit() and month.isdigit() and 1 <= int(month) <= 12):
        return one(fields.get("title"))
    words, run_number = datetime.date(int(year), int(month), 1).strftime("%B %Y"), int(fields.get("run") or 0)
    return f"{words}-{run_number}" if run_number else words


def programs_of(rows):
    seen = {}
    for row in rows:
        said = one(row.get("program"))
        said = "SBIR and STTR" if said.casefold() == "both" else said
        for program in said.split(" and "):
            if program:
                seen.setdefault(program.casefold(), program)
    return ", ".join(seen.values())


def run(input, nova):
    params, fields = input["params"], input["record"]["fields"]
    if not str(params.get("body") or "").strip():
        raise ValueError("the analyst's draft has no text to write")
    rows = fields.get("topics") or []
    ids = row_ids(rows)
    sections = confirmed(sections_of(params.get("kept"), rows, ids), nova)    # what the agent noted is written also when a person finished its work
    notes = notes_of(sections, params.get("assessments"))
    text = review(params, sections, notes, ids)
    title = one(fields.get("title")) or "SBIR batch"
    keeper = str(fields.get("keeper") or "").rpartition("/")[2]
    lead = next((m["name"] for m in nova.group("sbir-lead") if m["id"] == keeper), "")
    values = {"month": month_of(fields), "topic_count": str(int(fields.get("topic_count") or len(rows))),
              "programs": programs_of(rows) or "None", "lead": lead}
    return {"output": {"title": title, "words": f"# {title}\n\n{text}", "values": json.dumps(values),
                       "places": json.dumps({"review": text})}}
