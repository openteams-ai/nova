import json
import re

MAX_AREAS = 12                   # the dossier step's in_parts.max
AREA_ID = re.compile(r"[a-z][a-z0-9-]{0,39}")


def one(value):
    return " ".join(str(value or "").split())


def areas_problem(raw):
    """Why the organization's research areas cannot be used, in words; "" when they can; None when it keeps none."""
    if isinstance(raw, str) and raw.strip():
        try:
            raw = json.loads(raw)
        except ValueError:
            return f"The SBIR settings: the research areas are a list of at most {MAX_AREAS}."
    if not raw:
        return None
    if not isinstance(raw, list) or len(raw) > MAX_AREAS:
        return f"The SBIR settings: the research areas are a list of at most {MAX_AREAS}."
    seen = set()
    for n, a in enumerate(raw, 1):
        a = a if isinstance(a, dict) else {}
        ident, name = str(a.get("id") or ""), one(a.get("name"))
        questions, words = a.get("questions"), a.get("words") or []
        if not AREA_ID.fullmatch(ident) or ident in seen or not name or name.casefold() in seen:
            return f"The SBIR settings: research area {n} needs an id of its own (small letters, digits and hyphens) and a name of its own."
        if not isinstance(questions, list) or not questions or not isinstance(words, list) or not all(isinstance(x, str) for x in [*questions, *words]):
            return f"The SBIR settings: the research area {name} needs a list of questions to start from."
        seen |= {ident, name.casefold()}
    return ""


def why_not(input, nova):
    why = areas_problem(((input.get("organization") or {}).get("sbir") or {}).get("research_areas"))
    if why is None:
        return "the organization keeps no research areas in its SBIR settings."
    if why:
        return why
    here = nova.agent_for("dossier")
    if not here["web"]:
        return "this server lets no agent read the web."
    if not here["agent"]:
        return "no agent here can do it (it needs an active agent in the SBIR analyst group, with the deep research skill)."
    if not here["search"]:
        return "web search is not set up."
    return ""


def note(input, said):
    """The line on the submission, by its lead; with no lead the field alone says it."""
    return {"comment": said} if (input.get("params") or {}).get("by") else {}


def run(input, nova):
    if input["record"]["fields"].get("dossier"):
        return {"output": {"research": False, "summary": "The submission has its deep research already."}}
    why = why_not(input, nova)
    if not why:
        return {"output": {"research": True, "summary": "The submission is researched before it is filled."}}
    said = f"No deep research was made: {why}"
    return {"set": {"dossier_note": said}, **note(input, said), "output": {"research": False, "summary": said}}
