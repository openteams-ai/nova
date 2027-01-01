import re

MAX_BODY, MAX_HEADLINE, MAX_GAPS, MAX_REASON = 30000, 200, 4000, 600
SHOWN = "action:own.batch-topics"
# The parts of each topic's assessment (the review steps' in_parts.notes): a section with all of them is written into the document.
NOTES = ("asks", "matches", "angle", "missing", "rules_out", "award", "fit", "recommend", "reason")
ADDRESS = re.compile(r"""\b[a-zA-Z][a-zA-Z0-9+.-]*://[^\s<>"'\[\]`]+""")
WEB = re.compile(r"""https?://[^\s<>"'\[\]`()|*]+""", re.I)
LINK_TARGET = re.compile(r"\]\(\s*<?([^)\s>]+)")
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
TOPIC = re.compile(r"^TOPIC (.+?): ", re.M)


def trim(address):
    while address:
        if address[-1] in ".,;:!?*’”" or (address[-1] == ")" and address.count(")") > address.count("(")):
            address = address[:-1]
        else:
            break
    return address


def norm(address):
    a = str(address or "").strip().split("#", 1)[0]
    m = re.match(r"^([a-zA-Z][a-zA-Z0-9+.-]*://)([^/?]*)(.*)$", a)
    if m:
        a = m.group(1).lower() + m.group(2).lower() + m.group(3)
    return a.rstrip("/")


def text_problems(body, allowed, names, what):
    """The words of a draft: short enough, no address that was not given, no [[link]] to a document not shown, no picture or HTML."""
    problems = []
    if len(body) > MAX_BODY:
        problems.append(f"{what} is {len(body)} characters: keep it under {MAX_BODY}, with shorter sections and fewer details")
    for a in dict.fromkeys(trim(m.group(0)) for m in ADDRESS.finditer(body)):
        if not re.match(r"^https?://[^\s/]+", a, re.I):
            problems.append(f"{what} names {a}, which is not a web address: use only the addresses the topics gave, and those of pages you opened")
        elif norm(a) not in allowed:
            problems.append(f"{what} names {a}, which is not an address the solicitations gave, nor a page you opened: take it "
                            f"out, or say where the reader can look in words")
    for target in dict.fromkeys(LINK_TARGET.findall(body)):
        if not re.match(r"^https?://", target, re.I) and not target.startswith("#"):
            problems.append(f"a link in {what} points to {target!r}: link only to the addresses the topics gave, and to pages you opened")
    for target in dict.fromkeys(m.strip() for m in DOC_LINK.findall(body)):
        if target.casefold() not in names:
            problems.append(f"{what} cites [[{target}]], which is not one of the controlled documents you found with "
                            f"your tools: cite one only by the key or title it was given with")
    if "![" in body:
        problems.append(f"{what} has a picture (![...]): leave pictures out")
    if HTML.search(body):
        problems.append(f"{what} has raw HTML (a tag between < and >): write plain markdown")
    return problems


def note_problems(kept, ids, given, opened, names):
    """What Nova takes out of the agent's own sections as it writes them, said once."""
    problems = []
    for sec in kept:
        topic = str(sec.get("section") or "").removeprefix("redo: ")
        parts = sec.get("parts") or {}
        if topic.casefold() not in ids or not all(str(parts.get(n) or "").strip() for n in NOTES):
            continue
        for n in NOTES:
            text = str(parts[n])
            allowed = given if n == "matches" else given | opened
            for a in dict.fromkeys(trim(m.group(0)) for m in WEB.finditer(text)):
                if norm(a) not in allowed:
                    problems.append(f"your notes on {topic} (matches) name {a}: matches is for the company's documents alone, so Nova takes the address out"
                                    if n == "matches" else
                                    f"your notes on {topic} ({n}) name {a}, which the topics did not give and you did not open: Nova takes the address "
                                    f"out. Say in gaps which statement this leaves without a source")
            problems += [f"your notes on {topic} ({n}) cite [[{d}]], which you were not shown: Nova takes it out, so rest nothing in your answer on it"
                         for d in dict.fromkeys(" ".join(m.split()) for m in DOC_LINK.findall(text)) if d.casefold() not in names]
    return problems[:20]


def assessment_problems(lines, ids):
    problems, seen = [], set()
    for line in lines:
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 4:
            problems.append(f"the assessment {line[:60]!r} is not TOPIC | strong, possible or weak | yes or no | the reason")
            continue
        number, fit, pursue, reason = parts[0], parts[1].casefold(), parts[2].casefold(), " | ".join(parts[3:]).strip()
        match = ids.get(number.casefold())
        if match is None:
            same = [w for k, w in ids.items() if k.endswith("/" + number.casefold())]
            problems.append(f"the assessment names the topic {number[:60]!r}, which is not in this batch: assess only the topics you were given"
                            + (f" (name it as one of {', '.join(same[:4])}: the number is used by more than one solicitation)" if same else ""))
            continue
        if fit not in ("strong", "possible", "weak"):
            problems.append(f"the fit for {match} is strong, possible or weak, not {fit[:30]!r}")
        if pursue not in ("yes", "no"):
            problems.append(f"say yes or no to pursuing {match}, not {pursue[:30]!r}")
        if not reason or len(reason) > MAX_REASON:
            problems.append(f"give the reason for {match} in a sentence or two (at most {MAX_REASON} characters)")
        if match in seen:
            problems.append(f"{match} is assessed twice: once each")
        seen.add(match)
    return problems + [f"{w} has no assessment: assess every topic you were shown, once" for w in ids.values() if w not in seen]


def run(input):
    answer, me = input["answer"], input["me"]
    if "outcome" in answer:
        return {"ok": True}
    shown = (input["inputs"].get(SHOWN) or {}).get("parts")
    if not shown:
        return {"ok": False, "message": "The month's topics could not be shown here, so the review cannot be checked."}
    title, body, gaps = (str(answer.get(k) or "") for k in ("title", "body", "gaps"))
    lines = answer.get("assessments") or []
    lines = [str(v).strip() for v in (lines.splitlines() if isinstance(lines, str) else lines) if str(v or "").strip()]
    ids = {}
    for part in shown:
        if found := TOPIC.search(str(part.get("text") or "")):
            ids[found.group(1).casefold()] = found.group(1)
    given = {norm(trim(a)) for part in shown for a in ADDRESS.findall(str(part.get("text") or ""))}
    opened = {norm(a) for page in input["read"] for a in (page.get("url"), page.get("final")) if a}
    names = {str(d[k]).casefold() for d in input["documents"] for k in ("key", "number", "title") if d.get(k)}
    problems = []
    if not title.strip():
        problems.append("give the review a headline: one line saying what the month holds")
    elif "\n" in title.strip() or len(title.strip()) > MAX_HEADLINE:
        problems.append(f"the headline is one line of at most {MAX_HEADLINE} characters")
    if not body.strip():
        problems.append("write the review: body is empty")
    if len(gaps) > MAX_GAPS:
        problems.append(f"gaps is longer than {MAX_GAPS} characters: say what you could not establish in a few sentences")
    problems += text_problems(title, given | opened, names, "the headline")
    # an agent works through the topics one at a time and keeps each assessment in its scratchpad; a person writes the lines
    if me["kind"] != "agent":
        problems += assessment_problems(lines, ids)
    problems += text_problems("\n".join([body, gaps, *lines]), given | opened, names, "the review")
    notes = note_problems(input["kept"], ids, given, opened, names) if me["kind"] == "agent" else []
    if problems:
        return {"ok": False, "message": "; ".join(problems + notes)[:1000]}
    return {"ok": False, "message": ("once: " + "; ".join(notes))[:1000]} if notes else {"ok": True}
