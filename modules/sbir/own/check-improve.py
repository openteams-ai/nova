import re

# the module's changes.guard_changes, from what the step was shown: held to it by a test (tests/test_sbir_changes_own.py). What a field's
# definition says beyond its length and choices is asked as the changes are written (dms.save-changes), which leaves out what does not fit.
PLACEHOLDER = re.compile(r"^\s*(?:\[[^\]]*\]|\{[^}]*\}|<[^>]*>|tbd|tbc|todo|to be (?:confirmed|determined|completed|provided)|unknown|n/?a)\s*\.?\s*$", re.I)
PLACEHOLDER_IN = re.compile(r"\{\s*requires input\s*\}|\[\s*(?:\.{3}|\u2026)\s*\]|\bTBD\b|\bTODO\b|\bto be confirmed\b", re.I)
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
TAG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,99}$")


def lines(raw):
    rows = raw if isinstance(raw, list) else str(raw or "").splitlines()
    return [t for t in (str(r or "").strip().lstrip("-*").strip() for r in rows) if t]


def changes_of(raw):
    good, bad = [], []
    for text in lines(raw):
        document, _, rest = text.partition("|")
        tag, sep, value = rest.partition("|")
        tag = tag.strip().strip("`").strip()
        words = " ".join(DOC_LINK.sub(" ", value).replace("[[", " ").replace("]]", " ").split())
        words = re.sub(r"\s+([.,;:!?])", r"\1", words)
        if sep and TAG.match(tag) and words:
            good.append((document.strip().strip("[]").upper(), tag, words))
        else:
            bad.append(text[:80])
    return good, bad


def said_of(raw):
    good, bad = {}, []
    for text in lines(raw):
        m = re.fullmatch(r"#?(\d{1,3})\s*\|\s*(done|left)\s*\|\s*(.+)", text, re.I | re.S)
        if m:
            good[int(m[1])] = m[2].lower() == "done"
        else:
            bad.append(text[:80])
    return good, bad


def misfit(at, f, words):
    out, limit = [], str(f.get("limit") or "")
    m = re.fullmatch(r"(\d+) (words|characters)", limit)
    if m and (len(words.split()) if m[2] == "words" else len(words)) > int(m[1]):
        out.append(f"{at} takes at most {limit}")
    choices = [c.strip() for c in str(f.get("choices") or "").split(";") if c.strip()]
    if choices and words.lower() not in [c.lower() for c in choices]:
        out.append(f"{at} takes one of {f['choices']}")
    if PLACEHOLDER.match(words) or PLACEHOLDER_IN.search(words):
        out.append(f"{at}: a placeholder is no answer: leave the field as it is and say why in done")
    if ADDRESS.search(words) or HTML.search(words):
        out.append(f"{at}: leave out web addresses and HTML: write plain words")
    if len(words) > (f.get("at_most") or 4000):
        out.append(f"{at} is at most {f.get('at_most') or 4000} characters")
    return out


def run(input):
    values = input["answer"] or {}
    if input["me"]["kind"] != "agent" or "outcome" in values:
        return {"ok": True}
    shown = (input.get("inputs") or {}).get("provider:dms-changes") or {}
    ideas = shown.get("suggestions") or []
    fields = {(f["document"], f["tag"]): f for f in shown.get("fields") or []}
    got, bad = changes_of(values.get("changes"))
    said, unread = said_of(values.get("done"))
    problems = []
    if bad:
        problems.append("each line of changes is DOCUMENT | TAG | the field's new words; these do not read: " + "; ".join(bad[:5]))
    if unread:
        problems.append("each line of done is NUMBER | done or left | what was changed, or why not; these do not read: " + "; ".join(unread[:5]))
    seen = set()
    for key, tag, words in got:
        at, f = f"{key} {tag}", fields.get((key, tag))
        if f is None:
            problems.append(f"{at} is not one of the fields you were given to change: leave it as it is")
            continue
        if (key, tag) in seen:
            problems.append(f"{at} is changed more than once: give its new words once")
        seen.add((key, tag))
        problems += misfit(at, f, words)
    missing = [str(s["n"]) for s in ideas if s["n"] not in said]
    if missing:
        problems.append("say of each suggestion in done whether it was done or left; no line for: " + ", ".join(missing))
    for s in ideas:
        if said.get(s["n"]) and not {(s["document"], t) for t in s["fields"]} & seen:
            problems.append(f"suggestion {s['n']} is said to be done, but none of its fields ({', '.join(s['fields'][:6])}) is changed")
    meant = {(s["document"], t) for s in ideas if said.get(s["n"]) for t in s["fields"]}
    if not missing:
        problems += [f"{key} {tag} is changed, but no suggestion about it is said to be done" for key, tag in sorted((seen & set(fields)) - meant)]
    return {"ok": False, "message": ("once: " + "; ".join(problems[:20]))[:1000]} if problems else {"ok": True}
