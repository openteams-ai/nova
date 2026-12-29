"""Where the topics come from: the file the Download button on SBIR.gov's topic search gives (a CSV with a topic on each row),
SBIR.gov's public API (a page at a time, no key) and an export a person attaches (that file, or JSON in the API's own shape),
made into the same thing, a list of solicitations with their topics,
then filtered by the organization's settings and made into the rows of a batch.

Everything here is words a stranger wrote: it is cleaned and cut as it comes in (``lib.config.plain`` / ``block``), every
address is kept only if it is an http or https one, and nothing is run or followed."""

import csv
import io
import json
import re
from datetime import date, datetime

DESCRIPTION_CAP = 20000     # characters of one topic's description kept; a longer one is cut and says so (config.cut_marked)
TITLE_CAP = 300
EXPORT_CAP = 20 * 1024 * 1024   # an export is read whole: it is at most what a file may be
_SKIP = {"of", "and", "the", "for"}


def _lb():
    """The module\'s own code by name (``config``, ``source``...)."""
    return lib   # noqa: F821


# ------------------------------------------------------------------------------------------------------ the API
def connect(hub, cfg: dict, actor: dict | None = None):
    """The hub's outside client for SBIR.gov: public (no key, no Authorization header, never a post)."""
    return hub.outside("sbir-gov", base=cfg["api"], public=True, actor=actor)


SITE = "https://www.sbir.gov"        # the website whose topic search has the Download button
TOPICS_PAGE = "/topics"              # the page holding that search form; the form posts to itself


def connect_site(hub, cfg: dict, actor: dict | None = None):
    """The hub's outside client for SBIR.gov's website: public, and allowed to submit the one form on its topic search page (the
    search whose Download button gives the CSV). Nothing else is ever posted."""
    return hub.outside("sbir-gov-site", base=cfg.get("site") or SITE, public=True, forms=(TOPICS_PAGE,), actor=actor)


def export_fields(cfg: dict) -> dict:
    """What the topic search is asked: the open topics, of the agencies the organization follows (a checkbox each), and of its
    program when it follows exactly one (the form's choice is one of SBIR or STTR). Words are matched after, here, not asked."""
    fields = {"status": "Open"}
    for code in cfg.get("agencies") or []:
        fields[f"agency[{code}]"] = code
    if len(cfg.get("programs") or []) == 1:
        fields["program"] = cfg["programs"][0]
    return fields


def fetch_export(client, cfg: dict) -> list[dict]:
    """The open topics from SBIR.gov's website: the topic search's Download button pressed (``submit_form``), its CSV read by
    ``parse_export``. Anything but a 200 is a failure, said in words."""
    status, _headers, raw = client.submit_form(TOPICS_PAGE, fields=export_fields(cfg), button=("op", "Download"))
    if status != 200:
        raise RuntimeError(f"its topic search answered {status} to the download")
    try:
        return parse_export(raw, "topics.csv")
    except ValueError:   # its words are for a person who attached a file
        raise RuntimeError("its Download button did not give a file of topics") from None


def fetch_page(client, agency: str, start: int, rows: int) -> list[dict]:
    """One page of open solicitations: ``rows`` of them from ``start``, for ``agency`` (all, when it is empty). The
    answer is a list of solicitations in the API's own shape; anything else is a failure, said in words."""
    params = {"open": 1, "rows": int(rows), "start": int(start)}
    if agency:
        params["agency"] = agency
    status, _headers, body = client.get("/solicitations", params)
    if status != 200:
        raise RuntimeError(f"it answered {status} for the open solicitations")
    return solicitations_in(body, "its answer")


def solicitations_in(body, what: str) -> list[dict]:
    """The list of solicitations in a parsed JSON ``body``: a list, or an object holding one under ``solicitations`` or
    ``results``. Anything else is refused, in words."""
    if isinstance(body, dict):
        for key in ("solicitations", "results"):
            if isinstance(body.get(key), list):
                body = body[key]
                break
    if not isinstance(body, list) or not all(isinstance(s, dict) for s in body):
        raise ValueError(f"{what} is not a list of solicitations (a list, or an object with the list under "
                         f"\"solicitations\" or \"results\")")
    return body


# --------------------------------------------------------------------------------------------------- the export
CSV_NEEDS = ("topic_number",)
CSV_FIELDS = ("topic_number", "topic_title", "topic_description", "sbir_topic_link", "solicitation_number",
              "solicitation_title", "agency", "branch", "program", "phase", "close_date", "release_date", "open_date",
              "solicitation_agency_url", "current_status", "solicitation_year")
HEADER_ALIASES = {"sbirtopiclink": "sbir_topic_link",       # SBIRTopicLink, whose words are not apart
                  "solicitation_status": "current_status"}   # the API's name for "Solicitation Status"
# what a row says of its solicitation, after the number and the title: the solicitation's own fields, copied onto the solicitation
SOLICITATION_FIELDS = ("agency", "branch", "program", "phase", "close_date", "release_date", "open_date", "solicitation_agency_url",
                       "solicitation_year", "current_status")
# with no solicitation number, rows are one solicitation when they agree on all of these (the file has no number or title column)
_SAME_SOLICITATION = ("agency", "program", "phase", "close_date", "release_date", "open_date", "solicitation_agency_url")


def header_name(raw) -> str:
    """A CSV header as the column it names: case, spacing and punctuation do not matter (``Topic Number``, ``topic_number`` and
    ``TOPIC-NUMBER`` are one column), and ``SBIRTopicLink`` is ``sbir_topic_link``."""
    name = re.sub(r"[^a-z0-9]+", "_", str(raw or "").casefold()).strip("_")
    return HEADER_ALIASES.get(name, name)


def parse_export(data: bytes, name: str = "") -> list[dict]:
    """The solicitations an attached export holds. JSON in the API's shape (a list, or an object with a list under
    ``solicitations`` or ``results``), or a CSV with a topic on each row and a header naming its columns: the file the Download
    button on SBIR.gov's topic search (https://www.sbir.gov/topics) gives ("Topic Title", "Topic Description", "Topic Number",
    Phase, Program, Agency, Branch, "Close Date", "Release Date", "Open Date", "Solicitation Agency URL", "Solicitation Status",
    "Solicitation Year", SBIRTopicLink), or the same names in snake_case (``topic_number``, ``topic_title``, ``topic_description``,
    ``sbir_topic_link``, ``solicitation_number``, ``solicitation_title``, ``agency``, ``branch``, ``program``, ``phase``,
    ``close_date``, ``release_date``, ``open_date``, ``solicitation_agency_url``, ``current_status``, ``solicitation_year``). Headers are read ignoring case and spacing. A row with no solicitation number is grouped with the rows that
    agree with it on agency, program, phase and dates (see ``_group``). Anything else is refused, in words."""
    if not data:
        raise ValueError("the export is empty")
    if len(data) > EXPORT_CAP:
        raise ValueError("the export is too large to read here")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("the export is not text (it is not UTF-8): use the Download button on SBIR.gov's topic search "
                         "(https://www.sbir.gov/topics), or export JSON or CSV from SBIR.gov") from None
    lead = text.lstrip()[:1]
    if lead in ("[", "{"):
        try:
            body = json.loads(text)
        except (ValueError, RecursionError):   # not JSON, or nested so deep that reading it would not end
            raise ValueError("the export looks like JSON but does not read as JSON: export it again from SBIR.gov") from None
        return solicitations_in(body, "the export")
    reader = csv.DictReader(io.StringIO(text))
    head = [header_name(h) for h in (reader.fieldnames or []) if h is not None]
    if not text.strip() or not all(n in head for n in CSV_NEEDS):
        raise ValueError("this is not an SBIR export Nova can read: use the Download button on SBIR.gov's topic search "
                         "(https://www.sbir.gov/topics) to get the file, or attach JSON in the shape the SBIR.gov API gives, or a "
                         "CSV with a header row naming the topic_number column (and topic_title, topic_description, "
                         "sbir_topic_link, solicitation_number, solicitation_title, agency, branch, program, phase, "
                         "close_date) and one topic on each row")
    reader.fieldnames = [header_name(h) if h is not None else h for h in reader.fieldnames]
    try:
        rows = list(reader)
    except csv.Error as exc:
        raise ValueError(f"the export does not read as CSV ({_lb().config.plain(exc, 100)}): export it again from SBIR.gov") from None
    return _group(rows)


def _group(rows: list[dict]) -> list[dict]:
    """CSV rows (a topic each, headers already named by ``header_name``) as solicitations with topics. Rows with a solicitation
    number are grouped by it (and the title). Rows without one (SBIR.gov's own file has none) are grouped by what they say of their
    solicitation: agency, program, phase, close, release and open dates and the agency's address; rows that differ in any of
    these never share a solicitation. Such a solicitation is given a number made of its agency, program and close date
    (``NSF BOTH 2027-01-20``, with `` #2``... when two others read the same) so that each topic is still named once, by it and the
    topic's own number, and the same topic number under two solicitations stays two rows."""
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
    """A solicitation's number when its file gave none: its agency, program and close date, and `` #2``, `` #3``... when
    another solicitation of the file has the same."""
    close = day_of(sol.get("close_date")) or " ".join(str(sol.get("close_date") or "").split())
    base = " ".join(w for w in (sol.get("agency"), sol.get("program"), close) if w) or "SOLICITATION"
    number, n = base, 1
    while number in taken:
        n += 1
        number = f"{base} #{n}"
    return number


# ---------------------------------------------------------------------------------------------------- filtering
def _initials(name: str, skip: bool) -> str:
    return "".join(w[0] for w in re.findall(r"[A-Za-z]+", name) if not (skip and w.lower() in _SKIP)).upper()


def agency_matches(wanted: list[str], agency: str) -> bool:
    """Whether an agency (as an export names it: ``Department of Energy`` or ``DOE``) is one the organization follows (``DOE``).
    Nothing listed follows every agency."""
    if not wanted:
        return True
    name = " ".join(str(agency or "").split()).casefold()
    codes = {name, _initials(name, False).casefold(), _initials(name, True).casefold()} - {""}
    return any(w.casefold() in codes or w.casefold() in name.split() for w in wanted)


def program_matches(wanted: list[str], program: str) -> bool:
    """Whether a solicitation's program is one the organization follows (``SBIR``, ``STTR``). A value naming several programs
    (``BOTH``, which SBIR.gov's file uses for SBIR and STTR, or ``SBIR/STTR``) matches any of them. Nothing listed follows every
    program."""
    if not wanted:
        return True
    value = " ".join(str(program or "").split()).upper()
    names = {value} | {p for p in re.split(r"\s*(?:/|,|&|\+|\band\b)\s*", value) if p}
    if "BOTH" in names:
        names |= {"SBIR", "STTR"}
    return bool(names & {w.upper() for w in wanted})


BOTH = {"program": "SBIR and STTR", "phase": "Phase I and II"}


def said(row: dict, key: str) -> str:
    """A topic's or solicitation's ``program`` or ``phase`` as a person reads it: SBIR.gov's file writes ``BOTH`` for either."""
    value = " ".join(str(row.get(key) or "").split())
    return BOTH[key] if value.casefold() == "both" else value


def topic_matches(keywords: list[str], topic: dict) -> bool:
    if not keywords:
        return True
    text = f"{topic.get('topic_title') or ''} {topic.get('topic_description') or ''}".casefold()
    return any(k.casefold() in text for k in keywords)


def day_of(value) -> str | None:
    """A date as the agency wrote it (2026-01-14, 01/14/2026, Jan 14, 2026, with or without a time) as ``2026-01-14``;
    nothing when it is not one."""
    text = _lb().config.plain(value, 40)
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
    """A value as a list of what it holds: anything that is not a list (a stranger's number or text where a list belongs) is none."""
    return value if isinstance(value, list) else []


def narrow(cfg: dict, solicitations: list[dict], *, by_agency: bool) -> list[dict]:
    """The solicitations of the programs the organization follows (and, for an export, its agencies), each with only the topics
    that name one of its keywords, cleaned and cut. A solicitation left with no topic is dropped. The shape stays the API's."""
    cf = _lb().config
    out = []
    for s in solicitations:
        if not isinstance(s, dict):
            continue
        if not program_matches(cfg["programs"], cf.plain(s.get("program"), 20)):
            continue
        if by_agency and not agency_matches(cfg["agencies"], cf.plain(s.get("agency"), 120)):
            continue
        topics = []
        for t in _list(s.get("solicitation_topics")):
            if not isinstance(t, dict) or not cf.plain(t.get("topic_number"), 60) or not topic_matches(cfg["keywords"], t):
                continue
            subs = [{"subtopic_number": cf.plain(x.get("subtopic_number"), 60), "subtopic_title": cf.plain(x.get("subtopic_title"), TITLE_CAP),
                     "subtopic_description": cf.cut_marked(cf.block(x.get("subtopic_description"), 10 ** 7), 2000)}
                    for x in _list(t.get("subtopics")) if isinstance(x, dict)][:20]
            topics.append({"topic_number": cf.plain(t.get("topic_number"), 60), "topic_title": cf.plain(t.get("topic_title"), TITLE_CAP),
                           "branch": cf.plain(t.get("branch"), 120), "topic_description": cf.cut_marked(cf.block(t.get("topic_description"), 10 ** 7), DESCRIPTION_CAP),
                           "sbir_topic_link": cf.web(t.get("sbir_topic_link")), "subtopics": subs})
        if topics:
            out.append({k: (cf.plain(s.get(k), 300) if k != "solicitation_agency_url" else cf.web(s.get(k)))
                        for k in ("solicitation_title", "solicitation_number", "program", "phase", "agency", "branch",
                                  "solicitation_year", "release_date", "open_date", "close_date", "application_due_date",
                                  "occurrence_number", "solicitation_agency_url", "current_status")}
                       | {k: cf.plain(said(s, k), 300) for k in BOTH} | {"solicitation_topics": topics})
    return out


def topic_key(solicitation: dict, topic: dict) -> tuple[str, str]:
    """What names a topic once: its solicitation's number and its own."""
    cf = _lb().config
    return cf.plain(solicitation.get("solicitation_number"), 80), cf.plain(topic.get("topic_number"), 60)


def own_pages(solicitations: list[dict]) -> dict:
    """The address of each topic's own page, by :func:`topic_key`: the one it gives when no other topic gives the same (an address
    that several topics share is a list of them, and names none)."""
    given: dict = {}
    for s in solicitations:
        for t in s.get("solicitation_topics") or []:
            if t.get("sbir_topic_link"):
                given.setdefault(t["sbir_topic_link"], set()).add(topic_key(s, t))
    return {next(iter(keys)): link for link, keys in given.items() if len(keys) == 1}


def row_ids(rows: list[dict]) -> list[str]:
    """What names each row of a batch in a review, parallel to ``rows``: its topic number, or SOLICITATION/TOPIC when another row
    of the batch has the same number (two solicitations may reuse a code), so no assessment is ever copied onto two rows."""
    count: dict = {}
    for r in rows:
        k = str(r.get("topic_number") or "").casefold()
        count[k] = count.get(k, 0) + 1
    return [str(r.get("topic_number") or "") if count[str(r.get("topic_number") or "").casefold()] == 1
            else f"{r.get('solicitation_number') or ''}/{r.get('topic_number') or ''}" for r in rows]


def rows_of(solicitations: list[dict]) -> list[dict]:
    """One row of a batch's topics table for each topic, in order, each once (a topic number repeated in a solicitation is
    one row). ``fit`` and ``reason`` start empty: the review fills them."""
    cf, seen, rows = _lb().config, set(), []
    for s in solicitations:
        for t in s.get("solicitation_topics") or []:
            key = topic_key(s, t)
            if key in seen:
                continue
            seen.add(key)
            rows.append({"topic_number": t["topic_number"], "title": t["topic_title"] or t["topic_number"],
                         "solicitation_number": key[0], "agency": cf.plain(s.get("agency"), 80),
                         "branch": cf.plain(t.get("branch") or s.get("branch"), 120), "program": cf.plain(s.get("program"), 20),
                         "phase": cf.plain(s.get("phase"), 40),
                         "close_date": day_of(s.get("close_date") or s.get("application_due_date")),
                         "link": t.get("sbir_topic_link") or cf.web(s.get("solicitation_agency_url"))})
    return [{k: v for k, v in r.items() if v not in (None, "")} for r in rows]
