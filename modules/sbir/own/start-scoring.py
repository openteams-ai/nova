import json
import re

MAX_CRITERIA, MAX_WEIGHT, LAST, ORDER_WEIGHTS = 12, 1000, 10 ** 9, [3, 2, 1]
RULES_CAP = 38000
ASKED = "score-again"
AGREE = ("Compare the documents with each other, not with anything outside them: the cost, the hours and rates, the schedule and its months, the staff and their "
         "roles, the names of partners, products and the project. Suggest a change wherever two places do not agree, at the place that is wrong or, when you cannot "
         "tell, at the later one, and name both places and both values.")
RULES = ("Compare the documents with what the solicitation asks for: each section that must be there and what it must cover, its limits, its cost and length limits, its "
         "options, and what it forbids. counted is what Nova measured itself: each line that says something is over a limit is a wrong statement of its own.")
BLANKS = ("These documents were left blank on purpose, each with a reason. Say of each whether the solicitation, the topic or the other documents show that it is needed "
          "after all. Suggest a change for one that is: its place is Left blank.")


def asked_phase(said):
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", " ".join(str(said or "").split()).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


def phase_of(value):
    return {"phase i": "I", "i": "I", "1": "I", "phase 1": "I", "phase ii": "II", "ii": "II", "2": "II", "phase 2": "II"}.get(
        " ".join(str(value if value is not None else "").lower().split()))


def rows_of(profile, table, phase):
    rows = [r for r in (profile or {}).get(table) or [] if phase_of(r.get("phase")) == asked_phase(phase)]
    return sorted(rows, key=lambda r: r.get("order") or 0) if table in ("sections", "criteria") else rows


def profile_for(nova, number):
    """The solicitation's profile in force, or None. One a limit holds is not used: what it asks is said on the submission."""
    want = str(number or "").strip().casefold()
    if not want:
        return None
    where = None if len(want) > 200 or "," in want or ".." in want or want.startswith("!") or want == "none" else {
        "solicitation_number": list(dict.fromkeys([str(number).strip(), str(number).strip().upper(), want]))}
    found = nova.records.find("SbirSolicitation", where=where, limit=200, whole=True)
    if found is None:
        raise ValueError("more than 200 solicitation records would have to be looked through")
    rows = [r for r in found if r["state"] == "in-force" and str(r["fields"].get("solicitation_number") or "").strip().casefold() == want
            and not nova.limited(r["ref"])]
    return max(rows, key=lambda r: r["ref"])["fields"] if rows else None


def criteria_for(own_weights, profile, phase):
    place = lambda r: r.get("order") or LAST   # noqa: E731
    rows = sorted((r for r in rows_of(profile, "criteria", phase) if r.get("name")), key=place)[:MAX_CRITERIA]
    if not rows:
        return [], ""
    given = all(r.get("weight") for r in rows)
    places = []
    mine = []
    if not given:
        said = [w.strip() for w in str(own_weights or "").split(",") if w.strip()]
        if not all(w.isdigit() and 0 < int(w) <= MAX_WEIGHT for w in said):
            raise ValueError(f"The weights of the step are whole numbers from 1 to {MAX_WEIGHT}, the most important place first")
        mine = [int(w) for w in said] or ORDER_WEIGHTS
        places = sorted({place(r) for r in rows})
    # (document control keeps a weight from 1 to 100: larger ones are brought into it in the same proportions)
    weights = [int(r["weight"]) if given else mine[min(places.index(place(r)), len(mine) - 1)] for r in rows]
    if max(weights) > 100:
        weights = [max(1, round(w * 100 / max(weights))) for w in weights]
    return ([{"name": str(r["name"])[:200], "asks": str(r.get("asks") or "")[:2000], "weight": w} for r, w in zip(rows, weights)],
            "The weights are the solicitation's own." if given else
            "The solicitation gives no weight for each criterion: the weights are this organization's own, by their order of importance, not the agency's.")


def rules_of(profile, phase):
    if not profile:
        return "The solicitation has no approved profile here, so what it asks for beyond the topic is not known."
    same = lambda table: [{k: v for k, v in r.items() if k != "phase" and v not in (None, "")} for r in rows_of(profile, table, phase)]   # noqa: E731
    asked = {**{k: profile[k] for k in ("title", "max_proposals", "font", "font_size", "font_size_max", "margins_in", "header") if profile.get(k)},
             **{t: rows for t in ("sections", "page_limits", "portal_parts", "options") if (rows := same(t))}}
    return json.dumps(asked, indent=1)[:RULES_CAP]


def checks_for(profile, phase):
    return [{"id": "agree", "title": "Cost, hours, schedule, staff and names agree between the documents", "asks": AGREE},
            {"id": "rules", "title": "The solicitation's limits and rules", "asks": f"{RULES}\n\nWhat the solicitation asks:\n{rules_of(profile, phase)}",
             "counted": True},
            {"id": "blanks", "title": "Documents left blank", "asks": BLANKS, "if_blank": True}]


def run(input, nova):
    fields, params = input["record"]["fields"], input["params"]
    got = fields.get("assessment") or {}
    rounds, ideas = got.get("rounds") or [], got.get("suggestions") or []
    after, again = params.get("after_changes") is True, str(params.get("again") or "").strip() in ("True", "true", ASKED)
    why, rows, said = "", [], ""
    profile = None
    try:
        profile = profile_for(nova, fields.get("solicitation_number"))
        rows, said = criteria_for(params.get("weights"), profile, fields.get("phase"))
    except ValueError as exc:
        why = f"{exc}."
    nothing = {"start": False, "title": "", "criteria": "", "checks": "", "said": "", "note": ""}
    if after:
        scored = rounds and any(c.get("score") is not None for c in rounds[-1].get("criteria") or [])
        if why or not rows or not scored or not any(s.get("state") == "done" for s in ideas):
            return {"output": nothing}
        checks, title, work = [], "After the changes", "rescore"
    else:
        if rounds and not again:
            return {"output": nothing}
        checks, title, work = checks_for(profile, fields.get("phase")), f"Score {len(rounds) + 1}" if rounds else "First score", "score"
    if not nova.agent_for(work)["agent"]:
        words = "No score was made: no agent here can do it (it needs an active agent in the SBIR reviewer group, with the reviewer's skill)."
        if params.get("strict") is True:
            return {"refuse": words}
        return {"output": nothing if after else {**nothing, "start": True, "note": words}}
    if checks and not nova.agent_for("verify")["agent"]:
        checks, why = [], why or "The checks against the company's documents were not made: no agent here can do them."
    if not rows and not checks:
        words = f"No score was made: {why or 'the solicitation has no approved profile that names its criteria.'}"
        if params.get("strict") is True:
            return {"refuse": words}
        return {"output": {**nothing, "start": True, "note": words}}
    if not rows:
        why = f"There is no score, only suggestions: {why or 'the solicitation has no approved profile that names its criteria.'}"
    return {"output": {"start": True, "title": title, "criteria": json.dumps(rows), "checks": json.dumps(checks), "said": said, "note": why}}
