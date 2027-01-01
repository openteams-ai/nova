MOST = 199
LONG = 2000
NOTE = "- as it was, + as it is now."
CUT = "The difference is longer than is shown here."


def run(input, nova):
    record = input["record"]
    lines = str((record["fields"].get("diff") if record else "") or "").splitlines()
    notes = []
    if lines[:2] == ["--- before", "+++ after"]:   # (the headings of a diff file are for programs)
        lines = ["..." if line.startswith("@@") else line for line in lines[3:]]
        notes = [NOTE]
    if len(lines) > MOST:
        notes.append(CUT)
    return {"rows": [{"line": line[:LONG]} for line in lines[:MOST]], "notes": notes}
