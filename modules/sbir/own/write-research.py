import json
import re

# The parts of each topic's research, in the order the document writes them (the research step's in_parts.notes).
NOTES = {"need": "The need", "prior_awards": "Related awards and who holds them", "state_of_art": "The state of the art",
         "customer": "Who would use it and who would buy it", "risks": "Evidence against pursuing it", "open": "What could not be found",
         "sources": "Sources", "questions": "The questions it set itself"}
MOST = 20            # the research step's in_parts.max
MAX_WORDS = 4000     # characters of the overview, and of the gaps
NAME_CAP = 70        # characters of a topic's name in a section's name
PREFIX = "research: "
HEAD = re.compile(r"^[ \t]*#+[ \t]*", re.M)
FENCE = re.compile(r"^[ \t]*(?:```|~~~).*$", re.M)
QUESTION = re.compile(r"^[ \t]*(?:[-*+]|\d{1,3}[.)])[ \t]+\[([ xX-])\][ \t]+(\S.*?)[ \t]*$", re.M)
LINK = re.compile(r"\[([^\[\]\n]*)\]\((https?://[^()\s]+)\)")
SAID = {" ": "still open", "x": "answered", "X": "answered", "-": "left open"}


def one(value):
    return " ".join(str(value or "").split())


def plain(text):
    """Words with no heading mark and no code fence (the headings are Nova's own), and each link's address written out beside its words,
    so that a source still says where it is to whoever reads only the document's words."""
    got = HEAD.sub("", FENCE.sub("", str(text or ""))).strip()
    return LINK.sub(lambda m: m.group(2) if m.group(1) == m.group(2) else f"{m.group(1)} ({m.group(2)})", got)


def questions(text):
    got = QUESTION.findall(text)
    return "\n".join(f"- {q} ({SAID[mark]})" for mark, q in got) if got else text


def picked(rows):
    """``(name, row)`` of the topics rated strong or possible, the strong ones first when there are more than are worked through, and
    the names left out."""
    numbers = [str(r.get("topic_number") or "").casefold() for r in rows]
    found = [(str(r.get("topic_number") or "") if numbers.count(str(r.get("topic_number") or "").casefold()) == 1
              else f"{r.get('solicitation_number') or ''}/{r.get('topic_number') or ''}", r)
             for r in rows if r.get("fit") in ("strong", "possible")]
    first = sorted(range(len(found)), key=lambda n: (found[n][1]["fit"] != "strong", n))[:MOST]
    return [found[n] for n in sorted(first)], [found[n][0] for n in range(len(found)) if n not in first]


def parts_of(held, ident):
    name = PREFIX + ident
    if len(ident) > NAME_CAP:   # a long name is shortened in the section's own, and ends in letters worked out from the whole of it
        return next((p for n, p in held.items() if n.startswith((PREFIX + ident[:NAME_CAP - 9] + "-").casefold())), {})
    return held.get(name.casefold(), {})


def run(input):
    params = input["params"]
    rows = input["record"]["fields"].get("topics") or []
    try:
        kept = json.loads(params.get("kept") or "[]")
    except ValueError:
        kept = []
    held = {one(s.get("section")).casefold(): s.get("parts") or {} for s in kept}
    found, over = picked(rows)
    sections, done = [], set()
    for ident, row in found:
        parts = {n: plain(w) for n, w in parts_of(held, ident).items() if n in NOTES}
        parts = {n: w for n, w in parts.items() if w}
        if not set(parts) - {"questions"}:
            continue
        done.add(ident)
        title = one(row.get("title"))
        text = f"## {ident}: {title}" if title else f"## {ident}"
        for name, head in NOTES.items():
            words = parts.get(name) or "The agent did not write this part."
            text += f"\n\n**{head}**\n\n{questions(words) if name == 'questions' else words}"
        sections.append(text)
    overview, gaps = (plain(str(params.get(k) or "")[:MAX_WORDS]) for k in ("overview", "gaps"))
    if not sections and not overview:
        return {"output": {"words": ""}}
    text = [] if params.get("by_kind") == "person" and not sections else [
        "**The agent was given only what the agencies published and knows nothing of the company, so nothing here says what the company has done "
        "or can do. Open a source before you rely on it.**"]
    text += [overview] if overview else []
    text += sections
    missed = [ident for ident, _ in found if ident not in done] + over
    if missed:
        text.append("## Not researched\n\nThe agent did not get to these topics: " + ", ".join(missed) + ".")
    if gaps:
        text.append(f"## What it could not establish\n\n{gaps}")
    return {"output": {"words": "\n\n".join(text)}}
