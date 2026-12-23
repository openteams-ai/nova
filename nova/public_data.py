"""A small read-only MCP server (stdio) over public award and paper data, for an agent with internet access.

``web_fetch`` reads only an address the agent has already seen, and only with a GET, so it cannot ask a search service
a question. This server asks for it, and answers in short text. An overlay approves it as any outside server
(``internet.mcp``, docs/customizing.md), with the command ``["python", "-m", "nova.public_data"]``:

    awards_search         contracts and grants the United States government has made (USAspending)
    nih_projects_search   research projects the National Institutes of Health fund (NIH RePORTER)
    grants_search         grant opportunities, open or past (Grants.gov)
    papers_search         research papers (OpenAlex, or arXiv)

It is a program of its own, started for each call with an environment of PATH and HOME (``nova/mcp_client.py``): it has
no hub, no database, no secret. What it holds to:

* It reaches the hosts of :data:`SERVICES` and no others, over https, one request a call, at the address that was
  checked to be public (the rules and the connection of ``nova/internet.py``). A redirect is never followed. A reply
  over :data:`MAX_BYTES` and one slower than :data:`DEADLINE` seconds are refused.
* The request says nothing of who asks: a generic user agent, no key, no email address (some of these services invite
  one). The search words do go to the service, as with any web search.
* What a service sends is not trusted. Of a record, only the fields named here are read. Their text loses its markup,
  its invisible characters and any web address in it, so the only addresses in an answer are the records' own public
  pages, built here from an id of the expected form. A service's error text and its notices are never passed on: a
  failure is said in this file's words.
* An answer is at most :data:`MAX_RESULTS` records and :data:`BUDGET` characters, whole records only, so that it fits
  the least room a step gives one result (``web_access.LIMIT``).
"""

from __future__ import annotations

import html
import http.client
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from urllib.parse import quote, urlencode, urlsplit

from . import clock, internet

SERVICES = {"usaspending": "https://api.usaspending.gov", "nih": "https://api.reporter.nih.gov",
            "grants": "https://api.grants.gov", "openalex": "https://api.openalex.org",
            "arxiv": "https://export.arxiv.org"}
NAMES = {"usaspending": "USAspending", "nih": "NIH RePORTER", "grants": "Grants.gov", "openalex": "OpenAlex",
         "arxiv": "arXiv"}
DEADLINE = 50.0  # seconds for the one request, name lookup to last byte (``mcp_client.call_tool`` gives a call 60)
IDLE = 45.0  # seconds a service may send nothing: a wide USAspending search can take half a minute to begin
MAX_BYTES = 5_000_000  # a reply bigger than this is refused
MAX_LINE = 1_000_000  # bytes of one message on stdin
MAX_RESULTS = 25
RESULTS = 10  # records given when the call does not say
BUDGET = 7_300  # characters of the records in one answer (the line above them is short)
MAX_RECORD = 1_500  # characters of one record, however few there are
FIRST_YEAR = 1950
USASPENDING_FROM = "2007-10-01"  # the earliest date its search takes
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


class Problem(Exception):
    """The call cannot be answered. Its words are this file's own, for the agent to read."""


# ----------------------------------------------------------------------------------------------- the one request
def _ask(name: str, path: str, *, params: dict | None = None, body: dict | None = None) -> bytes:
    """The bytes the service ``name`` answers with: a POST of ``body`` as JSON, else a GET. One request."""
    who, base = NAMES[name], SERVICES[name]
    at = urlsplit(base)
    data = None if body is None else json.dumps(body, separators=(",", ":")).encode()
    guard = internet._Guard(DEADLINE)
    conn = None
    try:
        if at.scheme != "https" and (at.hostname, at.port) not in internet._TEST_REACHABLE:
            raise internet.Blocked("only https is used")
        scheme, host, port, target, addresses = internet._check(
            base + path + ("?" + urlencode(params) if params else ""), {"allow_domains": [at.hostname]},
            timeout=DEADLINE)
        conn = (internet._Secure if scheme == "https" else internet._Plain)(
            host, port, addresses, guard, min(IDLE, DEADLINE))
        conn.putrequest("GET" if data is None else "POST", target, skip_accept_encoding=True)
        for key, value in {"User-Agent": internet.USER_AGENT, "Accept": "application/json, application/atom+xml;q=0.9",
                           "Accept-Encoding": "identity", "Connection": "close",
                           **({} if data is None else {"Content-Type": "application/json",
                                                       "Content-Length": str(len(data))})}.items():
            conn.putheader(key, value)
        conn.endheaders(data)
        resp = conn.getresponse()
        if resp.status == 429:
            raise Problem(f"{who} takes no more searches from here for now. Go on without it, or try again later.")
        if 300 <= resp.status < 400:
            raise Problem(f"{who} answered with a redirect, which is not followed. Go on without it.")
        if resp.status != 200:  # never its own words: they are the service's, and may speak to the agent
            hint = ("Try simpler words or fewer limits." if resp.status in (400, 404, 422)
                    else "Go on without it, or try later.")
            raise Problem(f"{who} refused the search (HTTP {resp.status}). {hint}")
        raw, more = internet._read(resp, MAX_BYTES, guard)
        if more:
            raise Problem(f"{who}'s answer is larger than the {MAX_BYTES:,} bytes read. Ask for fewer.")
        return raw
    except (internet.InternetError, OSError, http.client.HTTPException) as exc:
        slow = guard.timed_out or guard.left() <= 0 or isinstance(exc, TimeoutError)
        if isinstance(exc, internet.InternetError) and not slow:
            raise Problem(f"{who} could not be read: {exc}.") from None
        raise Problem(f"{who} {'did not answer in time' if slow else 'could not be reached'}. "
                      f"Go on without it, or try later.") from None
    finally:
        if conn is not None:
            conn.close()
        guard.done()


def _json(raw: bytes) -> dict:
    doc = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(doc, dict):
        raise ValueError("not an object")
    return doc


# ----------------------------------------------------------------------------------------------- words
_TAG = re.compile(r"</?[A-Za-z][^<>]{0,200}>")
_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]{0,20}://\S*|\bwww\.\S+", re.I)


def _plain(value, limit: int = 4_000) -> str:
    """A service's text on one line: no markup, no invisible or control characters, no web address."""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    text = html.unescape(str(value)[:limit * 4])
    text = "".join(" " if c.isspace() else c for c in text if c.isspace() or unicodedata.category(c)[0] != "C")
    text = _ADDRESS.sub("(address left out)", _TAG.sub("", text))
    return " ".join(text.split())[:limit]


def _cut(text: str, room: int) -> str:
    return text if len(text) <= room else text[:max(room - 3, 0)].rstrip() + "..." if room > 3 else ""


def _money(value) -> str:
    return f"${value:,.0f}" if isinstance(value, (int, float)) and not isinstance(value, bool) else ""


def _day(value) -> str:
    """The date of ``2024-09-01T00:00:00`` or ``09/01/2024``, else nothing."""
    text = str(value or "")
    if m := re.match(r"(\d{4}-\d\d-\d\d)", text):
        return m[1]
    m = re.fullmatch(r"(\d\d)/(\d\d)/(\d{4})", text)
    return f"{m[3]}-{m[1]}-{m[2]}" if m else ""


def _span(start, end) -> str:
    a, b = _day(start), _day(end)
    return f"{a} to {b}" if a and b else f"from {a}" if a else f"until {b}" if b else ""


def _page(form: str, value, before: str, after: str = "") -> str:
    """The record's public page, built from an id that has the form expected, else nothing."""
    return before + quote(str(value), safe="/-_.") + after if re.fullmatch(form, str(value or "")) else ""


def _record(title, facts: list, page: str, text="") -> dict:
    return {"title": _plain(title) or "(no title)", "facts": [f for f in facts if f], "page": page, "text": _plain(text)}


def _answer(head: str, records: list[dict]) -> str:
    """The records under one line that says what they are, each with an even share of the room, whole ones only."""
    share = min(BUDGET // max(len(records), 1) - 2, MAX_RECORD)
    out, used = [], 0
    for n, r in enumerate(records, 1):
        facts = _cut("; ".join(r["facts"]), max(share // 3, 100))
        fixed = len(facts) + len(r["page"]) + 16
        room = max(share - fixed, 40)
        title = _cut(r["title"], min(room, 200) if r["text"] else room)
        lines = [f"{n}. {title}", f"   {facts}" if facts else "", f"   {r['page'] or 'no public page is given'}"]
        left = room - len(title) - 5
        if r["text"] and left >= 60:
            lines.append(f"   {_cut(r['text'], left)}")
        block = "\n".join(x for x in lines if x)
        if used + len(block) + 1 > BUDGET:
            head += f" Only the first {n - 1} fit here: ask for fewer."
            break
        out.append(block)
        used += len(block) + 1
    return "\n".join([head, *out])


def _head(source: str, shown: int, total=None, more: bool = False) -> str:
    if isinstance(total, int) and not isinstance(total, bool) and total > shown:
        return f"{source}: {shown} of {total:,} found."
    return f"{source}: {shown} found{', and there are more' if more else ''}."


# ----------------------------------------------------------------------------------------------- the tools
def awards_search(a: dict) -> str:
    grants = a.get("kind") == "grants"
    words = [w.strip() for w in re.split(r"\s+OR\s+", a["query"]) if w.strip()]
    if not words or any(len(w) < 3 for w in words):
        raise Problem("query: each phrase needs at least 3 characters.")
    filters: dict = {"keywords": words[:10],
                     "award_type_codes": ["02", "03", "04", "05", "F001", "F002"] if grants else ["A", "B", "C", "D"]}
    if a.get("description"):
        filters["description"] = a["description"]
    if a.get("recipient"):
        filters["recipient_search_text"] = [a["recipient"]]
    if a.get("agency"):  # a department, or an agency in one: either matches, and a name that is neither matches nothing
        filters["agencies"] = [{"type": "awarding", "tier": t, "name": a["agency"]} for t in ("toptier", "subtier")]
    if a.get("from_year") or a.get("to_year"):
        first, last = _years(a)
        filters["time_period"] = [{"start_date": max(f"{first}-01-01", USASPENDING_FROM), "end_date": f"{last}-12-31",
                                   "date_type": "new_awards_only"}]
    fields = ["Award ID", "Recipient Name", "Award Amount", "Description", "Awarding Agency", "Awarding Sub Agency",
              "Start Date", "End Date", "generated_internal_id"]
    doc = _json(_ask("usaspending", "/api/v2/search/spending_by_award/", body={
        "filters": filters, "fields": fields, "limit": a["limit"], "page": 1, "order": "desc",
        "sort": "Award Amount" if a.get("order") == "largest" else "Start Date"}))
    records = []
    for r in doc["results"][:a["limit"]]:
        agency, sub = _plain(r.get("Awarding Agency"), 80), _plain(r.get("Awarding Sub Agency"), 80)
        records.append(_record(r.get("Description"), [
            _plain(r.get("Award ID"), 40), _money(r.get("Award Amount")), _span(r.get("Start Date"), r.get("End Date")),
            "to " + (_plain(r.get("Recipient Name"), 80) or "a recipient not named"),
            agency + (f", {sub}" if sub and sub != agency else "")],
            _page(r"[A-Za-z0-9_.\-]{1,150}", r.get("generated_internal_id"), "https://www.usaspending.gov/award/")))
    if not records:
        return ("USAspending: nothing found. Each phrase is matched as written, words in that order: try a shorter one, "
                "the agency's full official name, the other kind (contracts or grants) or fewer limits.")
    more = (doc.get("page_metadata") or {}).get("hasNext") is True
    return _answer(_head(f"USAspending, {'grants' if grants else 'contracts'}", len(records), more=more), records)


def nih_projects_search(a: dict) -> str:
    criteria: dict = {"advanced_text_search": {"operator": "and", "search_field": "projecttitle,abstracttext,terms",
                                               "search_text": a["query"]}}
    if a.get("from_year") or a.get("to_year"):
        first, last = _years(a)
        criteria["fiscal_years"] = list(range(max(first, 1985), last + 1))
    if a.get("activity_codes"):
        criteria["activity_codes"] = [c.upper() for c in a["activity_codes"]]
    if a.get("organization"):
        criteria["org_names"] = [a["organization"]]
    doc = _json(_ask("nih", "/v2/projects/search", body={
        "criteria": criteria, "offset": 0, "limit": a["limit"],
        "include_fields": ["ApplId", "ProjectNum", "CoreProjectNum", "ProjectTitle", "AbstractText", "Organization",
                           "ContactPiName", "AwardAmount", "FiscalYear", "ProjectStartDate", "ProjectEndDate",
                           "AgencyIcAdmin"]}))
    records, seen = [], set()
    for r in doc["results"][:a["limit"]]:
        core = r.get("core_project_num") or r.get("appl_id")
        if core in seen:  # a project is listed once for each year it was paid in
            continue
        seen.add(core)
        money, year = _money(r.get("award_amount")), _plain(r.get("fiscal_year"), 4)
        records.append(_record(r.get("project_title"), [
            _plain(r.get("project_num"), 40), money + (f" in {year}" if money and year else ""),
            _span(r.get("project_start_date"), r.get("project_end_date")),
            _plain((r.get("organization") or {}).get("org_name"), 80), _plain(r.get("contact_pi_name"), 60),
            _plain((r.get("agency_ic_admin") or {}).get("name"), 90)],
            _page(r"\d{1,12}", r.get("appl_id"), "https://reporter.nih.gov/project-details/"), r.get("abstract_text")))
    if not records:
        return "NIH RePORTER: nothing found. Every word must be in the project: try fewer words or fewer limits."
    return _answer(_head("NIH RePORTER", len(records), (doc.get("meta") or {}).get("total")), records)


def grants_search(a: dict) -> str:
    past = a.get("status") == "all"
    doc = _json(_ask("grants", "/v1/api/search2", body={
        "keyword": a["query"], "rows": a["limit"],
        "oppStatuses": "forecasted|posted" + ("|closed|archived" if past else "")}))
    data = doc["data"]
    records = [_record(r.get("title"), [
        _plain(r.get("number"), 60), _plain(r.get("oppStatus"), 20),
        " ".join(x for x in (f"opened {_day(r.get('openDate'))}" if _day(r.get("openDate")) else "",
                             f"closes {_day(r.get('closeDate'))}" if _day(r.get("closeDate")) else "") if x),
        _plain(r.get("agency"), 90)],
        _page(r"\d{1,12}", r.get("id"), "https://www.grants.gov/search-results-detail/"))
        for r in data["oppHits"][:a["limit"]]]
    if not records:
        return "Grants.gov: nothing found. Try fewer words" + ("." if past else ", or status all for past ones.")
    return _answer(_head("Grants.gov (amounts are on each page, not in the search)", len(records), data.get("hitCount")),
                   records)


def papers_search(a: dict) -> str:
    return _arxiv(a) if a.get("source") == "arxiv" else _openalex(a)


def _openalex(a: dict) -> str:
    # a comma ends a filter and a bar is an "or" in OpenAlex's own language: the words given carry neither
    words = " ".join(re.sub(r"[,|!:]", " ", a["query"]).split())
    if not words:
        raise Problem("query: give words to search for.")
    parts = [f"title_and_abstract.search:{words}"]
    if a.get("from_year") or a.get("to_year"):
        first, last = _years(a)
        parts += [f"from_publication_date:{first}-01-01", f"to_publication_date:{last}-12-31"]
    doc = _json(_ask("openalex", "/works", params={
        "filter": ",".join(parts), "per-page": a["limit"],
        "select": "id,doi,title,publication_date,type,cited_by_count,authorships,primary_location,"
                  "abstract_inverted_index"}))
    records = []
    for r in doc["results"][:a["limit"]]:
        cited = r.get("cited_by_count")
        people = [(p.get("author") or {}).get("display_name") for p in r.get("authorships") or []]
        venue = ((r.get("primary_location") or {}).get("source") or {}).get("display_name")
        doi, own = str(r.get("doi") or ""), str(r.get("id") or "").rsplit("/", 1)[-1]
        records.append(_record(r.get("title"), [
            own if re.fullmatch(r"W\d{1,15}", own) else "", _day(r.get("publication_date")), _people(people),
            _plain(venue, 80), f"cited {cited:,} times" if isinstance(cited, int) else ""],
            _page(r"10\.\d{4,9}/[A-Za-z0-9()/._;:<>+\-]{1,150}", doi.removeprefix("https://doi.org/"), "https://doi.org/")
            or _page(r"W\d{1,15}", own, "https://openalex.org/"), _abstract(r.get("abstract_inverted_index"))))
    if not records:
        return "OpenAlex: nothing found. Try fewer words, or source arxiv."
    return _answer(_head("OpenAlex", len(records), (doc.get("meta") or {}).get("count")), records)


def _abstract(index) -> str:
    """An abstract from OpenAlex's form of it: each word with the places it stands at."""
    if not isinstance(index, dict):
        return ""
    at = {p: w for w, places in index.items() for p in places if isinstance(p, int)}
    return " ".join(at[p] for p in sorted(at)[:400])


def _people(names: list) -> str:
    names = [n for n in (_plain(x, 40) for x in names) if n]
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def _arxiv(a: dict) -> str:
    # a quoted phrase stays together; every phrase and word must be there. Nothing else of its language gets through.
    words = [w for w in (" ".join(re.findall(r"[\w.\-]+", p or q)) for p, q in
                         re.findall(r'"([^"]*)"|([^\s"]+)', a["query"])) if w and w not in ("AND", "OR", "NOT", "ANDNOT")]
    if not words:
        raise Problem("query: give words to search for.")
    ask = " AND ".join(f'all:"{w}"' for w in words[:12])
    if a.get("from_year") or a.get("to_year"):
        first, last = _years(a)
        ask += f" AND submittedDate:[{first}01010000 TO {last}12312359]"
    text = _ask("arxiv", "/api/query", params={"search_query": ask, "max_results": a["limit"],
                                               "sortBy": "relevance"}).decode("utf-8", "replace")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:  # a feed has neither, and an entity can be made to grow
        raise ValueError("not a plain feed")
    atom = "{http://www.w3.org/2005/Atom}"
    feed = ET.fromstring(text)
    if feed.tag != f"{atom}feed":  # a page in its place is not "nothing found"
        raise ValueError("not a feed")
    records = []
    for e in feed.findall(f"{atom}entry")[:a["limit"]]:
        own = str(e.findtext(f"{atom}id") or "").rpartition("/abs/")[2]
        page = _page(r"[a-z\-A-Z.]{0,20}/?\d[\d.]{3,12}(v\d{1,3})?", own, "https://arxiv.org/abs/")
        if page:  # an error comes back as an entry too, with no paper's id
            records.append(_record(e.findtext(f"{atom}title"), [
                own, _day(e.findtext(f"{atom}published")),
                _people([p.findtext(f"{atom}name") for p in e.findall(f"{atom}author")])],
                page, e.findtext(f"{atom}summary")))
    if not records:
        return "arXiv: nothing found. Every word must be there: try fewer."
    total = feed.findtext("{http://a9.com/-/spec/opensearch/1.1/}totalResults") or ""
    return _answer(_head("arXiv (not peer reviewed)", len(records), int(total) if total.isdigit() else None), records)


# ----------------------------------------------------------------------------------------------- what a call may say
def _words(what: str, longest: int = 200) -> dict:
    return {"type": "string", "description": what, "minLength": 2, "maxLength": longest}


_LIMIT = {"type": "integer", "description": f"How many, at most ({RESULTS} if left out). Fewer give more text on each.",
          "minimum": 1, "maximum": MAX_RESULTS}


def _between(what: str) -> dict:
    return {"from_year": {"type": "integer", "description": f"{what} in this year or later.", "minimum": FIRST_YEAR,
                          "maximum": 2100},
            "to_year": {"type": "integer", "description": f"{what} in this year or earlier.", "minimum": FIRST_YEAR,
                        "maximum": 2100}}


# name -> (what it does, what it takes). ``query`` is always needed; ``web_access`` shows 600 characters of what it does.
TOOLS = {
    "awards_search": (
        "Search contracts and grants the United States government has made (USAspending): what for, amount, dates, "
        "recipient, agency and the award's public page. Phrases are matched exactly, so keep them to one to three words. "
        "Read this result, not the page: the page is drawn by a script and web_fetch gets nothing from it.",
        {"query": _words("A short phrase found anywhere in the award (its text, recipient, number or industry), such as a "
                         "programme's name. Several, any of which may match, are joined with OR."),
         "description": _words("A second short phrase that must also be in the award's description, such as the technology.",
                               100),
         "kind": {"type": "string", "enum": ["contracts", "grants"], "description": "contracts if left out."},
         "agency": _words("The awarding department or agency by its full official name: Department of the Navy, National "
                          "Science Foundation.", 100),
         "recipient": _words("Part of the name of who received it.", 100),
         **_between("Awarded"),
         "order": {"type": "string", "enum": ["newest", "largest"], "description": "newest if left out."},
         "limit": _LIMIT}),
    "nih_projects_search": (
        "Search research projects funded by the National Institutes of Health (NIH RePORTER): title, amount, dates, "
        "organization, lead researcher, the start of the abstract and the project's public page. Every word must be there. "
        "Read this result, not the page: the page is drawn by a script and web_fetch gets nothing from it.",
        {"query": _words("Words that must all be in the project's title, abstract or terms. Quote a phrase."),
         "activity_codes": {"type": "array", "items": {"type": "string", "pattern": "^[A-Za-z0-9]{3}$"}, "maxItems": 10,
                            "description": "Only projects of these NIH activity codes, such as R01 or R43."},
         "organization": _words("Part of the name of the funded organization.", 100),
         **_between("Funded"), "limit": _LIMIT}),
    "grants_search": (
        "Search grant opportunities of the United States government (Grants.gov): title, number, status, dates, agency "
        "and the public page, which has the amounts. These are calls for applications, not awards made.",
        {"query": _words("Words to search for."),
         "status": {"type": "string", "enum": ["open", "all"],
                    "description": "open: forecast and posted (if left out). all: closed and archived ones too."},
         "limit": _LIMIT}),
    "papers_search": (
        "Search research papers: title, authors, date, journal, times cited, the start of the abstract and the paper's page. "
        "openalex covers all fields and publishers; arxiv covers preprints in physics, computing, mathematics and "
        "engineering, whose pages web_fetch can read. A publisher's page often cannot be read.",
        {"query": _words("Words that must be in the paper's title or abstract. Quote a phrase."),
         "source": {"type": "string", "enum": ["openalex", "arxiv"], "description": "openalex if left out."},
         **_between("Published"), "limit": _LIMIT}),
}


def listing() -> list[dict]:
    return [{"name": n, "description": what, "annotations": {"readOnlyHint": True},
             "inputSchema": {"type": "object", "properties": takes, "required": ["query"], "additionalProperties": False}}
            for n, (what, takes) in TOOLS.items()]


def _years(a: dict) -> tuple[int, int]:
    first, last = a.get("from_year") or FIRST_YEAR, a.get("to_year") or clock.real().year
    if first > last:
        raise Problem(f"from_year {first} is after {last}.")
    return first, last


def _checked(name: str, args) -> dict:
    """The arguments as the tool takes them, or a Problem that says which one is wrong and how."""
    takes = TOOLS[name][1]
    if not isinstance(args, dict):
        raise Problem("the arguments are a table of values.")
    unknown = sorted(str(k)[:40] for k in set(args) - set(takes))
    if unknown:
        raise Problem(f"{name} does not take {', '.join(unknown[:5])}. It takes {', '.join(takes)}.")
    out = {}
    for key, says in takes.items():
        value = args.get(key)
        if value is None or value == "" or value == []:
            continue
        kind = says["type"]
        if kind == "integer":
            if isinstance(value, bool) or not isinstance(value, int) or not says["minimum"] <= value <= says["maximum"]:
                raise Problem(f"{key} is a whole number from {says['minimum']} to {says['maximum']}.")
        elif kind == "array":
            if not isinstance(value, list) or len(value) > says["maxItems"] or not all(
                    isinstance(v, str) and re.fullmatch(says["items"]["pattern"], v) for v in value):
                raise Problem(f"{key} is a list of at most {says['maxItems']} codes of three letters and digits.")
        elif not isinstance(value, str):
            raise Problem(f"{key} is text.")
        elif "enum" in says:
            if value not in says["enum"]:
                raise Problem(f"{key} is {' or '.join(says['enum'])}.")
        else:
            value = " ".join("".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in value).split())
            if not says["minLength"] <= len(value) <= says["maxLength"]:
                raise Problem(f"{key} is {says['minLength']} to {says['maxLength']} characters.")
        out[key] = value
    if "query" not in out:
        raise Problem("query is needed: the words to search for.")
    return {"limit": RESULTS, **out}


def call(name: str, args) -> tuple[str, bool]:
    """``(text, is_error)`` of one tool call. Whatever goes wrong is said in words."""
    try:
        return globals()[name](_checked(name, args)), False
    except Problem as exc:
        return str(exc), True
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, ET.ParseError):
        return "The service answered in a form this tool does not read. Go on without it.", True


# ----------------------------------------------------------------------------------------------- the server
def answer(msg: dict) -> dict | None:
    """The reply to one JSON-RPC message, or None for a notification."""
    if "id" not in msg:
        return None
    reply = {"jsonrpc": "2.0", "id": msg["id"]}
    method, params = msg.get("method"), msg.get("params") if isinstance(msg.get("params"), dict) else {}
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {**reply, "result": {"protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
                                    "capabilities": {"tools": {}}, "serverInfo": {"name": "public-data", "version": "1"}}}
    if method == "ping":
        return {**reply, "result": {}}
    if method == "tools/list":
        return {**reply, "result": {"tools": listing()}}
    if method == "tools/call":
        if params.get("name") not in TOOLS:
            return {**reply, "error": {"code": -32602, "message": "no such tool"}}
        text, bad = call(params["name"], params.get("arguments") or {})
        return {**reply, "result": {"content": [{"type": "text", "text": text}], "isError": bad}}
    return {**reply, "error": {"code": -32601, "message": "no such method"}}


def main() -> None:
    while line := sys.stdin.buffer.readline(MAX_LINE + 1):
        if len(line) > MAX_LINE:
            return
        try:
            msg = json.loads(line)
        except (ValueError, RecursionError):
            continue
        out = answer(msg) if isinstance(msg, dict) else None
        if out is not None:
            sys.stdout.buffer.write(json.dumps(out).encode() + b"\n")
            sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
