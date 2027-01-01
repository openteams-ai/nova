import re

STEP_WORDS = 4000   # characters of the overview, and of the gaps
PICTURE_OR_HTML = re.compile(r"!\[|</?[A-Za-z!?][^>]*>")
ADDRESS = re.compile(r"""https?://[^\s<>"'\[\]`()|*]+""", re.I)


def key(address):
    """What an address is compared by: no fragment, closing punctuation, ``https://``, ``www.`` or closing slash."""
    a = address.split("#", 1)[0].rstrip(".,;:!?*’”/")
    return a.split("://", 1)[-1].removeprefix("www.").lower()


def run(input):
    if input["me"]["kind"] != "agent":
        return {"ok": True}
    answer, problems = input["answer"], []
    opened = {key(page.get(k) or "") for page in input["read"] for k in ("url", "final")}
    if not str(answer.get("overview") or "").strip():
        problems.append("write the overview: what the research found across the topics, in a few sentences")
    for name, label in (("overview", "the overview"), ("gaps", "gaps")):
        text = str(answer.get(name) or "")
        if len(text) > STEP_WORDS:
            problems.append(f"{label} is longer than {STEP_WORDS} characters: say it in a few sentences")
        if PICTURE_OR_HTML.search(text):
            problems.append(f"{label} has a picture or an HTML tag: write plain words")
        named = dict.fromkeys(a.rstrip(".,;:!?") for a in ADDRESS.findall(text))
        problems += [f"{label} names {a}, which you did not open: take it out" for a in named if key(a) not in opened]
    return {"ok": False, "message": "; ".join(problems[:20])} if problems else {"ok": True}
