"""The SBIR solicitation profile: what one solicitation asks of a proposal (``SbirSolicitation``, workflow ``openteams-sbir-solicitation``).

The analyst agent drafts the profile from the solicitation's file (``provider:openteams-sbir-solicitation``) as one JSON object; its
guard (``GUARDS["openteams-sbir-solicitation"]``) checks it hard, an unread automation (``openteams.sbir-write-profile``) writes it
into the record's fields and tables, the SBIR lead approves it (signed) or sends it back, and approving it supersedes an older profile
in force with the same solicitation number (``openteams.sbir-supersede-profile``).

For the rest of the overlay: ``profile_for(hub, number)`` (the profile in force), ``limits_for``, ``portal_for``, ``criteria_for`` and
``heading_problems`` (the profile's sections of a phase against the headings of a released template)."""

import json
import re

PHASES = {"i": "I", "1": "I", "phase i": "I", "phase 1": "I", "ii": "II", "2": "II", "phase ii": "II", "phase 2": "II"}
KEYS = {"agency", "title", "max_proposals", "font", "font_size", "font_size_max", "margins_in", "header", "sections", "page_limits", "portal_parts", "options", "criteria"}
TABLES = {"sections": {"phase", "order", "heading", "guidance", "max_words"}, "page_limits": {"phase", "document", "max_pages"},
          "portal_parts": {"phase", "name", "what", "limit"}, "options": {"phase", "months", "what"},
          "criteria": {"phase", "order", "name", "asks", "weight"}}
MAX_ROWS = {"sections": 60, "page_limits": 40, "portal_parts": 40, "options": 20, "criteria": 24}
SHORT = {"agency": 200, "title": 300, "font": 60, "header": 500, "heading": 200, "document": 200, "name": 200, "limit": 200}
LONG = {"guidance": 2000, "what": 1000, "asks": 2000}
MAX_PROFILE = 60000   # characters of the profile the analyst writes (what it reads is bounded by its model's window)
MAX_GAPS = 4000
MAX_CRITERIA = 12        # criteria of one phase: a reviewer reads the whole submission once for each
MAX_WEIGHT = 1000
LAST = 10 ** 9
ORDER_WEIGHTS = [3, 2, 1]   # the weights Nova uses when a solicitation gives only an order and the organization set none (``criteria_weights``)
NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}   # a workflow's own actor reaches its own record only: the older profile is another
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)


def phase_of(value):
    """``"I"`` or ``"II"`` for Phase I, I, 1 (and the same for two), else None."""
    return PHASES.get(" ".join(str(value if value is not None else "").lower().split()))


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def parse(raw) -> tuple[dict, list[str]]:
    """``(the profile as the record holds it, the problems in words)``: ``raw`` is the JSON text (or the object) the analyst gave."""
    if isinstance(raw, dict):
        data = raw
    else:
        text = str(raw or "").strip()
        if len(text) > MAX_PROFILE:
            return {}, [f"the profile is {len(text)} characters: keep it under {MAX_PROFILE}"]
        try:
            data = json.loads(text)
        except ValueError:
            return {}, ["the profile is not one JSON object: write {\"sections\": [...], ...} and nothing else"]
    if not isinstance(data, dict):
        return {}, ["the profile is not one JSON object: write {\"sections\": [...], ...} and nothing else"]
    problems, out = [], {}
    for k in data:
        if k not in KEYS:
            problems.append(f"{str(k)[:40]!r} is not a key of the profile (use {', '.join(sorted(KEYS))})")

    def text_ok(where, v, cap):
        if not isinstance(v, str):
            problems.append(f"{where} is words, not {type(v).__name__}")
        elif len(v) > cap:
            problems.append(f"{where} is {len(v)} characters: keep it under {cap}")
        elif HTML.search(v):
            problems.append(f"{where} has raw HTML: write plain words")
        elif ADDRESS.search(v):
            problems.append(f"{where} has a web address: say where to look in words")
        else:
            return True
        return False

    for k in ("agency", "title", "font", "header"):
        if data.get(k) is not None and text_ok(k, data[k], SHORT[k]):
            out[k] = data[k].strip()
    for k, whole in (("max_proposals", True), ("font_size", False), ("font_size_max", False), ("margins_in", False)):
        v = data.get(k)
        if v is None:
            continue
        if not _num(v) or v <= (0 if k != "margins_in" else -1) or (whole and v != int(v)) or v > 1000:
            problems.append(f"{k} is a positive number{' (whole)' if whole else ''}, not {str(v)[:30]!r}")
        else:
            out[k] = int(v) if whole else v
    if "font_size" in out and "font_size_max" in out and out["font_size_max"] < out["font_size"]:
        problems.append("font_size_max (the largest font size) is below font_size (the smallest)")
    for table, cols in TABLES.items():
        rows = data.get(table)
        if rows is None:
            continue
        if not isinstance(rows, list):
            problems.append(f"{table} is a list of rows")
            continue
        if len(rows) > MAX_ROWS[table]:
            problems.append(f"{table} has {len(rows)} rows: at most {MAX_ROWS[table]}")
            continue
        made, orders = [], set()
        for n, r in enumerate(rows, 1):
            where = f"{table} row {n}"
            if not isinstance(r, dict):
                problems.append(f"{where} is an object of {', '.join(sorted(cols))}")
                continue
            extra = sorted(set(r) - cols)
            if extra:
                problems.append(f"{where} has {', '.join(map(str, extra[:3]))}, which {table} does not take")
            row = {}
            ph = phase_of(r.get("phase"))
            if ph is None:
                problems.append(f"{where}: the phase is I or II, not {str(r.get('phase'))[:20]!r}")
                continue
            row["phase"] = ph
            for c in cols - {"phase"}:
                v = r.get(c)
                if v is None:
                    continue
                if c in ("order", "max_words", "max_pages", "months", "weight"):
                    if not _num(v) or v <= 0 or v != int(v) or v > 100000:
                        problems.append(f"{where}: {c} is a positive whole number, not {str(v)[:30]!r}")
                    else:
                        row[c] = int(v)
                elif text_ok(f"{where}: {c}", v, SHORT.get(c) or LONG[c]):
                    row[c] = v.strip()
            need = {"sections": "heading", "page_limits": "document", "portal_parts": "name", "criteria": "name"}.get(table)
            if need and not row.get(need):
                problems.append(f"{where}: give its {need}")
            if table == "sections":
                if "order" not in row:
                    problems.append(f"{where}: give its order (1, 2, 3 ...)")
                elif (ph, row["order"]) in orders:
                    problems.append(f"{where}: order {row['order']} is used twice in phase {ph}: orders are unique within a phase")
                else:
                    orders.add((ph, row["order"]))
            if table == "criteria":
                if "order" not in row:
                    problems.append(f"{where}: give its order (1 is the most important; two that count the same share one)")
                if row.get("name"):
                    if (ph, row["name"].casefold()) in orders:
                        problems.append(f"{where}: {row['name'][:60]} is there twice in phase {ph}")
                    orders.add((ph, row["name"].casefold()))
            made.append(row)
        for ph in ("I", "II") if table == "criteria" else ():
            mine = [r for r in made if r["phase"] == ph]
            if len(mine) > MAX_CRITERIA:
                problems.append(f"criteria has {len(mine)} rows of phase {ph}: at most {MAX_CRITERIA}")
            if len({"weight" in r for r in mine}) > 1:
                problems.append(f"criteria: some of phase {ph} have a weight and some have none: give each its weight, or none when the solicitation gives only an order")
        out[table] = made
    return out, problems


def guard(values, ctx, hub=None):
    """``GUARDS["openteams-sbir-solicitation"]``: what the analyst (or the lead, in its place) hands in. A decision (``outcome``) has no rule here."""
    if "outcome" in (values or {}):
        return []
    problems = parse((values or {}).get("profile"))[1]
    if len(str((values or {}).get("gaps") or "")) > MAX_GAPS:
        problems.append(f"gaps is longer than {MAX_GAPS} characters: say what you could not establish in a few sentences")
    return problems


def standin(ctx):
    """``STANDINS["openteams-sbir-solicitation"]``: the model-free analyst, a small fixed profile."""
    prof = {"agency": "Example Agency (invented)", "max_proposals": 2, "font": "Times New Roman", "font_size": 11, "margins_in": 1,
            "header": "Company name and solicitation number on every page",
            "sections": [{"phase": "I", "order": 1, "heading": "Identification and Significance", "guidance": "State the problem and why it matters.", "max_words": 800},
                         {"phase": "I", "order": 2, "heading": "Technical Objectives", "guidance": "List the objectives.", "max_words": 600},
                         {"phase": "II", "order": 1, "heading": "Phase I Objectives and Results", "guidance": "Summarize Phase I.", "max_words": 900}],
            "page_limits": [{"phase": "I", "document": "Technical Proposal", "max_pages": 15}, {"phase": "II", "document": "Technical Proposal", "max_pages": 35}],
            "portal_parts": [{"phase": "I", "name": "Technical Abstract", "what": "A summary of the work", "limit": "250 words"}],
            "options": [{"phase": "II", "months": 12, "what": "A Phase II option year"}],
            "criteria": [{"phase": "I", "order": 1, "name": "Technical merit", "asks": "Is the approach sound, and is it new?"},
                         {"phase": "I", "order": 2, "name": "The team", "asks": "Can the people named do the work?"},
                         {"phase": "II", "order": 1, "name": "Results of Phase I", "asks": "Did Phase I show that it can be done?", "weight": 60},
                         {"phase": "II", "order": 2, "name": "Commercial potential", "asks": "Who will buy it?", "weight": 40}]}
    return {"answer": {"profile": json.dumps(prof), "gaps": ""}, "reason": "a fixed profile, written without a model"}


def _room(engine, run, step, member, head) -> int:
    """The characters of the solicitation the step's prompt can hold: by the model of ``member`` when it is the agent reading,
    else the smallest of the agents that could take the step. With no such agent (a person does it) there is no model to
    measure: the file reader's usual limit."""
    from nova import filetext, models, web_access
    agents = [member] if (member or {}).get("kind") == "agent" else engine.agents_that_could(step)
    if not agents:
        return filetext.MAX_TEXT
    skill = engine.skill_of(run, step)
    used = (len(models.SYSTEM) + len(skill.instructions if skill else "") + len(step.instructions or "")
            + sum(len(str(f.get("help") or "")) for f in step.fields or [])
            + len(web_access.framed("the solicitation, written by the agency", head)))
    gateway = engine.hub.models
    return min(gateway.text_room(gateway.spec_of(a), used) for a in agents)


def _wide(text) -> int:
    """The characters ``text`` takes in a prompt, which holds it as JSON (a line break or a curly quote takes more than one)."""
    return len(json.dumps(text)) - 2


def _cut(text, room) -> tuple[str, str]:
    """``(what fits in room, what is left out in words or "")``: by pages when the text has page breaks, else by characters."""
    kept = text[:room]
    while kept and _wide(kept) > room:
        kept = kept[:min(len(kept) - 1, len(kept) * room // _wide(kept))]
    if len(kept) == len(text):
        return kept, ""
    if "\f" not in text:
        return kept, f"characters {len(kept) + 1}–{len(text)} of {len(text)}"
    first, last = kept.count("\f") + 1, text.count("\f") + 1
    return kept, f"pages {first}–{last}" if last > first else f"page {first}"


def provide(engine, run, step, member) -> dict:
    """``PROVIDERS["openteams-sbir-solicitation"]``: the words of the run's solicitation file, framed as words from outside, as
    many as the reading model's window holds; ``left_out`` names what did not fit (its first page may be read in part)."""
    from nova import filetext, web_access
    hub = engine.hub
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirSolicitation/") else None
    if rec is None:
        raise ValueError(f"the run is about a solicitation profile, not {ref!r}")
    att = rec.get("file") if isinstance(rec.get("file"), dict) else {}
    got = hub.db.get_file(att["blob"]) if att.get("blob") else None
    text = (filetext.text_of(got[0], str(att.get("name") or "solicitation.pdf"), str(att.get("contentType") or ""),
                             max_chars=None, max_pages=None, page_breaks=True) or "") if got else ""
    head = f"Solicitation {rec.get('solicitation_number', '')}\n"
    found = bool(text.strip())
    kept, left_out = _cut(text, _room(engine, run, step, member, head)) if found else ("", "")
    kept = kept.replace("\f", "")
    return {"solicitation": web_access.framed("the solicitation, written by the agency", head + kept) if kept.strip() else "",
            "found": found, **({"left_out": left_out} if left_out else {})}


def act_write_profile(engine, run, step, params, actor):
    """``openteams.sbir-write-profile``: the unread automation of the edge out of the draft: the guarded profile into the record's fields and tables."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirSolicitation/") else None
    if rec is None:
        raise ValueError("openteams.sbir-write-profile: the run is about a solicitation profile")
    data, problems = parse(params.get("profile"))
    if problems:
        raise ValueError("The profile cannot be written: " + "; ".join(problems[:5]))
    hub.update_record(actor, ref, {**rec, **data}, run_id=run.get("id"))
    gaps = str(params.get("gaps") or "").strip()
    if gaps:
        from nova.hub import Denied, Invalid, NotFound
        from nova.live import live_of
        try:
            person = str(params.get("by_kind") or "") == "person"
            live_of(hub).comment(engine.automation_actor(run), ref, f"{'what is still not known' if person else 'what the analyst agent could not establish'}. {gaps}"[:MAX_GAPS + 200],
                                 run=str(run.get("id") or ""), outside=not person)
        except (Denied, Invalid, NotFound):
            pass
    return {"summary": f"Wrote the profile into {hub.key_of(ref) or ref}: " + ", ".join(f"{len(data[t])} {t.replace('_', ' ')}" for t in TABLES if t in data) + "."}


def act_supersede(engine, run, step, params, actor):
    """``openteams.sbir-supersede-profile``: the profiles in force with the same solicitation number become superseded, each told in a comment written by the lead who approved the new one (``by``: a workflow's own actor may not comment on another record)."""
    from nova.live import live_of
    hub = engine.hub
    ref = str(run.get("record") or "")
    rec = hub.records.read(*ref.split("/", 1))
    number = str(rec.get("solicitation_number") or "").strip().casefold()
    done = []
    for old in hub.records.search("SbirSolicitation", limit=None):
        oref = f"SbirSolicitation/{old['id']}"
        if oref != ref and old.get("status") == "in-force" and str(old.get("solicitation_number") or "").strip().casefold() == number:
            hub.update_record(NOVA, oref, {**old, "status": "superseded", "superseded_by": {"reference": ref}}, run_id=run.get("id"))
            live_of(hub).comment(hub.member(str(params.get("by") or "")) or NOVA, oref, f"Superseded by {hub.key_of(ref) or ref}.", run=str(run.get("id") or ""))
            done.append(hub.key_of(oref) or oref)
    return {"superseded": done, "summary": "Superseded " + ", ".join(done) + "." if done else "No older profile was in force."}


# -------------------------------------------------------------------------------------------------- for the rest of the overlay
def profile_for(hub, solicitation_number):
    """The profile in force for a solicitation number (the newest if somehow several), or None."""
    want = str(solicitation_number or "").strip().casefold()
    rows = [r for r in hub.records.search("SbirSolicitation", limit=None)
            if r.get("status") == "in-force" and str(r.get("solicitation_number") or "").strip().casefold() == want]
    return max(rows, key=lambda r: str(r.get("id"))) if rows else None


def _rows(profile, table, phase):
    ph = phase_of(phase)
    rows = [r for r in (profile or {}).get(table) or [] if phase_of(r.get("phase")) == ph]
    return sorted(rows, key=lambda r: r.get("order") or 0) if table in ("sections", "criteria") else rows


def limits_for(profile, phase) -> dict:
    """``{"fields": {}, "pages": {document: max}, "format": {"font", "size" (smallest), "size_max" (largest), "margins_in"}, "sections": {heading: max_words}}`` for a phase."""
    p = profile or {}
    return {"fields": {}, "pages": {r["document"]: r["max_pages"] for r in _rows(p, "page_limits", phase) if r.get("document") and r.get("max_pages")},
            "format": {"font": p.get("font"), "size": p.get("font_size"), "size_max": p.get("font_size_max"), "margins_in": p.get("margins_in")},
            "sections": {r["heading"]: r["max_words"] for r in _rows(p, "sections", phase) if r.get("heading") and r.get("max_words")}}


def portal_for(profile, phase) -> list[dict]:
    """The portal parts of a phase as ``[{heading: name, guidance: what + limit}]``."""
    return [{"heading": r.get("name") or "", "guidance": " ".join(x for x in (str(r.get("what") or "").strip(), f"Limit: {r['limit']}." if r.get("limit") else "") if x)}
            for r in _rows(profile, "portal_parts", phase)]


def criteria_for(hub, profile, phase) -> dict:
    """What the agency scores a proposal of a phase by: ``{"criteria": [{"name", "asks", "order", "weight"}], "weights", "said"}``, the
    most important first. ``weights`` is ``solicitation`` when it gives them, ``organization`` when it does not weigh every one (then each weight is
    the organization's own, ``organization.sbir.criteria_weights``: the first is for the first place, the last also for every place after it),
    and empty when the profile names no criteria. ``said`` is the sentence that says whose the weights are, wherever they are shown."""
    place = lambda r: r.get("order") or LAST   # noqa: E731 - a row a person left without its place comes last
    rows = sorted((r for r in _rows(profile, "criteria", phase) if r.get("name")), key=place)[:MAX_CRITERIA]
    if not rows:
        return {"criteria": [], "weights": "", "said": ""}
    given = all(r.get("weight") for r in rows)
    if not given:
        mine = ((hub.organization or {}).get("sbir") or {}).get("criteria_weights")
        if mine is None:
            mine = ORDER_WEIGHTS
        if not isinstance(mine, list) or not mine or not all(isinstance(w, int) and not isinstance(w, bool) and 0 < w <= MAX_WEIGHT for w in mine):
            raise ValueError(f"The SBIR settings: criteria_weights is a list of whole numbers from 1 to {MAX_WEIGHT}, the most important place first")
        places = sorted({place(r) for r in rows})
    return {"criteria": [{"name": r["name"], "asks": r.get("asks") or "", "order": int(r.get("order") or 0),   # 0: none given
                          "weight": int(r["weight"]) if given else mine[min(places.index(place(r)), len(mine) - 1)]} for r in rows],
            "weights": "solicitation" if given else "organization",
            "said": "The weights are the solicitation's own." if given else
                    "The solicitation gives no weight for each criterion: the weights are this organization's own, by their order of importance, not the agency's."}


def _norm(heading) -> str:
    s = str(heading or "").lower()
    s = re.sub(r"^\s*(?:(?:section|part)\s+)?(?:[ivxl]+|\d+(?:\.\d+)*|[a-z])[.)]\s+", "", s)   # "I. ", "3.1) ", "A. "
    s = re.sub(r"^\s*\d+(?:\.\d+)*\s+", "", s)
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", s).split())


def heading_problems(profile, phase, headings) -> list[str]:
    """In words: each section of the phase whose heading is not among the template's ``headings`` (ignoring case, spacing and
    numbering; one may hold the other's words), and any found out of order."""
    have = [_norm(h) for h in headings or []]

    def at(norm):
        return next((i for i, h in enumerate(have) if norm and h and (norm in h or h in norm)), None)
    problems, last, lastname = [], -1, ""
    for r in _rows(profile, "sections", phase):
        name = r.get("heading") or ""
        i = at(_norm(name))
        if i is None:
            problems.append(f"The solicitation asks for the section “{name}”, which the template does not have.")
        elif i < last:
            problems.append(f"The section “{name}” comes before “{lastname}” in the template, but the solicitation asks for it after.")
        else:
            last, lastname = i, name
    return problems


def provide_asks(engine, run, step, member) -> dict:
    """``PROVIDERS["openteams-sbir-asks"]``: what the solicitation's approved profile asks of the submission's phase, for whoever decides
    whether a document that is needed only at times applies: ``{"found", "sections": [words], "portal": [words], "options": [words], "page_limits":
    [words]}``. Given only at a chunk of such a document (``per_visit``), and when a profile is in force; it says so in ``about`` otherwise."""
    hub = engine.hub
    ref = str(run.get("record") or "")
    pkg = hub.records.read(*ref.split("/", 1)) if "/" in ref and hub.is_a(ref.split("/", 1)[0], "SbirPackage") else None
    chunk = next(m.module for m in hub.pack.modules if m.id == "dms").lib.package_fields.next_to_fill(hub, ref) if pkg else None
    if not chunk or not chunk.get("needed_when"):
        return {"found": False}
    profile, phase = profile_for(hub, pkg.get("solicitation_number")), pkg.get("phase")
    if profile is None:
        return {"found": False, "about": "No profile of this solicitation is in force, so nothing here says what it asks for."}
    one = lambda *parts: " ".join(" ".join(str(p) for p in parts if p not in (None, "")).split())[:600]   # noqa: E731
    return {"found": True, "about": "What the solicitation asks for, as its approved profile says. A document it does not name may still be needed.",
            "sections": [one(f"{r.get('heading')}:", r.get("guidance")) for r in _rows(profile, "sections", phase)],
            "portal": [one(f"{r.get('name')}:", r.get("what")) for r in _rows(profile, "portal_parts", phase)],
            "options": [one(r.get("months") and f"{r['months']} months:", r.get("what")) for r in _rows(profile, "options", phase)],
            "page_limits": [one(f"{r.get('document')}:", f"at most {r.get('max_pages')} pages") for r in _rows(profile, "page_limits", phase)]}


provide_asks.per_visit = True


GUARDS = {"openteams-sbir-solicitation": guard}
STANDINS = {"openteams-sbir-solicitation": standin}
PROVIDERS = {"openteams-sbir-solicitation": provide, "openteams-sbir-asks": provide_asks}
ACTIONS = {"openteams.sbir-write-profile": act_write_profile, "openteams.sbir-supersede-profile": act_supersede}

# What each action's params are, as a literal (read with ``ast`` from the bytes that are hashed, never run: nova/overlay_scripts.py
# ``declared_params``): the field specs of nova/fields.py that the workflow editor draws a typed form from and that a workflow's step is
# checked against. Read from what the action reads of its params. An action that takes none is ``[]``, so a step may not give it any.
ACTION_PARAMS = {
    "openteams.sbir-write-profile": [
        {"name": "profile", "label": "Profile", "type": "json", "required": True, "help": "the analyst's guarded profile of the solicitation, {{<step>.profile}}; written into the record's fields and tables"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the analyst could not establish, {{<step>.gaps}}; kept as a comment on the record"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the analyst agent's name, normally {{<step>.by_name}}; said in the note on its draft (\"the analyst agent\" when not given)"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person did the step (no note that nobody has checked it), otherwise an agent"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the draft when its agent read words from outside (kind web or words)"},
    ],
    "openteams.sbir-supersede-profile": [
        {"name": "by", "label": "Checked by", "type": "member", "help": "the member who checked the new profile, normally {{<step>.by}}; the note on the older profiles is written as them"},
    ],
}
OUTSIDE = {"openteams-sbir-solicitation": "the text of one solicitation, written by the agency"}
UNREAD = {"openteams.sbir-write-profile": {
    "params": ["profile", "gaps", "agent", "by_kind", "outside"],
    "words": "writes the fields and tables of the analyst agent's profile of a solicitation, as it wrote them, into the draft profile, for the SBIR lead to check, edit and approve or send back"}}
