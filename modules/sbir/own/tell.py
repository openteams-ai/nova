def run(input, nova):
    answer = " ".join(str(input["params"].get("answer") or "").split())
    reason = "" if answer else " ".join(str(input["params"].get("reason") or input["record"]["fields"].get("withdrawn_reason") or "").split())
    said = f": {answer}" if answer else f" was withdrawn: {reason}" if reason else " was withdrawn"
    said = said if len(said) <= 160 else said[:159].rstrip() + "…"
    ref = input["record"]["ref"]
    words = [{"key": ref}, " “", {"title": ref}, "”", said]
    groups = ("sbir-lead", "sbir-manager") if input["params"].get("managers") else ("sbir-lead",)
    return {"notices": [{"to": {"group": group}, "ref": ref, "text": words} for group in groups],
            "output": {"summary": "Told the lead and managers." if len(groups) > 1 else "Told the lead."}}
