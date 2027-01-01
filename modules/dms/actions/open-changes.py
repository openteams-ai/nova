NOTE = "Each is accepted or rejected in the document itself."


def changes(n):
    return f"{n} change{'' if n == 1 else 's'}"


def run(input, nova):
    found = nova.changes()
    rows, held = [], {}
    for x in found:
        if x["own"]:
            rows.append({"who": f"{x['by'] or 'Someone the file does not name'}: {changes(x['count'])}", "tone": "attention" if x["agent"] else ""})
        else:
            held.setdefault(x["ref"], {True: 0, False: 0})[x["agent"]] += x["count"]
    for ref, n in held.items():
        said = [f"{changes(n[True])} by an agent"] * bool(n[True]) + [f"{changes(n[False])} by people"] * bool(n[False])
        rows.append({"who": ", ".join(said), "document": ref, "tone": "attention" if n[True] else ""})
    return {"rows": rows[:200], "notes": [NOTE] if rows else []}
