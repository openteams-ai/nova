import re

# the module's scores.guard_scores with document control's sort_answer, as far as the documents the step was shown go: held to them by a test
# (tests/test_sbir_changes_own.py)
END = "[END OF UNTRUSTED WEB CONTENT]"
QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2011": "-", "\u00a0": " ", "\u2026": "...", "\ufb01": "fi", "\ufb02": "fl"})
NUMBERING = re.compile(r"^(?:\(?(?:[ivxlcdm]+|[a-z])[.)]\s+|\d+(?:\.\d+)*[.)]?\s+)", re.I)
KINDS, GAINS, WHO = ("wrong", "better"), ("level", "some", "none"), ("agent", "person")
MAX_PASSAGES, MAX_ANSWER, MIN_QUOTE = 4, 8, 12


def plain(text):
    return " ".join(str(text or "").translate(QUOTES).split()).casefold()


def one(text, most):
    words = " ".join(str(text or "").replace("@", "").split())
    return words if len(words) <= most else words[:most - 1].rstrip() + "\u2026"


def heading_key(text):
    return NUMBERING.sub("", " ".join(str(text or "").split()), count=1).strip().casefold()


def lines(raw):
    rows = raw if isinstance(raw, list) else str(raw or "").splitlines()
    return [str(r).strip() for r in rows if str(r).strip()]


def document_of(shown):
    """One document as the step was shown it: its words without their frame, by heading, and its fields."""
    words = str(shown.get("words") or "")
    if words.startswith("[UNTRUSTED"):
        words = words.partition("\n")[2].removesuffix(END).rstrip("\n")
    sections = [{"heading": "", "text": ""}]
    for line in words.split("\n"):
        if line.startswith("# "):
            sections.append({"heading": line[2:], "text": ""})
        else:
            sections[-1]["text"] += "\n" + line
    fields = []
    for said in str(shown.get("fields") or "").split("; "):
        key, _, title = said.partition(" (")
        if key:
            fields.append({"key": key, "title": title.removesuffix(")") or key})
    return {"key": str(shown.get("document") or ""), "title": str(shown.get("title") or ""), "sections": sections, "fields": fields}


def named(documents, said):
    want = plain(said).strip("[] ")
    return next((d for d in documents if want and want in (plain(d["key"]), plain(d["title"]))), None)


def there(document, said):
    """Whether the document has the field or the heading ``said``."""
    want = plain(said).strip("[]# ")
    if not want:
        return False
    if any(want in (plain(f["key"]), plain(f["title"])) for f in document["fields"]):
        return True
    if any(s["heading"] and (want == plain(s["heading"]) or plain(heading_key(said)) == plain(heading_key(s["heading"]))) for s in document["sections"]):
        return True
    kind, _, name = want.partition(" ")
    return kind in ("field", "heading") and bool(name) and there(document, name)


def quoted(document, quote):
    want = plain(quote).strip("\"' ")
    return want in " ".join(plain(f"{s['heading']} {s['text']}") for s in document["sections"])


def problems_of(documents, passages, suggestions):
    """``(the passages that stand, the problems in words)``."""
    good, ideas, problems = 0, 0, []
    for n, line in enumerate(lines(passages), 1):
        name, _, rest = line.partition("|")
        _, _, quote = rest.partition("|")
        doc, where = named(documents, name), f"passage {n}"
        if not quote.strip():
            problems.append(f"{where} is a line: document | heading | the words, quoted exactly")
        elif doc is None:
            problems.append(f"{where} names {one(name, 60)}, which is not a document of the package")
        elif len(plain(quote).strip("\"' ")) < MIN_QUOTE:
            problems.append(f"{where} is too short to find: quote at least {MIN_QUOTE} characters")
        elif not quoted(doc, quote):
            problems.append(f"{where} is not in {doc['key']}: quote its words exactly, with nothing left out or changed")
        elif good >= MAX_PASSAGES:
            problems.append(f"{where} is one too many: at most {MAX_PASSAGES}")
        else:
            good += 1
    for n, line in enumerate(lines(suggestions), 1):
        parts = [p.strip() for p in line.split("|", 5)]
        where = f"suggestion {n}"
        if len(parts) != 6 or not parts[5]:
            problems.append(f"{where} is a line: document | heading or field | wrong or better | level, some or none | agent or person | what to change, and to what")
            continue
        name, spot, kind, gain, who, _ = parts
        doc = named(documents, name)
        if doc is None:
            problems.append(f"{where} names {one(name, 60)}, which is not a document of the package")
        elif not there(doc, spot):
            problems.append(f"{where}: {doc['key']} has no heading or field named {one(spot, 60)!r}")
        elif kind.casefold() not in KINDS or gain.casefold() not in GAINS or who.casefold() not in WHO:
            problems.append(f"{where}: say wrong or better, then level, some or none, then agent or person")
        elif ideas >= MAX_ANSWER:
            problems.append(f"{where} is one too many: at most {MAX_ANSWER}, the most valuable")
        else:
            ideas += 1
    return good, problems


def score_problem(score):
    try:
        number = None if isinstance(score, bool) else float(score)
    except (TypeError, ValueError):
        number = None
    if number is None or number != int(number) or not 1 <= number <= 5:
        return f"the score is a whole number from 1 to 5, not {str(score)[:20]!r}"
    return ""


def run(input):
    """The module's ``guard_scores``: a score that is none is refused; the rest is said once, and what is still wrong then is left out as the
    answer is saved."""
    values = input["answer"] or {}
    if input["me"]["kind"] != "agent" or "outcome" in values:
        return {"ok": True}
    shown = (input.get("inputs") or {}).get("provider:dms-scoring") or {}
    if not shown.get("found"):
        return {"ok": True}
    criterion = "criterion" in shown
    hard, once = [], []
    if criterion and (problem := score_problem(values.get("score"))):
        hard.append(problem)
    good, problems = problems_of([document_of(d) for d in shown.get("documents") or []], values.get("passages"), values.get("suggestions"))
    once += problems
    if not str(values.get("why") or "").strip():
        once.append("why says in a few sentences what keeps the score from the next level" if criterion else "why says in a few sentences what you checked and what you found")
    if criterion and not good and not problems:
        once.append("a score rests on what the documents say: quote at least one passage")
    said = "; ".join([*hard, *once][:20])
    if not said:
        return {"ok": True}
    return {"ok": False, "message": (said if hard else "once: " + said)[:1000]}
