import json

GROUP = "sbir-researcher"
MOST = 20   # the research step's in_parts.max


def cut(value, most):
    return " ".join(str(value or "").split())[:most]


def published(nova, ref):
    """What names each topic whose published text the batch holds: (its solicitation's number, its own)."""
    kept = nova.file(ref, "snapshot")
    if not kept:
        return set()
    try:
        data = json.loads(bytes(kept["bytes"]).decode("utf-8"))
        return {(cut(s.get("solicitation_number"), 80), cut(t.get("topic_number"), 60))
                for s in data for t in s.get("solicitation_topics") or []}
    except (ValueError, AttributeError, TypeError):
        return set()


def run(input, nova):
    ref = input["record"]["ref"]
    held = published(nova, ref)
    n = sum(1 for row in input["record"]["fields"].get("topics") or []
            if row.get("fit") in ("strong", "possible")
            and (str(row.get("solicitation_number") or ""), str(row.get("topic_number") or "")) in held)
    why = ""
    if not n:
        why = "the review rated no topic strong or possible"
    elif not any(m["kind"] == "agent" for m in nova.group(GROUP)):
        why = "the organization has no active agent in the SBIR researcher group"
    else:
        able = nova.agent_for("research")
        if not able["web"]:
            why = "this server lets no agent read the web"
        elif able["agent"] and not able["search"]:
            why = "no web search is set up on this server"
    if why:
        said = f"No topic was researched on the web: {why}."
        return {"comments": [{"ref": ref, "body": said}], "output": {"topics": 0, "summary": said}}
    n = min(n, MOST)
    return {"output": {"topics": n, "summary": f"{n} topic{'' if n == 1 else 's'} to research on the web."}}
