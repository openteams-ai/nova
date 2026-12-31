import json
import re

BOTH = {"program": "SBIR and STTR", "phase": "Phase I and II"}


def words(text):
    return " ".join(str(text or "").split())


def asked_phase(said):
    """The phase a submission is made for, from how its topic names it (the module's ``solicitation.asked_phase``, held to it by a test)."""
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", words(said).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


PHASES = {"i": "I", "1": "I", "phase i": "I", "phase 1": "I", "ii": "II", "2": "II", "phase ii": "II", "phase 2": "II"}


def phase_of(value):
    """A profile row's phase (the module's ``solicitation.phase_of``)."""
    return PHASES.get(words(value).lower())


def norm(heading):
    s = str(heading or "").lower()
    s = re.sub(r"^\s*(?:(?:section|part)\s+)?(?:[ivxl]+|\d+(?:\.\d+)*|[a-z])[.)]\s+", "", s)   # "I. ", "3.1) ", "A. "
    s = re.sub(r"^\s*\d+(?:\.\d+)*\s+", "", s)
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s).split())


def heading_problems(profile, phase, headings):
    """The module's ``solicitation.heading_problems``, held to it by a test."""
    have = [norm(h) for h in headings or []]

    def at(wanted):
        return next((i for i, h in enumerate(have) if wanted and h and (wanted in h or h in wanted)), None)
    ph = asked_phase(phase)
    rows = sorted((r for r in (profile or {}).get("sections") or [] if phase_of(r.get("phase")) == ph), key=lambda r: r.get("order") or 0)
    problems, last, lastname = [], -1, ""
    for r in rows:
        name = r.get("heading") or ""
        i = at(norm(name))
        if i is None:
            problems.append(f"The solicitation asks for the section “{name}”, which the template does not have.")
        elif i < last:
            problems.append(f"The section “{name}” comes before “{lastname}” in the template, but the solicitation asks for it after.")
        else:
            last, lastname = i, name
    return problems


def in_it(value):
    return value.get("reference") if isinstance(value, dict) else value


class Refusal(Exception):
    """What a person can put right: nothing is written, and these words say what."""


def every(nova, kind, where=None):
    """All that match, or nothing done: a list that was cut would have the answer decide on part of them."""
    found = nova.records.find(kind, where=where, limit=200, whole=True)
    if found is None:
        raise Refusal(f"Nothing was done: more than 200 records of type {kind} would have to be looked through. Ask whoever keeps these records.")
    return found


def written(field, value):
    """``{field: the value as people type it}`` for a search, which takes a case as it is; None, so that all are asked for, where a
    search can't hold the value."""
    v = str(value or "").strip()
    if not v or len(v) > 200 or "," in v or ".." in v or v.startswith("!") or v.casefold() == "none":
        return None
    return {field: list(dict.fromkeys([v, v.upper(), v.lower()]))}


def run(input, nova):
    try:
        return answer(input, nova)
    except Refusal as why:
        return {"refuse": str(why)}


def answer(input, nova):
    fields = input["record"]["fields"]
    if input["params"].get("made"):
        number = words(fields.get("solicitation_number")).casefold()
        rows = [p for p in (every(nova, "SbirSolicitation", written("solicitation_number", fields.get("solicitation_number"))) if number else [])
                if number and words(p["fields"].get("solicitation_number")).casefold() == number and p["state"] == "in-force"]
        said = []
        if not rows:
            said.append("Nova: No solicitation record was in force for this topic's solicitation, so no limits or portal checklist apply.")
        else:
            profile = max(rows, key=lambda r: r["ref"])["fields"]
            if problems := heading_problems(profile, asked_phase(fields.get("phase")), input["params"].get("headings")):
                said.append("Nova: The template does not match the solicitation's sections. " + " ".join(problems))
        if problem := words(input["params"].get("problem")):
            said.append(f"Nova: {problem}")
        return {"comment": "\n\n".join(said) or None}

    agencies = {a["ref"]: a["fields"] for a in every(nova, "Agency")}

    def agency_named(said):
        want = words(said).casefold()
        return next((ref for ref, a in agencies.items() if want and want in {words(a.get(k)).casefold() for k in ("name", "identifier")}), None)

    agency = agency_named(fields.get("branch")) or agency_named(fields.get("agency"))
    phase = asked_phase(fields.get("phase"))
    who = words(agencies[agency].get("name")) if agency else words(fields.get("agency")) or "its agency"
    template, up, seen = in_it(input["params"].get("template")), agency, []
    if template:   # one the lead chose: any template that has a released revision
        chosen = nova.records.one(template)
        if chosen is None:
            raise Refusal("Choose the template to use.")
        if not (chosen["state"] == "released" or chosen["state"] != "withdrawn" and chosen["fields"].get("revision")):
            raise Refusal(f"{chosen['key']} ({words(chosen['fields'].get('title'))}) has no released revision. Choose a released template, "
                          "or release this one first.")
    while up and up not in seen and not template:
        seen.append(up)
        found = [t for t in every(nova, "SbirTemplate", {"phase": phase}) if in_it(t["fields"].get("agency")) == up and (t["state"] == "released" or t["state"] != "withdrawn" and t["fields"].get("revision"))]
        if len(found) > 1:
            names = " and ".join(f"{t['key']} ({words(t['fields'].get('title'))})" for t in found)
            raise Refusal(f"Not accepted, the batch is still open. Two released templates are for Phase {phase} of "
                             f"{words(agencies[up].get('name'))}: {names}. Withdraw one, then accept the batch.")
        template = found[0]["ref"] if found else None
        up = in_it(agencies.get(up, {}).get("part_of"))
    if not template:
        if input["params"].get("strict"):
            raise Refusal(f"No released Phase {phase} template for {who}. Release an SBIR template for its agency and phase, then check "
                             "again, or choose a released template.")
        return {"comment": f"Nova: No released Phase {phase} template for {who}. The submission waits in Template missing until one is released "
                           "in the SBIR Templates space, or its lead chooses a released template.",
                "output": {"found": False, "template": ""}}

    title, number = words(fields.get("title")), words(fields.get("topic_number"))
    if number and title.startswith(number):
        title = title[len(number):].strip()
    program = words(fields.get("program"))
    program = BOTH["program"] if program.casefold() == "both" else program
    sme = fields.get("sme") or fields.get("keeper") or ""
    name = next((m["name"] for m in nova.group("sbir-sme") if m["id"] == sme), sme)
    values = {"topic_number": number, "topic_title": title, "agency": fields.get("agency"), "solicitation_number": fields.get("solicitation_number"),
              "program_phase": f"{program} {'Phase ' + phase if fields.get('phase') else ''}", "close_date": fields.get("close_date"), "sme": name}
    batch = in_it(fields.get("batch"))
    key = (nova.records.one(batch) or {}).get("key") if batch else ""
    return {"output": {"found": True, "template": template, "batch_key": key or "",
                       "values": json.dumps({k: words(v) for k, v in values.items() if words(v)})}}
