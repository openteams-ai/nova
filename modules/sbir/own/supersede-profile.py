def words(text):
    return str(text or "").strip().casefold()


def written(field, value):
    """``{field: the value as people type it}`` for a search, which takes a case as it is; None, so that all are asked for, where a
    search can't hold the value."""
    v = str(value or "").strip()
    if not v or len(v) > 200 or "," in v or ".." in v or v.startswith("!") or v.casefold() == "none":
        return None
    return {field: list(dict.fromkeys([v, v.upper(), v.lower()]))}


def run(input, nova):
    ref, key = input["record"]["ref"], input["record"]["key"]
    number = input["record"]["fields"].get("solicitation_number")
    found = nova.records.find("SbirSolicitation", where={**(written("solicitation_number", number) or {}), "status": "in-force"}, limit=200, whole=True)
    if found is None:
        raise ValueError("Nothing was superseded: more than 200 solicitation profiles in force would have to be looked through.")
    older = [p for p in found if p["ref"] != ref and words(p["fields"].get("solicitation_number")) == words(number)]
    new = "a newer profile" if older and nova.limited(ref) else key or ref
    said = ", ".join(p["key"] or p["ref"] for p in older)
    return {"comments": [{"ref": p["ref"], "body": f"Superseded by {new}."} for p in older],
            "output": {"older": [p["ref"] for p in older], "summary": f"Superseded {said}." if older else "No older profile was in force."}}
