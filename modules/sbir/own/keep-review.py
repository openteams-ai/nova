import datetime
import json
import re

# The parts of each topic's assessment, as own/write-draft writes them into the draft review.
NOTES = {"asks": "What the topic asks for", "matches": "Past work that matches", "angle": "The angle the company could take",
         "missing": "What is missing", "rules_out": "What could rule the company out", "award": "The award and the time left",
         "fit": "Fit", "recommend": "Recommended", "reason": "Why"}
ROW_NOTES = ("asks", "matches", "angle", "missing", "rules_out", "award")
MAX_ROW_PART = 8000
WHY = re.compile(r"^- \*\*(.+?)\*\* \((strong|possible|weak), (recommended|not recommended)\): (.*)$")
LINK = re.compile(r"\[\[([^\[\]\n|]{1,200})(?:\|([^\[\]\n]{1,200}))?\]\]")
DRAFTED_ON = re.compile(r"\bon (\d{4}-\d{2}-\d{2})\b")
CHECK_WORDS = "An agent wrote it after reading words written outside the organization: check what it says before you rely on it."


def one(value):
    return " ".join(str(value or "").split())


def row_ids(rows):
    """As own/write-draft names a row: its topic number, or SOLICITATION/TOPIC when another row of the batch has the same number."""
    numbers = [str(r.get("topic_number") or "").casefold() for r in rows]
    return [str(r.get("topic_number") or "") if numbers.count(str(r.get("topic_number") or "").casefold()) == 1
            else f"{r.get('solicitation_number') or ''}/{r.get('topic_number') or ''}" for r in rows]


def month_of(fields):
    """As own/write-draft writes the month."""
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


def readable(text):
    """A reason as plain words for a table cell, which shows no links."""
    return LINK.sub(lambda m: one(m.group(2)) or one(m.group(1)), str(text or ""))


def section_of(lines, ident):
    """The parts of the topic's section of the draft as written, or None where it has no section with every part."""
    found = None
    for n, line in enumerate(lines):
        if not line.startswith("### "):
            continue
        head = one(line[4:])
        if head.casefold() != ident.casefold() and not head.casefold().startswith(ident.casefold() + ": "):
            continue
        body = []
        for later in lines[n + 1:]:
            if later.startswith("#"):
                break
            body.append(later)
        parts, at = {}, None
        left = list(NOTES)
        for later in body:
            if left and later.strip() == f"**{NOTES[left[0]]}**":
                at = left.pop(0)
                parts[at] = []
            elif at:
                parts[at].append(later)
        if not left:
            found = {k: "\n".join(v).strip() for k, v in parts.items()}
    return found


def why_of(lines):
    """Each topic's fit, recommendation and reason, from the draft's own list of them."""
    starts = [n for n, line in enumerate(lines) if line.strip() == "## Why, topic by topic"]
    out = {}
    for line in lines[starts[-1] + 1:] if starts else []:
        if line.startswith("#"):
            break
        if m := WHY.match(line.strip()):
            out[m.group(1).casefold()] = {"fit": m.group(2), "pursue": m.group(3) == "recommended", "reason": readable(m.group(4))[:2000]}
    return out


def written(params):
    """The same, from the lines a person wrote (``TOPIC | fit | yes or no | reason``)."""
    out = {}
    for raw in params.get("assessments") or []:
        parts = [p.strip() for p in str(raw).split("|")]
        if len(parts) >= 4 and parts[1].casefold() in ("strong", "possible", "weak") and parts[2].casefold() in ("yes", "no", "true", "false"):
            out[parts[0].casefold()] = {"fit": parts[1].casefold(), "pursue": parts[2].casefold() in ("yes", "true"),
                                        "reason": readable(one(" | ".join(parts[3:])))[:2000]}
    return out


def run(input, nova):
    params, record = input["params"], input["record"]
    fields, ref, today = record["fields"], record["ref"], input["today"]
    rows = fields.get("topics") or []
    title = one(fields.get("title")) or "SBIR batch"
    if params.get("blank"):
        person = one(params.get("person")) or "The lead"
        body = (f"{person} dropped the analyst agent's review on {today}. The month's topics are in the table in this document." if rows
                else f"{person} dropped the analyst agent's review on {today}. There are no topics.")
        keeper = str(fields.get("keeper") or "").rpartition("/")[2]
        lead = next((m["name"] for m in nova.group("sbir-lead") if m["id"] == keeper), "")
        values = {"month": month_of(fields), "topic_count": str(int(fields.get("topic_count") or len(rows))),
                  "programs": programs_of(rows) or "None", "lead": lead}
        return {"output": {"title": title, "words": f"# {title}\n\n{body}", "values": json.dumps(values),
                           "places": json.dumps({"review": body}), "missing": False,
                           "note": f"Written by Nova on {today} when {person} dropped the analyst agent's review; the review is in this "
                                   "document's History.",
                           "summary": "Wrote the month's topics as the batch's Word document, in place of the review that was dropped."}}
    text = nova.text(ref, "file")
    lines = str(nova.text(ref, "draft_review") or "").split("\n")
    ids = row_ids(rows)
    why = why_of(lines) or written(params)
    sections = {ident.casefold(): got for ident in ids if (got := section_of(lines, ident))}
    filled = []
    for row, ident in zip(rows, ids):
        got = dict(why.get(ident.casefold()) or {})
        got.update({n: readable(sections[ident.casefold()][n])[:MAX_ROW_PART] for n in ROW_NOTES if ident.casefold() in sections})
        filled.append({**row, **got})
    found = DRAFTED_ON.search(str(text or "")[:600])
    agent, person = one(params.get("agent")) or "the analyst agent", one(params.get("person")) or "a person"
    outside = params.get("outside_kind") in ("web", "words")
    source = "the agencies' own words" + (" and from pages on the web" if params.get("outside_web") not in (None, "", "0") else "")
    note = [f"Drafted by {agent} on {found.group(1) if found else today} from {source}, and kept by {person} on {today}."]
    if outside:
        note.append(CHECK_WORDS)
    assessed = len(sections) or len(why)
    out = {"output": {"title": title, "note": "\n".join(note), "missing": text is None,
                      "summary": f"Kept the review: {assessed} topic(s) assessed, {sum(1 for n in why.values() if n['pursue'])} recommended."}}
    if text is None:
        # the draft's own write failed: none of the agent's words is written here, where nothing would hold or mark them
        out["output"]["words"] = (f"# {title}\n\nThe analyst agent's draft could not be written into this document when it was made, so its "
                                  "text is not here. The month's topics are in the table in this document.")
    if why or sections:
        out["set"] = {"topics": filled}
    return out
