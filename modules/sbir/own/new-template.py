import re

TEMPLATE = "SBIR submission template"   # the general template a new one starts as a copy of, when the lead names none


def words(text):
    return " ".join(str(text or "").split())


def asked_phase(said):
    """The module's ``solicitation.asked_phase``, held to it by a test."""
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", words(said).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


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
    fields, params = input["record"]["fields"], input["params"]
    agencies = {a["ref"]: a["fields"] for a in every(nova, "Agency")}

    def agency_named(said):
        want = words(said).casefold()
        return next((ref for ref, a in agencies.items() if want and want in {words(a.get(k)).casefold() for k in ("name", "identifier")}), None)

    agency = in_it(fields.get("agency_record")) or agency_named(fields.get("branch")) or agency_named(fields.get("agency"))
    phase = asked_phase(fields.get("phase"))
    if not agency:
        raise Refusal(f"The submission's agency ({words(fields.get('agency')) or 'none named'}) is not one the organization keeps: add it "
                         "as an Agency first, so a template can be for it.")
    named = words(agencies.get(agency, {}).get("name"))
    if params.get("made"):
        new = nova.records.one(in_it(params.get("template")))
        start = nova.records.one(in_it(params.get("start_from"))) if in_it(params.get("start_from")) else None
        copied = f" It starts as a copy of {start['key']}." if start else " It starts empty."
        return {"comment": f"Nova: A new template, {new['key']} ({words(new['fields'].get('title'))}), was made for Phase {phase} of {named}, "
                           f"kept by its lead.{copied} It must be revised, reviewed and released (approved by a person) before it is used: "
                           "then choose Check again."}
    for t in every(nova, "SbirTemplate", {"phase": phase}):
        if in_it(t["fields"].get("agency")) == agency and not t["finished"]:
            raise Refusal(f"{t['key']} ({words(t['fields'].get('title'))}) is already a {t['state']} template for Phase {phase} of {named}: "
                             "revise and release that one, then choose The template is released.")
    start = in_it(params.get("start_from"))
    if not start:
        templates = nova.records.find("Template", limit=200, whole=True)
        if templates is None:
            templates = every(nova, "Template", written("title", TEMPLATE))
        general = [t for t in templates if words(t["fields"].get("title")).casefold() == TEMPLATE.casefold()
                   and (t["state"] == "released" or t["state"] != "withdrawn" and t["fields"].get("revision"))]
        start = min(general, key=lambda t: t["ref"])["ref"] if general else ""
    cfg = input["organization"].get("sbir") or {}
    wanted = words(cfg.get("templates_space")) or f"{words(cfg.get('name'))[:40] or 'SBIR'} Templates"
    space = next((s["ref"] for s in every(nova, "Space", {"name": wanted})
                  if words(s["fields"].get("name")).casefold() == wanted.casefold()), None)
    if space is None:
        raise Refusal(f"There is no space {wanted} for the new template: the month's batch makes it.")
    return {"output": {"start": start, "title": f"{named} Phase {phase} submission template", "space": space,
                       "lead": fields.get("lead") or fields.get("keeper") or "", "agency": agency, "phase": phase}}
