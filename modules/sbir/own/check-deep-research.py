import re

OVERALL = {"argument": "the strongest argument", "risks": "the main risks", "contradictions": "where the areas disagree",
           "decisions": "what a person must decide"}
NOTES = ("summary", "findings", "evidence", "fit", "against", "use", "open", "sources", "questions")
MAX_ANSWER = 3000
ADDRESS = re.compile(r"""(?:\bhttps?://|\bwww\.)[^\s<>"'\[\]`()|*]+""", re.I)
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")


def one(text):
    return " ".join(str(text or "").split())


def key(address):
    """What an address is compared by: no fragment, closing punctuation, ``https://``, ``www.`` or closing slash."""
    a = address.split("#", 1)[0].rstrip(".,;:!?*’”/")
    m = re.match(r"^(?:https?://)?(?:www\.)?([^/?]*)(.*)$", a, re.I)
    return m.group(1).lower() + m.group(2).rstrip("/")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from strings(v)


def run(input):
    if input["me"]["kind"] != "agent" or "outcome" in input["answer"]:
        return {"ok": True}
    answer = input["answer"]
    opened = {key(a) for page in input["read"] for a in (page.get("url"), page.get("final")) if a}
    # and those the topic and the first brief give, as the areas it was shown have them
    for name, value in (input["inputs"] or {}).items():
        if name.endswith(".research-areas"):
            opened |= {key(a) for text in strings(value) for a in ADDRESS.findall(text)}
    shown = {one(d.get(k)).casefold() for d in input["documents"] for k in ("key", "number", "title") if d.get(k)}

    def problems_of(text):
        gone = [f"{a}, which you did not open" for a in dict.fromkeys(a.rstrip(".,;:!?") for a in ADDRESS.findall(text)) if key(a) not in opened]
        return gone, [f"[[{d}]], which you were not shown" for d in dict.fromkeys(one(m)[:60] for m in DOC_LINK.findall(text)) if d.casefold() not in shown]

    problems = []
    for name, label in OVERALL.items():
        text = str(answer.get(name) or "")
        if not text.strip():
            problems.append(f"write {name} ({label}): say so in a sentence when there is nothing to say")
        if len(text) > MAX_ANSWER:
            problems.append(f"{name} is longer than {MAX_ANSWER} characters: say it in a few sentences")
        gone, lost = problems_of(text)
        problems += [f"{name} names {x}: take it out" for x in gone] + [f"{name} cites {x}: take it out" for x in lost]
    for section in input["kept"]:
        area = one(section.get("section"))
        for note, words in (section.get("parts") or {}).items():
            if not area.startswith("dossier: ") or note not in NOTES:
                continue
            gone, lost = problems_of(str(words))
            problems += [f"your notes on {area} ({note}) name {x}: Nova takes it out, so rest nothing in your answer on it" for x in gone]
            problems += [f"your notes on {area} ({note}) cite {x}: Nova takes it out, so rest nothing in your answer on it" for x in lost]
    if len(problems) > 5:
        problems = [*problems[:5], f"and {len(problems) - 5} more like these"]
    return {"ok": False, "message": "once: " + "; ".join(problems)} if problems else {"ok": True}
