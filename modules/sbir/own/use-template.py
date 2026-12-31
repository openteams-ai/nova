import json
import re

BOTH = {"program": "SBIR and STTR", "phase": "Phase I and II"}


def words(text):
    return " ".join(str(text or "").split())


def asked_phase(said):
    """The phase a submission is made for, from how its topic names it (the module's ``solicitation.asked_phase``, held to it by a test)."""
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", words(said).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


def in_it(value):
    return value.get("reference") if isinstance(value, dict) else value


def run(input, nova):
    fields = input["record"]["fields"]
    if input["params"].get("made"):
        number = words(fields.get("solicitation_number")).casefold()
        in_force = number and any(words(p["fields"].get("solicitation_number")).casefold() == number and p["state"] == "in-force"
                                  for p in nova.records.find("SbirSolicitation", limit=200))
        said = [] if in_force else ["Nova: No solicitation record was in force for this topic's solicitation, so no limits or portal checklist apply."]
        if problem := words(input["params"].get("problem")):
            said.append(f"Nova: {problem}")
        return {"comment": "\n\n".join(said) or None}

    agencies = {a["ref"]: a["fields"] for a in nova.records.find("Agency", limit=200)}

    def agency_named(said):
        want = words(said).casefold()
        return next((ref for ref, a in agencies.items() if want and want in {words(a.get(k)).casefold() for k in ("name", "identifier")}), None)

    agency = agency_named(fields.get("branch")) or agency_named(fields.get("agency"))
    phase = asked_phase(fields.get("phase"))
    who = words(agencies[agency].get("name")) if agency else words(fields.get("agency")) or "its agency"
    template, up, seen = None, agency, []
    every = nova.records.find("SbirTemplate", limit=200) if agency else []
    while up and up not in seen and template is None:
        seen.append(up)
        found = [t for t in every if in_it(t["fields"].get("agency")) == up and t["fields"].get("phase") == phase
                 and (t["state"] == "released" or t["state"] != "withdrawn" and t["fields"].get("revision"))]
        if len(found) > 1:
            names = " and ".join(f"{t['key']} ({words(t['fields'].get('title'))})" for t in found)
            raise ValueError(f"Not accepted, the batch is still open. Two released templates are for Phase {phase} of "
                             f"{words(agencies[up].get('name'))}: {names}. Withdraw one, then accept the batch.")
        template = found[0]["ref"] if found else None
        up = in_it(agencies.get(up, {}).get("part_of"))
    if template is None:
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
    key = next((b["key"] for b in nova.records.find("SbirBatch", limit=200) if b["ref"] == batch), "") if batch else ""
    return {"output": {"found": True, "template": template, "batch_key": key or "",
                       "values": json.dumps({k: words(v) for k, v in values.items() if words(v)})}}
