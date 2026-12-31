import re

MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")
SOURCE = "SBIR"   # the space a person makes by hand and says who may see: what the two SBIR spaces take their limit from
MAKE_IT = (f"Make a space named {SOURCE} first, and on its page, under Who may see this, limit it to the SBIR groups: the SBIR spaces take "
           "their limit from it. Then try this month again.")
SPACE_LINE = ("A folder for each month (December 2026) holds that month's SBIR work: Topics (the month's batch) and Submissions "
              "(the SBIR submissions made from it, each a package of documents made from the submission template). "
              "The space is private: only the SBIR roles see it, and what is in it.")
TEMPLATES_LINE = ("The templates the SBIR work is made from: the monthly summary template and the "
                  "submission template. The space is private: only the SBIR roles see it, and what is in it.")


def words(text):
    return " ".join(str(text or "").split())


def same(a, b):
    return words(a).casefold() == words(b).casefold()


def named(spaces, name):
    return next((s for s in sorted(spaces, key=lambda s: s["ref"]) if same(s["fields"].get("name"), name)), None)


def in_it(value):
    return value.get("reference") if isinstance(value, dict) else value


def every(nova, kind, where=None):
    """All that match, or nothing done: a list that was cut would have the answer decide on part of them."""
    found = nova.records.find(kind, where=where, limit=200, whole=True)
    if found is None:
        raise ValueError(f"Nothing was done: more than 200 records of type {kind} would have to be looked through. Ask whoever keeps these records.")
    return found


def run(input, nova):
    cfg = input["organization"].get("sbir") or {}
    name = words(cfg.get("name"))[:40] or "SBIR"
    period = input["today"][:7]
    month_words = f"{MONTHS[int(period[5:]) - 1]} {period[:4]}"
    have = every(nova, "SbirBatch", {"period": period})
    by_person = input["params"].get("started_by_kind") == "person"
    if have and not by_person:
        return {"output": {"reference": have[0]["ref"], "made": False, "summary": f"{month_words} already has its batch: nothing was made."}}
    runs = [int(b["fields"].get("run") or 0) for b in have]
    number = max(len(runs), *runs) + 1 if runs else 0
    label = f"{month_words}-{number}" if number else month_words

    leads = [m["id"] for m in nova.group("sbir-lead") if m["kind"] == "person"]
    lead, started = words(cfg.get("lead")), input["params"].get("started_by")
    owner = lead if lead in leads else leads[0] if len(leads) == 1 else started if started in leads else None
    if owner is None:
        raise ValueError("The month's batch is not opened: " + (
            "nobody is in the SBIR lead group, so there is no one to review the month's topics: a member admin adds someone "
            "to it (an owner is told, and tries the month again from the work's page)" if not leads else
            "more than one person is in the SBIR lead group and the settings name none of them: a policy owner names one as the "
            "Default owner under Settings, then tries the month again from the work's page"))

    def space_named(wanted):
        """The space of that name, read by name: what the action reads is what it may then say, so no other space is read."""
        return named(every(nova, "Space", {"name": wanted}), wanted)

    wanted_of = {"space": words(cfg.get("space")) or f"{name} Documents",
                 "templates_space": words(cfg.get("templates_space")) or f"{name} Templates"}
    found_of = {which: space_named(wanted) for which, wanted in wanted_of.items()}
    for which, found in found_of.items():   # before the source space is read, so that this can be said
        if found is not None and not nova.limited(found["ref"]):
            templates = which == "templates_space"
            raise ValueError(f"The SBIR {'templates are' if templates else 'work is'} private, and the space named for "
                             f"{'them' if templates else 'it'} under Settings, SBIR work, {found['fields'].get('name')}, is open to everyone "
                             "who may see spaces. Limit it first to the SBIR groups, on its page, under Who may see this")
    source = space_named(SOURCE)
    if source is None or not nova.limited(source["ref"]):
        raise ValueError(MAKE_IT)
    creates, refs = [], {}
    for which, wanted in wanted_of.items():
        templates = which == "templates_space"
        found = found_of[which]
        if found is None:
            if re.fullmatch(r"[A-Z]+-\d+", wanted):
                raise ValueError(f"The SBIR {'template ' if templates else ''}space named under Settings, SBIR work, is {wanted!r}, a key that "
                                 "is not there: name the space by its name, or make it")
            refs[which] = f"${len(creates)}"
            data = {"name": wanted[:100], "description": TEMPLATES_LINE if templates else SPACE_LINE}
            if templates:
                data["holds_templates"] = True
            creates.append({"type": "Space", "data": data, "limits_from": source["ref"]})
        else:
            refs[which] = found["ref"]
            if templates and not found["fields"].get("holds_templates"):
                nova.change(found["ref"], {"holds_templates": True})

    def folder(title, key, held, data):
        """The folder of this title kept in ``held``, as ``key`` says it (its space or the folder over it), or one to be made."""
        if not held.startswith("$"):
            for f in every(nova, "DocumentFolder", {"title": title}):
                if in_it(f["fields"].get(key)) == held:
                    return f["ref"]
        creates.append({"type": "DocumentFolder", "data": {"title": title, **data}})
        return f"${len(creates) - 1}"

    space = refs["space"]
    month = folder(month_words, "owned_by", space, {"owned_by": {"reference": space}})
    within = []
    for key, default in (("topics", "Topics"), ("submissions", "Submissions")):
        title = words(cfg.get(f"{key}_folder"))[:60] or default
        within.append(folder(title, "parent", month, {"parent": {"reference": month}}))
    creates.append({"type": "SbirBatch", "data": {"title": f"{name} topics: {label}", "period": period, "run": number, "keeper": owner,
                                                  "parent": {"reference": within[0]}}})
    return {"create": creates, "output": {"made": True, "summary": f"Opened the batch for {label}."}}
