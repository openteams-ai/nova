MARK = "{REQUIRES INPUT}"


def documents(ref, nova):
    """The submission's documents. (One that fewer may see than the submission is not left out here: Nova refuses what an action that was
    given it would write, so nothing of it is said, and nothing is.)"""
    found = nova.records.find("Document", where={"owned_by": ref}, limit=200, whole=True)
    if found is None:
        raise ValueError("Nothing was done: more than 200 documents would have to be looked through. Ask whoever keeps these records.")
    return sorted(found, key=lambda d: (len(d["key"] or ""), d["key"] or "", d["ref"]))


def run(input, nova):
    ref = input["record"]["ref"]
    drafts = [d for d in documents(ref, nova) if not d["fields"].get("left_blank") and d["state"] == "drafting"]
    every = [(d, nova.fields(d["ref"], "file") or []) for d in drafts]
    analyst = any(f["state"] in ("empty", "guidance") and f["by"] != "person" for _, fields in every for f in fields)
    theirs = [(d, f) for d, fields in every for f in fields if f["by"] == "person" and f["state"] != "filled"]
    left = 0 if analyst else len(theirs)
    to_mark = [] if analyst else list(dict.fromkeys(d["ref"] for d, f in theirs if f["state"] != "marked"))
    return {"output": {"documents": to_mark, "count": len(to_mark), "notes": [], "left": left,
                       "summary": f"{left} field(s) are for a person to answer, marked {MARK} in red." if left else "Every part is filled."}}
