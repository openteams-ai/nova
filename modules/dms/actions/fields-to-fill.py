HOW = {"empty": "empty", "guidance": "still shows the template's guidance", "marked": "marked {REQUIRES INPUT}"}
NOTE = "Fill them in with Fill in its fields, where it is offered, or write in the document itself (Edit)."


def run(input, nova):
    record = input["record"]
    if not record or not record["at_start"] or record["fields"].get("template") or record["fields"].get("left_blank"):
        return {"rows": []}
    rows = [{"field": f"{f['title']} ({HOW[f['state']]})"} for f in nova.fields(record["ref"], "file") or [] if f["state"] != "filled"]
    return {"rows": rows, "notes": [NOTE] if rows else []}
