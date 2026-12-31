import re

NOT_ACCEPTED = "Not accepted, the batch is still open."
ALL_CHOSEN = "Correct the choices in the Word document, then try again."
MOST = 60   # the records one accept makes (the definition's writes.creates): all are written at once, and the database ends a longer write
NONE_CHOSEN = ("No topic is assigned yet. In the table of topics in the batch's Word document, choose a person in Assignee for each topic to "
               "pursue, then accept the batch (or reject the whole batch).")
NO_TABLE = ("This batch's Word document has no table of topics to choose in (it was made before the table was put there), so the batch cannot "
            "be accepted. Reject the whole batch.")
NOT_ASSIGNED = "Not assigned"
FIELDS = ("topic_number", "solicitation_number", "agency", "branch", "program", "phase", "close_date", "link", "fit", "reason")


def words(text):
    return " ".join(str(text or "").split())


def in_it(value):
    return value.get("reference") if isinstance(value, dict) else value


def asked_phase(said):
    """The module's ``solicitation.asked_phase``, held to it by a test."""
    m = re.search(r"(?:^|[^a-z0-9])(iii|ii|i|3|2|1)(?![a-z0-9])", words(said).casefold())
    return {"iii": "III", "3": "III", "ii": "II", "2": "II"}.get(m.group(1) if m else "", "I")


PHASES = {"i": "I", "1": "I", "phase i": "I", "phase 1": "I", "ii": "II", "2": "II", "phase ii": "II", "phase 2": "II"}


def rows_of(profile, table, phase):
    """The module's ``solicitation._rows``."""
    ph = asked_phase(phase)
    rows = [r for r in (profile or {}).get(table) or [] if PHASES.get(words(r.get("phase")).lower()) == ph]
    return sorted(rows, key=lambda r: r.get("order") or 0) if table == "sections" else rows


def limits_of(profile, phase):
    """What the module keeps as a submission's limits (``solicitation.limits_for`` as ``check_limits`` leaves it), held to it by a test."""
    p = profile or {}
    out = {}
    if pages := {r["document"]: int(r["max_pages"]) for r in rows_of(p, "page_limits", phase) if r.get("document") and r.get("max_pages")}:
        out["pages"] = pages
    if sections := {r["heading"]: int(r["max_words"]) for r in rows_of(p, "sections", phase) if r.get("heading") and r.get("max_words")}:
        out["sections"] = sections
    out["format"] = {k: v for k, v in (("font", p.get("font")), ("size", p.get("font_size")), ("size_max", p.get("font_size_max")),
                                       ("margins_in", p.get("margins_in"))) if v is not None}
    return out


def portal_of(profile, phase):
    """The module's ``solicitation.portal_for``."""
    return [{"name": r.get("name") or "", "guidance": " ".join(x for x in (str(r.get("what") or "").strip(),
                                                                           f"Limit: {r['limit']}." if r.get("limit") else "") if x), "done": False}
            for r in rows_of(profile, "portal_parts", phase)]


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


def read_choices(nova, batch, topics):
    """The person chosen in each row of the table of topics in the batch's Word document, written into ``topics`` (the module's
    ``sbir.read-assignees``, by the words each drop-down shows). Refuses what cannot be read."""
    table = nova.table(batch, "file")
    head = [words(c) for c in table[0]] if table else []
    if "Topic" not in head or "Assignee" not in head:
        raise Refusal(f"{NOT_ACCEPTED} {NO_TABLE}")
    at, who = head.index("Topic"), head.index("Assignee")
    people = {}
    for m in nova.group("sbir-sme"):
        if m["kind"] == "person":
            people.setdefault(words(m["name"]).casefold(), []).append(m["id"])
    waiting = {}   # a topic number two solicitations use: its rows in the order they stand
    for row in topics:
        waiting.setdefault(words(row.get("topic_number")), []).append(row)
    problems = []
    for line in table[1:]:
        number, said = words(line[at]), words(line[who])
        if not waiting.get(number):
            problems.append(f"The table in the Word document has a row for {number or 'no topic'} that the batch does not: put it back as it was.")
            continue
        row = waiting[number].pop(0)
        named = people.get(said.casefold(), [])
        if said in ("", NOT_ASSIGNED):
            row.pop("assignee", None)
        elif len(named) == 1:
            row["assignee"] = named[0]
        elif named:
            problems.append(f"Two people are named {said}, so the Assignee of {number} cannot be told: give one of them another name.")
        else:
            problems.append(f"{said} (Assignee for {number}) is not an active person in the group of subject experts: choose someone who is.")
    problems += [f"The table in the Word document has no row for {number}: put it back." for number, left in waiting.items() if left]
    if problems:
        raise Refusal(" ".join([NOT_ACCEPTED, *problems, ALL_CHOSEN]))


class Refusal(Exception):
    """What a person can put right: nothing is written, and these words say what."""


def run(input, nova):
    try:
        return answer(input, nova)
    except Refusal as why:
        return {"refuse": str(why)}


def answer(input, nova):
    fields, batch = input["record"]["fields"], input["record"]["ref"]
    topics = [dict(r) for r in fields.get("topics") or []]
    read_choices(nova, batch, topics)
    picks = [r for r in topics if r.get("assignee")]
    made = every(nova, "SbirPackage", {"batch": batch})
    capped = list(dict.fromkeys(words(r.get("solicitation_number")) for r in picks if words(r.get("solicitation_number"))))
    kept = {p["ref"]: p for p in made}   # this batch's, and below those of each solicitation that caps them

    def of(row):
        """The submission this batch has made already for the row's topic."""
        return next((p for p in kept.values() if in_it(p["fields"].get("batch")) == batch and words(p["fields"].get("topic_number")) == words(row.get("topic_number"))
                     and words(p["fields"].get("solicitation_number")) == words(row.get("solicitation_number"))), None)

    agencies = {a["ref"]: a["fields"] for a in every(nova, "Agency")}

    def agency_of(row):
        def named(said):
            want = words(said).casefold()
            return next((ref for ref, a in agencies.items() if want and want in {words(a.get(k)).casefold() for k in ("name", "identifier")}), None)
        return named(row.get("branch")) or named(row.get("agency"))

    templates = {}

    def two_templates(row):
        up, seen, phase = agency_of(row), [], asked_phase(row.get("phase"))
        while up and up not in seen:
            seen.append(up)
            if (up, phase) not in templates:
                templates[up, phase] = every(nova, "SbirTemplate", {"phase": phase})
            found = [t for t in templates[up, phase] if in_it(t["fields"].get("agency")) == up and (t["state"] == "released" or t["state"] != "withdrawn" and t["fields"].get("revision"))]
            if len(found) > 1:
                names = " and ".join(f"{t['key']} ({words(t['fields'].get('title'))})" for t in found)
                return (f"Two released templates are for Phase {phase} of {words(agencies[up].get('name'))}: {names}. Withdraw one, then "
                        "accept the batch.")
            if found:
                return ""
            up = in_it(agencies.get(up, {}).get("part_of"))
        return ""

    profiles = {}

    def profile_of(row):
        want = words(row.get("solicitation_number")).casefold()
        if want and want not in profiles:
            profiles[want] = every(nova, "SbirSolicitation", written("solicitation_number", row.get("solicitation_number")))
        found = [p for p in profiles.get(want, []) if p["state"] == "in-force" and words(p["fields"].get("solicitation_number")).casefold() == want]
        return max(found, key=lambda p: p["ref"])["fields"] if found else None

    def over_cap(rows):
        by = {}
        for row in rows:
            if (profile := profile_of(row)) and profile.get("max_proposals"):
                by.setdefault(words(row.get("solicitation_number")).casefold(), [profile, row, 0])[2] += 1
        out = []
        for key, (profile, row, new) in by.items():
            found = every(nova, "SbirPackage", written("solicitation_number", row.get("solicitation_number")))
            kept.update({p["ref"]: p for p in found})
            have = [p for p in kept.values() if words(p["fields"].get("solicitation_number")).casefold() == key and p["state"] != "withdrawn"
                    and p["fields"].get("result") != "withdrawn"]
            cap = int(profile["max_proposals"])
            if len(have) + new > cap:
                out.append(f"Solicitation {words(row.get('solicitation_number'))} allows {cap} proposal(s) per company: {len(have)} submission(s) "
                           f"already made and not withdrawn, and {new} topic(s) assigned in this batch would make {len(have) + new}. Assign "
                           "fewer topics, or withdraw a submission.")
        return out

    def month_of_batch():
        """The month's folder: the one over the folder the batch is kept in."""
        holds = in_it(fields.get("parent"))
        folder = nova.records.one(holds) if str(holds or "").startswith("DocumentFolder/") else None
        return in_it(folder["fields"].get("parent")) if folder else None

    def submissions(month):
        title = words((input["organization"].get("sbir") or {}).get("submissions_folder"))[:60] or "Submissions"
        return next((f["ref"] for f in every(nova, "DocumentFolder", {"title": title}) if in_it(f["fields"].get("parent")) == month), None), title

    if not picks:
        raise Refusal(f"{NOT_ACCEPTED} {NONE_CHOSEN}")
    new = [r for r in picks if not of(r)]
    if capped := over_cap(new):
        raise Refusal(f"{NOT_ACCEPTED} {' '.join(capped)} Nothing was made.")
    if problems := list(dict.fromkeys(p for p in map(two_templates, new) if p)):
        raise Refusal(f"{NOT_ACCEPTED} {' '.join(problems)} Nothing was made.")
    month = month_of_batch()
    if month is None:
        raise Refusal(f"{NOT_ACCEPTED} The batch is not kept in a month's folder, so there is no Submissions folder to keep its submissions in.")
    folder, folder_title = submissions(month)
    create = []
    if new and folder is None:
        create.append({"type": "DocumentFolder", "data": {"title": folder_title, "parent": {"reference": month}}})
        folder = "$0"
    lead = words(input["params"].get("by")).removeprefix("member:") or str(fields.get("keeper") or "")
    for row in picks:
        if found := of(row):
            row["submission"] = {"reference": found["ref"]}
            continue
        data = {f: row[f] for f in FIELDS if row.get(f) not in (None, "")}
        agency, profile, phase = agency_of(row), profile_of(row), asked_phase(row.get("phase"))
        data.update({"batch": {"reference": batch}, "sme": str(row["assignee"]), **({"lead": lead} if lead else {}),
                     **({"agency_record": {"reference": agency}} if agency else {})})
        if portal := portal_of(profile, phase) if profile else []:
            data["portal_checklist"] = portal
        if profile and (limits := limits_of(profile, phase)):
            data["limits"] = limits
        title = words(f"{row.get('topic_number') or ''} {row.get('title') or ''}")[:200]
        row["submission"] = {"reference": f"${len(create)}"}
        create.append({"type": "SbirPackage", "data": {"title": title, "owned_by": {"reference": folder}, "parent": {"reference": folder},
                                                       "keeper": str(row["assignee"]), "every_field_required": True, "no_task": True, **data}})
    if len(new) >= MOST:   # (with the Submissions folder, where the month has none yet)
        raise Refusal(f"{NOT_ACCEPTED} {len(new)} topics are assigned that have no submission yet, and one accept makes at most {MOST - 1}. "
                      "Assign fewer topics; the rest wait for a later batch. Nothing was made.")
    made = ", ".join(words(r.get("topic_number")) for r in new)
    return {"set": {"topics": topics}, "create": create, "comment": f"Submissions made for the assigned topics: {made}." if new else None,
            "output": {"summary": f"Made {len(new)} submission(s)."}}
