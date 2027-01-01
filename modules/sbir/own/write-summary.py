import datetime
import json

CAP = 300   # characters of a person's own note or reason quoted in the summary
HEADING = "Monthly summary"


def one(value):
    return " ".join(str(value or "").split())


def quoted(text):
    s = one(text)
    s = s if len(s) <= CAP else s[:CAP - 1].rstrip() + "…"
    return s.rstrip(".")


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


def review_sentence(rows, params, count):
    """What the lead did with the analyst's review, from their last answer on it; nothing where it was never read."""
    again = params.get("again_outcome") or params.get("again_by")
    name = "again" if again else "look"
    outcome, by, comment = (one(params.get(f"{name}_{x}")) for x in ("outcome", "by", "comment"))
    if not (outcome or by):
        return ""
    who, note = by or "The lead", quoted(comment)
    assessed = [r for r in rows if r.get("fit")]
    kept = outcome.startswith("keep") if outcome else bool(assessed)
    if not kept:
        return f"{who} dropped the analyst's review and went on with the topics alone" + (f", noting: “{note}”" if note else "") + "."
    head = (f"The analyst recommended {sum(1 for r in assessed if r.get('pursue') is True)} of the {len(assessed)} topics it assessed" if assessed
            else f"The analyst reviewed the {count} new topics")
    return f"{head}, and {who} kept the review" + (f", noting: “{note}”" if note else "") + "."


def assigned(nova, batch, names):
    """``KEY (topic number) to Name`` for each submission of the batch, in the order of their keys, but those fewer may see than the batch."""
    found = nova.records.find("SbirPackage", {"batch": batch}, limit=200, whole=True)
    if found is None:
        return None
    out = []
    for p in found:
        key, f = p["key"] or p["ref"].split("/")[1], p["fields"]
        number, sme = one(f.get("topic_number"))[:60], str(f.get("sme") or "").rpartition("/")[2]
        out.append((len(key), key, key + (f" ({number})" if number else "") + (f" to {names.get(sme, sme)}" if sme else "")))
    return [text for _, _, text in sorted(out)]


def sentences(fields, params, count, nova, ref, names):
    how, who, reason = params.get("how") or "accepted", one(params.get("by")) or "The lead", quoted(params.get("reason"))
    if how == "nothing" or (how == "closed" and not reason and not count):
        when = "since the month's batch before this one" if fields.get("run") else "this month"
        return f"No new topics were found {when}, so there was nothing to review or assign."
    if how == "closed":
        return (f"The month's topics could not be read from SBIR.gov. {who} closed the batch without topics"
                + (f": {reason}." if reason else "."))
    review = review_sentence(fields.get("topics") or [], params, count)
    if how == "rejected":
        why = f" the lead gave this reason: “{reason}”" if reason else ""
        last = (f"{who} rejected the whole batch, so no topic became a submission;{why}." if why
                else f"{who} rejected the whole batch, so no topic became a submission.")
        return " ".join(s for s in (review, last) if s)
    made = assigned(nova, ref, names)
    if made is None:
        last = f"{who} accepted the batch and assigned more than 200 topics."
    elif not made:
        last = f"{who} accepted the batch, but no topic was assigned."
    else:
        last = f"{who} accepted the batch and assigned {len(made)} topic{'' if len(made) == 1 else 's'}: " + "; ".join(made) + "."
    return " ".join(s for s in (review, last) if s)


def run(input, nova):
    params, record = input["params"], input["record"]
    fields, ref = record["fields"], record["ref"]
    if one(fields.get("programs")):   # the summary alone writes it: a step tried again
        return {"output": {"mode": "done", "summary": "The month's summary is already in the batch's Word document."}}
    rows, count = fields.get("topics") or [], int(fields.get("topic_count") or 0)
    title = one(fields.get("title")) or "SBIR batch"
    names = {m["id"]: m["name"] for group in ("sbir-lead", "sbir-sme") for m in nova.group(group)}
    keeper = str(fields.get("keeper") or "").rpartition("/")[2]
    programs = programs_of(rows) or "None"
    values = {"month": month_of(fields) or "Not known", "topic_count": str(count), "programs": programs,
              "summary": sentences(fields, params, count, nova, ref, names), "date": input["today"], "lead": names.get(keeper, keeper)}
    section = (f"- Month: {values['month']}\n- New topics: {values['topic_count']}\n- Programs: {programs}\n\n{values['summary']}")
    out = {"title": title, "programs": programs[:120], "heading": HEADING, "values": json.dumps(values),
           "summary": f"Wrote the month's summary into the batch's Word document: {count} new topics, programs {programs}."}
    held = nova.fields(ref, "file")
    if held is None and nova.text(ref, "file") is None:
        body = (f"No topics were reviewed {'in this batch' if fields.get('run') else 'this month'}." if not count
                else "No review of the month's topics is kept in this document.")
        out.update(mode="anew", words=f"# {title}\n\n# {HEADING}\n\n{section}", places=json.dumps({"review": body}),
                   note=f"Written by Nova on {input['today']} when the batch closed.")
    elif any(f["key"] == "summary" for f in held or []):
        out.update(mode="fill")
    else:
        out.update(mode="after-note", words=section)
    return {"output": out}
