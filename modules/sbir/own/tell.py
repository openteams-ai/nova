def run(input, nova):
    reason = " ".join(str(input["params"].get("reason") or input["record"]["fields"].get("withdrawn_reason") or "").split())
    said = f" was withdrawn: {reason}" if reason else " was withdrawn"
    said = said if len(said) <= 160 else said[:159].rstrip() + "…"
    ref = input["record"]["ref"]
    words = [{"key": ref}, " “", {"title": ref}, "”", said]
    return {"notices": [{"to": {"group": group}, "ref": ref, "text": words} for group in ("sbir-lead", "sbir-manager")],
            "output": {"summary": "Told the lead and managers."}}
