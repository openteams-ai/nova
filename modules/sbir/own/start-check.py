def run(input):
    """The batch's start guard: only a settings problem refuses a start."""
    raw = input["organization"].get("sbir") or {}
    try:
        most = int(30 if raw.get("max_topics") is None else raw.get("max_topics"))
    except (TypeError, ValueError):
        return {"ok": False, "message": "The SBIR settings: the most topics is a whole number, from 1"}
    if not 1 <= most <= 200:
        return {"ok": False, "message": "The SBIR settings: the most topics is a whole number from 1 to 200"}
    return {"ok": True}
