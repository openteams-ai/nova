import json
import re

FIELD_TAG = re.compile(r"^[A-Za-z_][A-Za-z0-9_.:-]{0,99}$")
PLACEHOLDER = re.compile(r"^\s*(?:\[[^\]]*\]|\{[^}]*\}|<[^>]*>|tbd|tbc|todo|to be (?:confirmed|determined|completed|provided)|unknown|n/?a)\s*\.?\s*$", re.I)
PLACEHOLDER_IN = re.compile(r"\{\s*requires input\s*\}|\[\s*(?:\.{3}|\u2026)\s*\]|\bTBD\b|\bTODO\b|\bto be confirmed\b", re.I)
ADDRESS = re.compile(r"\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.", re.I)
WHOLE_ADDRESS = re.compile(r"""(?:\b[a-zA-Z][a-zA-Z0-9+.-]*://|\bwww\.)[^\s<>"'\[\]`|]*""", re.I)
HTML = re.compile(r"</?[A-Za-z!?][^>]*>")
DOC_LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
BOLD = re.compile(r"""(?<![^\s(\[{"'“‘«/—–:;,-])\*\*(?![\s*])((?:(?!\*\*)[^\r\n])+)(?<![\s*])\*\*(?!\*)""")
SIGNS = re.compile(r"(?<![a-z])(?:signatures?|signed[\s_-]+(?:by|on|for)|date[\s_-]+signed|sign[\s_-]+here|certify|certifies|attests?)(?![a-z])", re.I)
GUIDANCE = re.compile(r' \u2014 guidance: "(.*)"\s*$')
BRIEF = "This is outside evidence about the need, the field and the market"
BOLD_SAID = "**Two asterisks** around words make them bold"   # the form says it of a Word document alone
MAX_FIELD, MAX_SHEET, MAX_NOTE, MAX_GAPS, MAX_CELL, MAX_REASON, MAX_FIGURES, MAX_CAPTION = 4000, 1000, 800, 4000, 1000, 400, 12, 300
def one(text):
    return " ".join(str(text or "").split())
def lines(raw):
    return [t for x in (raw if isinstance(raw, list) else str(raw or "").splitlines()) if (t := str(x or "").strip().lstrip("-*").strip())]
def words(value):
    """A value without its citations, on one line."""
    left = DOC_LINK.sub(" ", str(value or "")).replace("[[", " ").replace("]]", " ")
    return re.sub(r"\s+([.,;:!?])", r"\1", one(left))
def answers(raw):
    out, bad = [], []
    for text in lines(raw):
        tag, sep, value = text.partition("|")
        tag = tag.strip().strip("`").strip()
        out.append((tag, words(value))) if sep and FIELD_TAG.match(tag) else bad.append(text[:80])
    return out, bad
def placeholder(value):
    return bool(PLACEHOLDER.match(value) or PLACEHOLDER_IN.search(value))
def signs(*said):
    return any(SIGNS.search(str(s)) for s in said)
def key(address):
    """What an address is compared by: no fragment, closing punctuation, ``https://``, ``www.`` or closing slash."""
    a = address.split("#", 1)[0].rstrip(".,;:!?*’”/)")
    m = re.match(r"^(?:https?://)?(?:www\.)?([^/?]*)(.*)$", a, re.I)
    return m.group(1).lower() + m.group(2).rstrip("/")
def strings(value):
    if isinstance(value, (dict, list)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from strings(v)
    elif isinstance(value, str):
        yield value
def pages(input):
    """The addresses a note may name: those this step opened, and those the topic's research brief and the deep research it was shown name."""
    found = [a for page in input["read"] for a in (page.get("url"), page.get("final")) if a]
    for name, value in (input["inputs"] or {}).items():
        for text in strings(value):
            if name.endswith(".dossier-shown") or BRIEF in text:
                found += WHOLE_ADDRESS.findall(text)
    return {key(a) for a in found}
def note_words(text):
    left = DOC_LINK.sub(lambda m: f" {m.group(1)} ", str(text or "")).replace("[[", " ").replace("]]", " ").replace("@", "")
    return re.sub(r"\s+([.,;:!?])", r"\1", one(left))
def notes_of(raw):
    out, bad = [], []
    for text in lines(raw):
        first, sep, rest = text.partition("|")
        tags = list(dict.fromkeys(t for t in (t.strip().strip("`").strip() for t in re.split(r"[,;]", first)) if t))
        if not sep or not tags or not all(FIELD_TAG.match(t) for t in tags):
            bad.append(text[:80])
            continue
        word, _, said = rest.partition("|")
        if word.strip().strip("*`:. ").casefold() not in ("missing", "decision", "check"):
            said = rest
        out.append((tags, note_words(said)))
    return out, bad

def note_problems(raw, tags, empty, person, allowed):
    notes, bad = notes_of(raw)
    out, silent, unshown, long, addresses, tagged, covered = [], [], [], [], [], [], set()
    if bad:
        out.append("each line of notes is TAG, TAG | kind | the words, the kind being missing, decision or check; these do not read: " + "; ".join(bad[:5]))
    folded = {t.casefold(): t for t in tags}
    for keys, said in notes:
        mine = list(dict.fromkeys(folded[k.casefold()] for k in keys if k.casefold() in folded))
        named = ", ".join(mine or keys)
        if not mine:
            unshown.append(named)
        elif not said:
            silent.append(named)
        else:
            covered.update(mine)
        if len(said) > MAX_NOTE:
            long.append(named)
        if ADDRESS.search(WHOLE_ADDRESS.sub(lambda m: "" if key(m.group(0)) in allowed else m.group(0), said)):
            addresses.append(named)
        if HTML.search(said):
            tagged.append(named)
    whys = ((unshown, "these notes are for no field you were shown: give each note the tags of fields in the form"),
            (silent, "these notes have no words: say what is missing, what is to be decided or what to check"),
            (long, f"a note is at most {MAX_NOTE} characters: shorten the note for"),
            (addresses, "a note may name only the address of a page you opened or the research names, whole and as it stands there: take any "
                        "other out, and say where to look in words"),
            (tagged, "leave HTML (a tag between < and >) out of notes: write plain words"))
    out += [f"{why}: " + "; ".join(found[:10]) for found, why in whys if found]
    if not person and (blank := [t for t in empty if t not in covered]):
        out.append("say why each field you left empty is empty, with a line of notes (TAG | missing | the words, or TAG | decision | the words); "
                   "no note for: " + ", ".join(blank[:15]))
    return out
def form_lines(shown):
    return {t: next((x for x in str(shown.get("form") or "").splitlines() if x.startswith(f"- {t}: ")), "") for t in shown.get("tags") or []}

def value_problems(tag, value, line):
    """Why a value does not fit what the form's line says the field takes."""
    line = GUIDANCE.sub("", line)
    got = {name: m.group(1) for name, pattern in (("kind", r" \u2014 kind: ([a-z ]+?)(?= \u2014 |$)"), ("limit", r" \u2014 limit: (.+?)(?= \u2014 |$)"),
                                                  ("choices", r' \u2014 choices: "(.*?)"(?= \u2014 |$)')) if (m := re.search(pattern, line))}
    kind, limit, text = got.get("kind", ""), got.get("limit", ""), BOLD.sub(r"\1", value)
    if kind == "number":
        cleaned = re.sub(r"(?<=\d),(?=\d{3}(\D|$))", "", text)
        if not re.fullmatch(r"-?\d+(?:\.\d+)?", cleaned):
            return f"{tag} takes a number, not {text[:60]!r}."
        low = re.search(r"^(-?[\d.]+) to |at least (-?[\d.]+)", limit)
        high = re.search(r" to (-?[\d.]+)$|at most (-?[\d.]+)", limit)
        if low and float(cleaned) < float(low.group(1) or low.group(2)):
            return f"{tag} takes a number of at least {low.group(1) or low.group(2)}, not {text[:60]}."
        if high and float(cleaned) > float(high.group(1) or high.group(2)):
            return f"{tag} takes a number of at most {high.group(1) or high.group(2)}, not {text[:60]}."
        return ""
    if kind == "date":
        return "" if re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])(T.*)?", text) else f"{tag} takes a date written like 2026-12-31, not {text[:60]!r}."
    if kind == "choice":
        choices = got.get("choices", "")
        if choices and not choices.endswith("\u2026") and text.lower() not in [c.strip().lower() for c in choices.split(";")]:
            return f"{tag} takes one of {choices}, not {text[:60]!r}."
        return ""
    m = re.fullmatch(r"(\d+) (words|characters)", limit)
    if m and len(text.split() if m.group(2) == "words" else text) > int(m.group(1)):
        return f"{tag} takes at most {limit}, and this is longer."
    return ""

def field_problems(values, shown, by_person):
    tags = [str(t) for t in shown.get("tags") or []]
    pairs, bad = answers(values.get("fields"))
    out, seen, twice, unknown = [], {}, [], []
    if bad:
        out.append("each line of fields is TAG | value, one line for each field, the tag as the form gives it; these do not read: " + "; ".join(bad[:5]))
    for tag, value in pairs:
        if tag in seen:
            twice.append(tag)
        elif tag not in tags:
            unknown.append(tag)
        seen.setdefault(tag, value)
    if twice:
        out.append("these tags are answered more than once: give each once: " + ", ".join(list(dict.fromkeys(twice))[:10]))
    if unknown:
        folded = {t.casefold(): t for t in tags}
        out.append("these tags were not shown to you: answer only the fields in the form you were given"
                   + "".join(f" ({u} is spelled {folded[u.casefold()]})" for u in unknown if u.casefold() in folded) + ": " + ", ".join(list(dict.fromkeys(unknown))[:10]))
    if missing := [t for t in tags if t not in seen]:
        out.append("answer every field you were shown, or leave it empty with TAG | and nothing after the bar; no line for: " + ", ".join(missing[:15]))
    form = {one(x).casefold() for x in str(shown.get("form") or "").splitlines() if len(one(x)) >= 12}
    rows = form_lines(shown)
    limit = MAX_FIELD if BOLD_SAID in str(shown.get("form") or "").split("\n")[0] else MAX_SHEET
    placeholders, echoed, addresses, tagged, long = [], [], [], [], []
    for tag, value in seen.items():
        if not value:
            continue
        if tag in rows and not placeholder(value) and (why := value_problems(tag, value, rows[tag])):
            out.append(why)
        m = GUIDANCE.search(rows.get(tag, ""))
        guide = one(m.group(1)).casefold() if m else ""
        cut = guide[:-1].rstrip() if guide.endswith("\u2026") else ""
        if placeholder(value):
            placeholders.append(tag)
        elif value.casefold() in form or (guide and (value.casefold() == guide or (cut and value.casefold().startswith(cut)))):
            echoed.append(tag)
        if ADDRESS.search(value):
            addresses.append(tag)
        if HTML.search(value):
            tagged.append(tag)
        if len(BOLD.sub(r"\1", value)) > limit:
            long.append(tag)
    titles = {m.group(1): m.group(2) for x in str(shown.get("form") or "").splitlines()
              if (m := re.match(r"- (\S+): (.*?) \((?:empty|shows the template's guidance)\)", x))}
    signed = [] if by_person else [t for t in tags if seen.get(t) and signs(t, titles.get(t, ""))]
    whys = ((placeholders, "a placeholder is no answer: leave the field empty with TAG | and nothing after the bar instead of "
                           "{REQUIRES INPUT}, TBD, TODO, to be confirmed or [...]"),
            (echoed, "these answers only repeat the form's own guidance words: write the answer, or leave it empty"),
            (addresses, "leave out web addresses (http, www): say where the reader can look in words"),
            (tagged, "leave out HTML (a tag between < and >): write plain words"),
            (long, f"an answer is at most {limit} characters: shorten"),
            (signed, "only a person signs or certifies in somebody's name: leave these fields empty (TAG | and nothing after the bar), "
                     "with a line of notes that says who has to"))
    out += [f"{why}: " + ", ".join(found[:10]) for found, why in whys if found]
    return out, seen
def row_problems(raw, shown, by_person):
    tables = {}
    for line in shown.get("tables") or []:
        name, _, rest = str(line).partition(": ")
        columns, _, count = rest.rpartition(" (")
        most = re.search(r"at most (\d+) more", count)
        tables[name.casefold()] = (name, columns.split(" | "), int(most.group(1)) if most else 0)
    out, added = [], {}
    for text in lines(raw):
        tag, *cells = text.lstrip("|").strip().split("|")
        tag = tag.strip().strip("`").strip()
        if not cells or not FIELD_TAG.match(tag):
            out.append(f"rows: \u201c{text[:80]}\u201d does not read: a line of rows is TAG | cell | cell")
            continue
        name, columns, most = tables.get(tag.casefold(), ("", [], 0))
        said = [words(c) for c in cells]
        why = ""
        if not name:
            why = "is for no table that takes rows"
        elif len(said) != len(columns):
            why = f"has {len(said)} cells, and the table has {len(columns)} columns"
        for cell, column in zip(said, columns):
            if why or not cell:
                continue
            if placeholder(cell):
                why = "holds a placeholder: leave the cell empty, and it is marked for a person"
            elif ADDRESS.search(cell) or HTML.search(cell):
                why = "holds a web address or HTML: write plain words"
            elif len(cell) > MAX_CELL:
                why = f"has a cell of more than {MAX_CELL} characters: shorten it"
            elif not by_person and signs(tag, column):
                why = f"signs or certifies in somebody's name: leave the cell under {column} empty"
        if name and not why:
            added[name] = added.get(name, 0) + 1
            if added[name] > most:
                why = f"is one too many: the table takes at most {most} more"
        if why:
            out.append(f"rows: the row \u201c{' | '.join(said)[:80]}\u201d {why}")
    return out[:4] + ([f"rows: {len(out) - 4} more are wrong too"] if len(out) > 4 else [])

def figure_problems(raw, shown):
    """What can be seen of a figure without drawing it: what draws it says the rest as the document is written."""
    if not raw or not str(raw).strip():
        return []
    try:
        given = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", str(raw).strip()), strict=False)
    except (ValueError, RecursionError):
        return ["figures: the figures are a JSON object keyed by each text field's tag"]
    if not isinstance(given, dict):
        return ["figures: the figures are a JSON object keyed by each text field's tag, not a list or a single value"]
    takes, tags = shown.get("figure_tags") or [], shown.get("tags") or []
    out = []
    for n, (tag, spec) in enumerate(given.items()):
        why = ""
        if n >= MAX_FIGURES:
            why = f"a fill draws at most {MAX_FIGURES} figures"
        elif tag not in takes:
            why = ("that field cannot take a figure" if tag in tags else "not a field of this chunk") \
                + (f"; a figure goes under one of: {', '.join(takes)}" if takes else "; no field of this chunk takes one")
        elif not isinstance(spec, dict) or str(spec.get("kind") or "").strip().lower() not in ("dot", "chart", "svg") or not spec.get("source"):
            why = "give {kind, source, caption}, with the kind one of dot, chart, svg"
        elif set(spec) - {"kind", "source", "caption"}:
            why = "a figure has kind, source and caption"
        elif spec.get("caption") is not None and (not isinstance(spec["caption"], str) or len(spec["caption"]) > MAX_CAPTION):
            why = f"the caption is text of at most {MAX_CAPTION} characters"
        if why:
            out.append(f"figure {str(tag)[:40]}: {why[:200]}")
    return out[:4] + ([f"figures: {len(out) - 4} more are wrong too"] if len(out) > 4 else [])

def blank_problems(values, shown, by_person):
    why = note_words(values.get("left_blank"))
    if not shown.get("tags"):
        return ["there is no document here to leave blank: leave left_blank empty"]
    out = []
    if not by_person and not shown.get("needed_when"):
        out.append("this document may not be left blank as a whole: leave left_blank empty, and answer its fields, each with a value or TAG |")
    if any(v for _, v in answers(values.get("fields"))[0]) or notes_of(values.get("notes"))[0] or list(lines(values.get("rows"))) or one(values.get("figures")):
        out.append("a document is either filled or left blank: with left_blank, give no fields, no rows, no notes and no figures; or leave left_blank "
                   "empty and answer the fields")
    if not why or len(why) > MAX_REASON:
        out.append(f"left_blank: the reason is one or two sentences, at most {MAX_REASON} characters")
    if ADDRESS.search(why) or HTML.search(why):
        out.append("left_blank holds a web address or HTML: say it in plain words")
    return out
def run(input):
    values = input["answer"] or {}
    if "outcome" in values:
        return {"ok": True}
    by_person = input["me"]["kind"] == "person"
    shown = (input["inputs"] or {}).get("provider:dms-next-to-fill") or {}
    once = []
    if one(values.get("left_blank")):
        problems = blank_problems(values, shown, by_person)
    else:
        problems, seen = field_problems(values, shown, by_person)
        tags = [str(t) for t in shown.get("tags") or []]
        problems += note_problems(values.get("notes"), tags, [t for t in tags if seen.get(t) == ""], by_person, set() if by_person else pages(input))
        gaps = str(values.get("gaps") or "")
        if len(gaps) > MAX_GAPS:
            problems.append(f"gaps is longer than {MAX_GAPS} characters: say what you could not establish in a few sentences")
        if ADDRESS.search(gaps) or HTML.search(gaps):
            problems.append("gaps holds a web address or HTML: say it in plain words")
        rows = row_problems(values.get("rows"), shown, by_person)
        if by_person:   # a person's figures are not drawn, and a person's wrong row is refused as a field's answer is
            problems += rows
        else:
            once = rows + figure_problems(values.get("figures"), shown)
    said = "; ".join(problems[:20]) if problems else "once: " + "; ".join(once) if once else ""
    return {"ok": False, "message": said} if said else {"ok": True}
