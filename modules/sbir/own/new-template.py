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


def run(input, nova):
    try:
        return answer(input, nova)
    except Refusal as why:
        raise ValueError(str(why)) from None   # core 1.342: return {"refuse": str(why)}


def answer(input, nova):
    fields, params = input["record"]["fields"], input["params"]
    agencies = {a["ref"]: a["fields"] for a in nova.records.find("Agency", limit=200)}

    def agency_named(said):
        want = words(said).casefold()
        return next((ref for ref, a in agencies.items() if want and want in {words(a.get(k)).casefold() for k in ("name", "identifier")}), None)

    agency = in_it(fields.get("agency_record")) or agency_named(fields.get("branch")) or agency_named(fields.get("agency"))
    phase = asked_phase(fields.get("phase"))
    if not agency:
        raise Refusal(f"The submission's agency ({words(fields.get('agency')) or 'none named'}) is not one the organization keeps: add it "
                         "as an Agency first, so a template can be for it.")
    named = words(agencies.get(agency, {}).get("name"))
    templates = nova.records.find("Template", limit=200)
    if params.get("made"):
        new = next(t for t in nova.records.find("SbirTemplate", limit=200) if t["ref"] == in_it(params.get("template")))
        start = next((t for t in templates if t["ref"] == in_it(params.get("start_from"))), None)
        copied = f" It starts as a copy of {start['key']}." if start else " It starts empty."
        return {"comment": f"Nova: A new template, {new['key']} ({words(new['fields'].get('title'))}), was made for Phase {phase} of {named}, "
                           f"kept by its lead.{copied} It must be revised, reviewed and released (approved by a person) before it is used: "
                           "then choose Check again."}
    for t in nova.records.find("SbirTemplate", limit=200):
        if in_it(t["fields"].get("agency")) == agency and t["fields"].get("phase") == phase and not t["finished"]:
            raise Refusal(f"{t['key']} ({words(t['fields'].get('title'))}) is already a {t['state']} template for Phase {phase} of {named}: "
                             "revise and release that one, then choose The template is released.")
    start = in_it(params.get("start_from"))
    if not start:
        general = [t for t in templates if words(t["fields"].get("title")).casefold() == TEMPLATE.casefold()
                   and (t["state"] == "released" or t["state"] != "withdrawn" and t["fields"].get("revision"))]
        start = min(general, key=lambda t: t["ref"])["ref"] if general else ""
    cfg = input["organization"].get("sbir") or {}
    wanted = words(cfg.get("templates_space")) or f"{words(cfg.get('name'))[:40] or 'SBIR'} Templates"
    space = next((s["ref"] for s in nova.records.find("Space", where={"name": wanted}, limit=200)
                  if words(s["fields"].get("name")).casefold() == wanted.casefold()), None)
    if space is None:
        raise Refusal(f"There is no space {wanted} for the new template: the month's batch makes it.")
    return {"output": {"start": start, "title": f"{named} Phase {phase} submission template", "space": space,
                       "lead": fields.get("lead") or fields.get("keeper") or "", "agency": agency, "phase": phase}}
