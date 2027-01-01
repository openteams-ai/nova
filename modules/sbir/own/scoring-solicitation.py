import json
import re

# what the module's provider sbir-scoring-documents gives of the solicitation (scores.rules_of), with own/start-scoring's reading of the profile:
# an own action has no imports, so the reading is written twice and held by a test (tests/test_sbir_changes_own.py)
RULES_CAP = 38000
NONE = "No approved profile of the solicitation is open to you, so what it asks for beyond the topic is not known."


def asked_phase(said):
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", " ".join(str(said or "").split()).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


def phase_of(value):
    return {"phase i": "I", "i": "I", "1": "I", "phase 1": "I", "phase ii": "II", "ii": "II", "2": "II", "phase 2": "II"}.get(
        " ".join(str(value if value is not None else "").lower().split()))


def profile_for(nova, number):
    """The solicitation's profile in force that whoever does the step may read, or None. (One that not everybody who reads the work may open
    is closed to an agent by Nova itself.)"""
    want = str(number or "").strip().casefold()
    if not want:
        return None
    where = None if len(want) > 200 or "," in want or ".." in want or want.startswith("!") or want == "none" else {
        "solicitation_number": list(dict.fromkeys([str(number).strip(), str(number).strip().upper(), want]))}
    found = nova.records.find("SbirSolicitation", where=where, limit=200, whole=True)
    if found is None:
        raise ValueError("more than 200 solicitation records would have to be looked through")
    rows = [r for r in found if r["state"] == "in-force" and str(r["fields"].get("solicitation_number") or "").strip().casefold() == want]
    return max(rows, key=lambda r: r["ref"])["fields"] if rows else None


def rules_of(profile, phase):
    if not profile:
        return NONE
    same = lambda table: [{k: v for k, v in r.items() if k != "phase" and v not in (None, "")} for r in profile.get(table) or []   # noqa: E731
                          if phase_of(r.get("phase")) == asked_phase(phase)]
    asked = {**{k: profile[k] for k in ("title", "max_proposals", "font", "font_size", "font_size_max", "margins_in", "header") if profile.get(k)},
             **{t: rows for t in ("sections", "page_limits", "portal_parts", "options") if (rows := same(t))}}
    text = json.dumps(asked, ensure_ascii=False, indent=1, default=str)
    if len(text) <= RULES_CAP:
        return text
    return f"{text[:RULES_CAP]}\n(cut: only the first part of what the solicitation asks for is here; it is {len(text)} characters long)"


def run(input, nova):
    fields = input["record"]["fields"]
    rounds = (fields.get("assessment") or {}).get("rounds") or []
    open_now = rounds and not rounds[-1].get("closed")
    if not open_now or not any(c.get("score") is None for c in rounds[-1].get("criteria") or []):
        return {"sections": []}   # the checks are told what to hold the documents to in what they ask
    return {"sections": [{"title": "What the solicitation asks for, from its profile",
                           "text": rules_of(profile_for(nova, fields.get("solicitation_number")), fields.get("phase"))}]}
