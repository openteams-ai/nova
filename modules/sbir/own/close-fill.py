CLOSING = "Filling is done"
# the comments that say why a field is left for a person: how each begins, and the words that count them
WHY_LEFT = (("Information missing:", "question with information missing", "questions with information missing"),
            ("Decision needed:", "decision needed", "decisions needed"),
            ("The answer given does not fit this field:", "answer that did not fit", "answers that did not fit"),
            ("Left empty, and no reason was given.", "with no reason given", "with no reason given"))


def counted(n, one, many):
    return f"{n} {one if n == 1 else many}"


def documents(ref, nova):
    """The submission's documents. (One that fewer may see than the submission is not left out here: Nova refuses what an action that was
    given it would write, so nothing of it is said, and nothing is.)"""
    found = nova.records.find("Document", where={"owned_by": ref}, limit=200, whole=True)
    if found is None:
        raise ValueError("Nothing was done: more than 200 documents would have to be looked through. Ask whoever keeps these records.")
    return sorted(found, key=lambda d: (len(d["key"] or ""), d["key"] or "", d["ref"]))


def closing(ref, nova):
    lines, fields_in_all = [], 0
    for d in documents(ref, nova):
        key = d["key"] or d["ref"]
        if d["fields"].get("left_blank"):
            fields_in_all += 1   # its fields are there, and not asked for
            why = " ".join(str(d["fields"].get("blank_because") or "").split()).rstrip(".")
            lines.append(f"{key}: intentionally left blank ({why}).")
            continue
        fields = nova.fields(d["ref"], "file")
        if fields is None:
            continue
        fields_in_all += len(fields)
        left = [f for f in fields if f["state"] != "filled"]
        said = [line for c in nova.comments(d["ref"], "file") or [] if not c["resolved"] for line in str(c.get("text") or "").split("\n")]
        check = sum(1 for t in said if t.startswith("Please check:"))
        parts = []
        if left:
            theirs = sum(1 for f in left if f["by"] == "person")
            why = [f"{theirs} the template says a person answers"] if theirs else []
            why += [counted(n, one, many) for lead, one, many in WHY_LEFT if (n := sum(1 for t in said if t.startswith(lead)))]
            parts.append(counted(len(left), "field", "fields") + " left for a person" + (f" ({', '.join(why)})" if why else ""))
        if check:
            parts.append(f"{check} to check")
        if parts:
            lines.append(f"{key}: {', '.join(parts)}.")
    if not fields_in_all:
        return ""
    return f"{CLOSING}. {' '.join(lines)}" if lines else f"{CLOSING}: every field is filled, and there is nothing to check."


def run(input, nova):
    by = (input.get("params") or {}).get("by")
    words = "" if nova.kept() else closing(input["record"]["ref"], nova)
    if not words or not by:
        return {"output": {"summary": "Nothing more is said."}}
    nova.keep(True)
    return {"comment": words if len(words) <= 5000 else words[:4999] + "\u2026",
            "output": {"summary": "A count of what is left is a comment on the submission."}}
