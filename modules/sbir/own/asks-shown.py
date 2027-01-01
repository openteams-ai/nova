import re

# what Nova itself writes into a submission's documents as it makes them: a document holding only these is one nobody has written in
MADE_WITH = {"topic_number", "topic_title", "agency", "solicitation_number", "program_phase", "close_date", "sme", "proposal_key"}
PHASES = {"1": "I", "i": "I", "phase i": "I", "phase 1": "I", "2": "II", "ii": "II", "phase ii": "II", "phase 2": "II"}


def phase_of(value):
    return PHASES.get(" ".join(str(value if value is not None else "").lower().split()))


def asked_phase(said):
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", " ".join(str(said or "").split()).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


def one(*parts):
    return " ".join(" ".join(str(p) for p in parts if p not in (None, "")).split())[:600]


def chunk(ref, nova):
    """The first draft document of the submission that has a field an agent is still to fill, and whether nobody has written in it."""
    found = nova.records.find("Document", {"owned_by": ref}, limit=200, whole=True) or []
    for d in sorted(found, key=lambda d: (len(d["key"] or ""), d["key"] or "", d["ref"])):
        if d["fields"].get("left_blank") or d["state"] != "draft":
            continue
        fields = nova.fields(d["ref"], "file") or []
        if any(x["state"] in ("empty", "guidance") and x["by"] != "person" for x in fields):
            return d, not any(x["state"] == "filled" and x["key"] not in MADE_WITH for x in fields)
    return None, False


def say(words):
    return {"sections": [{"title": "about", "text": words}]}


def run(input, nova):
    record = input["record"]
    doc, untouched = chunk(record["ref"], nova)
    if not doc or not untouched or not str(doc["fields"].get("needed_when") or "").strip():
        return {"sections": []}
    number = str(record["fields"].get("solicitation_number") or "").strip().casefold()
    try:
        rows = nova.records.find("SbirSolicitation", {"status": "in-force"}, limit=200, whole=True)
    except Exception:
        rows = []
    if rows is None:
        return say("More than 200 solicitation profiles are in force, so none is said here.")
    rows = [r for r in rows if str(r["fields"].get("solicitation_number") or "").strip().casefold() == number]
    if not rows:
        return say("No profile of this solicitation is in force, so nothing here says what it asks for.")
    profile = max(rows, key=lambda r: r["ref"].split("/", 1)[1])["fields"]
    phase = asked_phase(record["fields"].get("phase"))

    def of(table):
        got = [r for r in profile.get(table) or [] if phase_of(r.get("phase")) == phase]
        return sorted(got, key=lambda r: r.get("order") or 0) if table == "sections" else got

    lists = {"sections": [one(f"{r.get('heading')}:", r.get("guidance")) for r in of("sections")],
             "portal": [one(f"{r.get('name')}:", r.get("what")) for r in of("portal_parts")],
             "options": [one(r.get("months") and f"{r['months']} months:", r.get("what")) for r in of("options")],
             "page_limits": [one(f"{r.get('document')}:", f"at most {r.get('max_pages')} pages") for r in of("page_limits")]}
    about = "What the solicitation asks for, as its approved profile says. A document it does not name may still be needed."
    sections = [{"title": "about", "text": about}] + [{"title": n, "text": "\n".join(v)[:40000]} for n, v in lists.items() if v]
    return {"sections": sections}
