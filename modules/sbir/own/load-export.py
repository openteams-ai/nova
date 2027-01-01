import json
import re
from datetime import date, datetime

# The module's lib/source.py, lib/config.py and lib/collect.py, as far as an export goes: its tests hold the two together.
DESCRIPTION_CAP = 20000     # characters of one topic's description kept; a longer one is cut and says so (config.cut_marked)
TITLE_CAP = 300
CSV_NEEDS = ("topic_number",)
HEADER_ALIASES = {"sbirtopiclink": "sbir_topic_link",       # SBIRTopicLink, whose words are not apart
                  "solicitation_status": "current_status"}   # the API's name for "Solicitation Status"
SOLICITATION_FIELDS = ("agency", "branch", "program", "phase", "close_date", "release_date", "open_date", "solicitation_agency_url",
                       "solicitation_year", "current_status")
_SAME_SOLICITATION = ("agency", "program", "phase", "close_date", "release_date", "open_date", "solicitation_agency_url")
BOTH = {"program": "SBIR and STTR", "phase": "Phase I and II"}
_SKIP = {"of", "and", "the", "for"}
MAX_TOPICS, DEFAULT_TOPICS, MOST_ROWS = 200, 30, 200
ATTACH = "Attach the month's export to this batch first (The month's export, on its Details tab), then choose Load the export."
DOWNLOAD = "use the Download button on SBIR.gov's topic search (https://www.sbir.gov/topics)"


def plain(text, cap):
    kept = "".join(" " if c in "\t\r\n\u2028\u2029" else c for c in str(text if text is not None else "")
                   if c in "\t\r\n\u2028\u2029" or c.isprintable() or (c.isspace() and c > "\x9f"))
    return " ".join(kept.split())[:cap]


def block(text, cap):
    return "".join(c for c in str(text if text is not None else "").replace("\r\n", "\n").replace("\r", "\n")
                   if c in "\n\t" or c.isprintable() or (c.isspace() and c > "\x9f"))[:cap]


def cut_marked(text, room):
    text = text or ""
    if len(text) <= room:
        return text
    full = len(text)
    found = re.search(r"\n\(cut: the first (\d+) of (\d+) characters\)\Z", text)
    if found:
        text, full = text[:found.start()], int(found.group(2))
    for n in range(min(len(text), room), -1, -1):
        mark = f"\n(cut: the first {n} of {full} characters)"
        if n + len(mark) <= room:
            return text[:n] + mark
    return f"(cut: the first 0 of {full} characters)"[:max(0, room)]


def web(address, cap=400):
    text = plain(address, cap + 1)
    if len(text) > cap or " " in text:
        return ""
    found = re.match(r"(?i)https?://([^/?#]*)", text)
    host = found.group(1) if found else ""
    return text if host and "@" not in host and not host.startswith(":") else ""


def solicitations_in(body, what: str) -> list[dict]:
    if isinstance(body, dict):
        for key in ("solicitations", "results"):
            if isinstance(body.get(key), list):
                body = body[key]
                break
    if not isinstance(body, list) or not all(isinstance(s, dict) for s in body):
        raise ValueError(f"{what} is not a list of solicitations (a list, or an object with the list under "
                         f"\"solicitations\" or \"results\")")
    return body


def header_name(raw) -> str:
    name = re.sub(r"[^a-z0-9]+", "_", str(raw or "").casefold()).strip("_")
    return HEADER_ALIASES.get(name, name)


def _group(rows: list[dict]) -> list[dict]:
    out: dict = {}
    for r in rows:
        r = {str(k).strip(): (v or "") for k, v in r.items() if k is not None}
        number, title = r.get("solicitation_number", "").strip(), r.get("solicitation_title", "").strip()
        if number:
            key = ("number", number, title)
        else:
            key = ("said", title) + tuple(" ".join(r.get(f, "").split()).casefold() for f in _SAME_SOLICITATION)
        sol = out.get(key)
        if sol is None:
            sol = out[key] = {"solicitation_number": number, "solicitation_title": title,
                              **{f: r.get(f, "") for f in SOLICITATION_FIELDS}, "solicitation_topics": []}
            if not number:
                sol["solicitation_number"] = _made_number(sol, [s["solicitation_number"] for s in out.values() if s is not sol])
        for f in SOLICITATION_FIELDS:   # a row that adds what the first one left empty
            if not sol[f] and r.get(f):
                sol[f] = r[f]
        sol["solicitation_topics"].append({"topic_number": r.get("topic_number", ""), "topic_title": r.get("topic_title", ""),
                                           "topic_description": r.get("topic_description", ""),
                                           "sbir_topic_link": r.get("sbir_topic_link", ""),
                                           "branch": r.get("branch", "")})
    return list(out.values())


def _made_number(sol: dict, taken: list[str]) -> str:
    close = day_of(sol.get("close_date")) or " ".join(str(sol.get("close_date") or "").split())
    base = " ".join(w for w in (sol.get("agency"), sol.get("program"), close) if w) or "SOLICITATION"
    number, n = base, 1
    while number in taken:
        n += 1
        number = f"{base} #{n}"
    return number


def _initials(name: str, skip: bool) -> str:
    return "".join(w[0] for w in re.findall(r"[A-Za-z]+", name) if not (skip and w.lower() in _SKIP)).upper()


def agency_matches(wanted: list[str], agency: str) -> bool:
    if not wanted:
        return True
    name = " ".join(str(agency or "").split()).casefold()
    codes = {name, _initials(name, False).casefold(), _initials(name, True).casefold()} - {""}
    return any(w.casefold() in codes or w.casefold() in name.split() for w in wanted)


def program_matches(wanted: list[str], program: str) -> bool:
    if not wanted:
        return True
    value = " ".join(str(program or "").split()).upper()
    names = {value} | {p for p in re.split(r"\s*(?:/|,|&|\+|\band\b)\s*", value) if p}
    if "BOTH" in names:
        names |= {"SBIR", "STTR"}
    return bool(names & {w.upper() for w in wanted})


def said(row: dict, key: str) -> str:
    value = " ".join(str(row.get(key) or "").split())
    return BOTH[key] if value.casefold() == "both" else value


def topic_matches(keywords: list[str], topic: dict) -> bool:
    if not keywords:
        return True
    text = f"{topic.get('topic_title') or ''} {topic.get('topic_description') or ''}".casefold()
    return any(k.casefold() in text for k in keywords)


def day_of(value) -> str | None:
    text = plain(value, 40)
    if not text:
        return None
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%b %d, %Y", "%B %d, %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            continue
    try:   # 2026-01-14T09:00:00Z and the like: its day
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _list(value) -> list:
    return value if isinstance(value, list) else []


def narrow(cfg: dict, solicitations: list[dict], *, by_agency: bool) -> list[dict]:
    out = []
    for s in solicitations:
        if not isinstance(s, dict):
            continue
        if not program_matches(cfg["programs"], plain(s.get("program"), 20)):
            continue
        if by_agency and not agency_matches(cfg["agencies"], plain(s.get("agency"), 120)):
            continue
        topics = []
        for t in _list(s.get("solicitation_topics")):
            if not isinstance(t, dict) or not plain(t.get("topic_number"), 60) or not topic_matches(cfg["keywords"], t):
                continue
            subs = [{"subtopic_number": plain(x.get("subtopic_number"), 60), "subtopic_title": plain(x.get("subtopic_title"), TITLE_CAP),
                     "subtopic_description": cut_marked(block(x.get("subtopic_description"), 10 ** 7), 2000)}
                    for x in _list(t.get("subtopics")) if isinstance(x, dict)][:20]
            topics.append({"topic_number": plain(t.get("topic_number"), 60), "topic_title": plain(t.get("topic_title"), TITLE_CAP),
                           "branch": plain(t.get("branch"), 120), "topic_description": cut_marked(block(t.get("topic_description"), 10 ** 7), DESCRIPTION_CAP),
                           "sbir_topic_link": web(t.get("sbir_topic_link")), "subtopics": subs})
        if topics:
            out.append({k: (plain(s.get(k), 300) if k != "solicitation_agency_url" else web(s.get(k)))
                        for k in ("solicitation_title", "solicitation_number", "program", "phase", "agency", "branch",
                                  "solicitation_year", "release_date", "open_date", "close_date", "application_due_date",
                                  "occurrence_number", "solicitation_agency_url", "current_status")}
                       | {k: plain(said(s, k), 300) for k in BOTH} | {"solicitation_topics": topics})
    return out


def topic_key(solicitation: dict, topic: dict) -> tuple[str, str]:
    return plain(solicitation.get("solicitation_number"), 80), plain(topic.get("topic_number"), 60)


def own_pages(solicitations: list[dict]) -> dict:
    given: dict = {}
    for s in solicitations:
        for t in s.get("solicitation_topics") or []:
            if t.get("sbir_topic_link"):
                given.setdefault(t["sbir_topic_link"], set()).add(topic_key(s, t))
    return {next(iter(keys)): link for link, keys in given.items() if len(keys) == 1}


def rows_of(solicitations: list[dict]) -> list[dict]:
    seen, rows = set(), []
    for s in solicitations:
        for t in s.get("solicitation_topics") or []:
            key = topic_key(s, t)
            if key in seen:
                continue
            seen.add(key)
            rows.append({"topic_number": t["topic_number"], "title": t["topic_title"] or t["topic_number"],
                         "solicitation_number": key[0], "agency": plain(s.get("agency"), 80),
                         "branch": plain(t.get("branch") or s.get("branch"), 120), "program": plain(s.get("program"), 20),
                         "phase": plain(s.get("phase"), 40),
                         "close_date": day_of(s.get("close_date") or s.get("application_due_date")),
                         "link": t.get("sbir_topic_link") or web(s.get("solicitation_agency_url"))})
    return [{k: v for k, v in r.items() if v not in (None, "")} for r in rows]


def parse_csv(table):
    head = [header_name(h) for h in (table[0] if table else [])]
    if not all(n in head for n in CSV_NEEDS):
        raise ValueError("this is not an SBIR export Nova can read: " + DOWNLOAD + " to get the file, or attach JSON in the shape the "
                         "SBIR.gov API gives, or a CSV with a header row naming the topic_number column (and topic_title, "
                         "topic_description, sbir_topic_link, solicitation_number, solicitation_title, agency, branch, program, phase, "
                         "close_date) and one topic on each row")
    return _group([dict(zip(head, row)) for row in table[1:]])


def read_export(nova, ref):
    """The solicitations of the file attached to the batch."""
    got = nova.file(ref, "export")
    if got is None:
        raise ValueError(ATTACH)
    data = got["bytes"]
    if not data:
        raise ValueError("the export is empty")
    try:
        text = data.decode("utf-8").removeprefix("\ufeff")   # (the sandbox imports no other codec)
    except UnicodeDecodeError:
        raise ValueError("the export is not text (it is not UTF-8): " + DOWNLOAD + ", or export JSON or CSV from SBIR.gov") from None
    if text.lstrip()[:1] in ("[", "{"):
        try:
            body = json.loads(text)
        except (ValueError, RecursionError):
            raise ValueError("the export looks like JSON but does not read as JSON: export it again from SBIR.gov") from None
        return solicitations_in(body, "the export")
    table, at = [], 0
    while True:
        rows = nova.table(ref, "export", start=at)
        if not rows:
            return parse_csv(table)
        table += rows
        at += len(rows)


def words_of(raw, key):
    rows = raw.get(key) or []
    rows = [rows] if isinstance(rows, str) else rows
    if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
        raise ValueError(f"The SBIR settings: {key} is a list of words, such as DOE, NSF")
    return [" ".join(r.split()) for r in rows if r.strip()]


def every(nova, kind):
    found = nova.records.find(kind, limit=MOST_ROWS, whole=True)
    if found is None:
        raise ValueError(f"Nothing was done: more than {MOST_ROWS} records of type {kind} would have to be looked through. "
                         "Ask whoever keeps these records.")
    return found


def settings(input, nova):
    raw = input["organization"].get("sbir") or {}
    try:
        most = int(DEFAULT_TOPICS if raw.get("max_topics") is None else raw.get("max_topics"))
    except (TypeError, ValueError):
        raise ValueError("The SBIR settings: the most topics is a whole number, from 1") from None
    if not 1 <= most <= MAX_TOPICS:
        raise ValueError(f"The SBIR settings: the most topics is a whole number from 1 to {MAX_TOPICS}")
    codes, skipped = words_of(raw, "agencies"), []   # the setting's list, while the organization has no Agency record; none: every agency
    if rows := every(nova, "Agency"):
        live = sorted((r["fields"] for r in rows if not r["finished"] and not r["fields"].get("part_of")), key=lambda r: str(r.get("name") or "").casefold())
        if not live:
            raise ValueError("Every agency is archived, so there is none to ask for topics: add an agency, or bring one back")
        codes = [" ".join(str(r.get("identifier") or "").split()) for r in live]
        skipped = [" ".join(str(r.get("name") or "").split()) for r, c in zip(live, codes) if not c]
        codes = [c for c in codes if c]
        if not codes:
            raise ValueError("None of the agencies has a code, so there is none to ask for topics: give each agency its code (DOE, NSF, NASA)")
    return {"agencies": codes, "agencies_skipped": skipped, "programs": [p.upper() for p in words_of(raw, "programs")],
            "keywords": words_of(raw, "keywords"), "max_topics": most}


def held_keys(nova, ref):
    out = set()
    for b in every(nova, "SbirBatch"):
        if b["ref"] == ref:
            continue
        for r in b["fields"].get("topics") or []:
            number = str(r.get("topic_number") or "")
            out.add((str(r.get("solicitation_number") or ""), number))
            if r.get("link"):
                out.add((str(r["link"]), number))
    return out


def narrowed_words(cfg: dict) -> str:
    def part(label, words, every, most=8):
        shown = ", ".join(words[:most]) + (f" and {len(words) - most} more" if len(words) > most else "")
        return f"{label}: {shown or every}"
    parts = [part("Agencies", cfg["agencies"], "all"), part("Programs", cfg["programs"], "all"), part("Keywords", cfg["keywords"], "any")]
    if cfg.get("agencies_skipped"):   # no code to ask SBIR.gov for: it is left out, said here, never asked by its full name
        parts.append("Not asked, no code: " + ", ".join(cfg["agencies_skipped"][:6]) + (" and more" if len(cfg["agencies_skipped"]) > 6 else ""))
    return " · ".join(parts)[:400]


def build(nova, ref, cfg, narrowed):
    rows = rows_of(narrowed)
    held, pages = held_keys(nova, ref), own_pages(narrowed)
    keys = [(r.get("solicitation_number", ""), r["topic_number"]) for r in rows]
    fresh = [r for r, key in zip(rows, keys) if key not in held and (pages.get(key), key[1]) not in held]
    left_out = len(rows) - len(fresh)
    if len(fresh) > cfg["max_topics"]:
        left_out += len(fresh) - cfg["max_topics"]
        fresh = fresh[:cfg["max_topics"]]
    kept = {(r.get("solicitation_number", ""), r["topic_number"]) for r in fresh}
    snapshot = []
    for s in narrowed:
        topics = [t for t in s["solicitation_topics"] if topic_key(s, t) in kept]
        if topics:
            snapshot.append({**s, "solicitation_topics": topics})
    return {"rows": fresh, "snapshot": snapshot, "left_out": left_out, "narrowed": narrowed_words(cfg)}


def run(input, nova):
    rec = input["record"]
    ref, fields = rec["ref"], rec["fields"]
    try:
        cfg = settings(input, nova)
        sols = read_export(nova, ref)
        try:
            built = build(nova, ref, cfg, narrow(cfg, sols, by_agency=True))
        except ValueError:
            raise
        except Exception:
            raise ValueError("the attached export has a shape Nova cannot read: export JSON or CSV from SBIR.gov again") from None
        if not built["rows"]:
            raise ValueError("The export holds no new topics for the agencies, programs and words the organization follows"
                             + (f" ({built['left_out']} matched, and another batch has them already)" if built["left_out"] else "")
                             + ". Attach another export, or choose Release without topics.")
    except ValueError as why:
        return {"refuse": str(why)}
    period, number = str(fields.get("period") or "month"), int(fields.get("run") or 0)
    topics, left = len(built["rows"]), built["left_out"]
    return {"set": {"topics": built["rows"], "topic_count": topics, "left_out": left, "narrowed_to": built["narrowed"], "fetch_failures": 0,
                    "snapshot": {"name": f"sbir-{period}{f'-{number}' if number else ''}-topics.json",
                                 "text": json.dumps(built["snapshot"], indent=1)}},
            "output": {"summary": f"Read the export: {topics} new topic(s){', ' + str(left) + ' left out' if left else ''}."}}
