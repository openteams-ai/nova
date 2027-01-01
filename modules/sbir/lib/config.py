"""What the organization says about its SBIR work (``organization.sbir``), checked, and the small clean-ups every other part uses.

The organization's table, as an overlay sets it::

    [organization.sbir]
    name = "SBIR"                                     # what the organization calls this work: begins each batch's title ("SBIR topics: December 2026"); "SBIR" when none
    api = "https://api.www.sbir.gov/public/api"       # SBIR.gov's public API (no key)
    agencies = ["DOE", "NSF", "NASA"]                 # only until the organization has an Agency record: then its records (not archived) are the agencies followed
    programs = ["SBIR", "STTR"]                       # empty: both
    keywords = ["open-source", "python", "machine learning"]   # a topic must name one of them; empty: every topic
    max_topics = 30                                   # the most a batch holds
    lead = "priya"                                    # optional: the member who leads each month's review, named by a policy owner when more than one person is in the sbir-lead group (a person who holds sbir-lead); with none named, the one person in that group leads
    space = "SBIR Documents"                          # the space (name or key) each month's batch and the submissions made from it are filed in; made when not there
    templates_space = "SBIR Templates"                # the private space (name or key) the SBIR templates are kept in (the monthly summary template below, and the submission template, the package each submission is made from); made when not there
    topics_folder = "Topics"                          # the names of a month's two folders (Topics and Submissions when none is set)
    submissions_folder = "Submissions"
    summary_template = "SBIR monthly summary template"      # the title of the Word template (a controlled document marked as a template, kept directly in the templates space) a batch's own Word file is made from: its latest released revision, found by title wherever it is kept (see lib/templates.py)

Nothing here reads the network. The agencies followed are the organization's Agency records that are not archived (each by its code, else its
name), once it has any; the setting lists them only until then (a person makes a record for each)."""

import re
import unicodedata
from urllib.parse import urlsplit

DEFAULT_API = "https://api.www.sbir.gov/public/api"
MAX_TOPICS = 200            # the topics table holds at most this many rows
DEFAULT_TOPICS = 30
SBIR_ROLES = ["sbir-lead", "sbir-manager", "sbir-sme", "sbir-analyst"]   # the roles the SBIR spaces (submissions and templates) list as reaching them (and only them)
WORK_ROLES = [*SBIR_ROLES, "sbir-researcher", "sbir-reviewer"]   # the space the month's work is in lists the researcher's and the reviewer's groups too: an agent may not take a step about a record its groups do not reach. Reaching is not reading: the group may view no record of it
NAME = "SBIR"               # begins each batch's title, when the setting names none
SUMMARY_TEMPLATE = "SBIR monthly summary template"      # the Word template a batch's own file is made from, when the organization names none
SPACE = "{name} Documents"   # the space the batches and the submissions sit in, when the organization names none
TEMPLATES_SPACE = "{name} Templates"   # the private space the SBIR templates are kept in, when the organization names none
FOLDERS = {"topics": "Topics", "submissions": "Submissions"}   # the names of a month's two folders, when none is set
PAGE_ROWS = 25              # solicitations asked for at a time (the API allows up to 50)
MIN_ROWS = 5
MAX_PAGES = 40              # pages read for one agency: a loop that never ends is no month's work
FAILURES = 3                # reads that fail in a row before the batch says so and waits for an export
# what is dropped from words that come from outside: every control character and every format character (Unicode
# category Cf: bidi marks and overrides, zero-width spaces, soft hyphens, tag characters, ...), which reorder, hide or
# smuggle what is read. A new line and a tab are kept by ``block``; ``plain`` makes all white space single spaces.
_DROP = ("Cc", "Cf")
PERIOD = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


def plain(text, cap: int) -> str:
    """Words from outside, made safe to keep and show: no control characters or format characters (category Cc or Cf),
    white space as single spaces, cut at ``cap`` characters."""
    out = "".join(" " if c in "\t\r\n  " else c for c in str(text if text is not None else "")
                  if c in "\t\r\n  " or unicodedata.category(c) not in _DROP)
    return " ".join(out.split())[:cap]


def block(text, cap: int) -> str:
    """The same for a longer text that keeps its lines: no control or format characters but a new line and a tab, cut at
    ``cap`` characters."""
    return "".join(c for c in str(text if text is not None else "").replace("\r\n", "\n").replace("\r", "\n")
                   if c in "\n\t" or unicodedata.category(c) not in _DROP)[:cap]


_CUT_MARK = re.compile(r"\n\(cut: the first (\d+) of (\d+) characters\)\Z")


def cut_marked(text: str, room: int) -> str:
    """``text`` in at most ``room`` characters. A text that does not fit is cut and ends with a mark, "(cut: the first N of M
    characters)", where N is how much of it is kept and M its full length; the mark is counted within the room. A text that was cut
    before (it ends with its mark) is cut again from what it kept, and its mark names the first full length."""
    text = text or ""
    if len(text) <= room:
        return text
    full = len(text)
    found = _CUT_MARK.search(text)
    if found:
        text, full = text[:found.start()], int(found.group(2))
    for n in range(min(len(text), room), -1, -1):
        mark = f"\n(cut: the first {n} of {full} characters)"
        if n + len(mark) <= room:
            return text[:n] + mark
    return f"(cut: the first 0 of {full} characters)"[:max(0, room)]


def web(address, cap: int = 400) -> str:
    """An address as the agency gave it, kept only when it is an http or https one with a host; else nothing."""
    text = plain(address, cap + 1)
    if len(text) > cap or " " in text:
        return ""
    parts = urlsplit(text)
    return text if parts.scheme in ("http", "https") and parts.hostname and not parts.username and not parts.password else ""


def _words(raw, key: str) -> list[str]:
    rows = raw.get(key) or []
    if isinstance(rows, str):
        rows = [rows]
    if not isinstance(rows, list) or not all(isinstance(r, str) for r in rows):
        raise ValueError(f"The SBIR settings: {key} is a list of words, such as DOE, NSF")
    return [" ".join(r.split()) for r in rows if r.strip()]


def followed_split(hub, listed: list[str]) -> tuple[list[str], list[str]]:
    """``(codes, skipped)``: the agencies asked for topics by the code the API is asked for, and the names of the ones left out because
    they have no code (the API is asked for a code, never a full name). The organization's Agency records that are not archived and not part of another agency, in the
    order of their names; the setting's ``listed`` while it has no Agency record at all. Raises ValueError, in words, when every
    agency it has is archived, or none of the live ones has a code: there would be none to ask."""
    try:
        rows = hub.records.search("Agency", limit=None)
    except Exception:  # noqa: BLE001 - no Agency type here: the setting is all there is
        rows = []
    if not rows:
        return listed, []
    # one marked as retired before agencies were archived, and not archived since (the organization's own workflow is about agencies), stays out
    # an agency that is part of another (the Navy, of the Department of Defense) is not asked: SBIR.gov lists its topics under its parent
    live = sorted((r for r in rows if not hub.marked(r, "finished") and not r.get("retired") and not r.get("part_of")), key=lambda r: str(r.get("name") or "").casefold())
    if not live:
        raise ValueError("Every agency is archived, so there is none to ask for topics: add an agency, or bring one back")
    codes = [" ".join(str(r.get("identifier") or "").split()) for r in live]
    skipped = [" ".join(str(r.get("name") or "").split()) for r, c in zip(live, codes) if not c]
    kept = [c for c in codes if c]
    if not kept:
        raise ValueError("None of the agencies has a code, so there is none to ask for topics: give each agency its code (DOE, NSF, NASA)")
    return kept, skipped


def followed(hub, listed: list[str]) -> list[str]:
    """The agency codes asked for topics (``followed_split``'s first part)."""
    return followed_split(hub, listed)[0]


def settings(hub) -> dict:
    """The organization's contract settings, checked and filled in. Raises ValueError, in words, for one that cannot work."""
    raw = (hub.organization or {}).get("sbir") or {}
    if not isinstance(raw, dict):
        raise ValueError("The SBIR settings are not in the shape Nova expects: ask whoever looks after the organization's settings")
    api = str(raw.get("api") or DEFAULT_API).strip().rstrip("/")
    parts = urlsplit(api)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query:
        raise ValueError(f"The SBIR settings: the API address is the https address of SBIR.gov's public API, such as {DEFAULT_API}, "
                         f"with no credentials or query in it, not {api[:60]!r}")
    try:
        most = int(DEFAULT_TOPICS if raw.get("max_topics") is None else raw.get("max_topics"))
    except (TypeError, ValueError):
        raise ValueError("The SBIR settings: the most topics is a whole number, from 1") from None
    if not 1 <= most <= MAX_TOPICS:
        raise ValueError(f"The SBIR settings: the most topics is a whole number from 1 to {MAX_TOPICS}")
    lead = str(raw.get("lead") or "").strip()
    name = " ".join(str(raw.get("name") or NAME).split())[:40] or NAME
    codes, skipped = followed_split(hub, _words(raw, "agencies"))
    return {"name": name, "api": api, "agencies": codes, "agencies_skipped": skipped,
            "programs": [p.upper() for p in _words(raw, "programs")], "keywords": _words(raw, "keywords"),
            "max_topics": most, "lead": lead, "space": " ".join(str(raw.get("space") or SPACE.format(name=name)).split()),
            "templates_space": " ".join(str(raw.get("templates_space") or TEMPLATES_SPACE.format(name=name)).split()),
            "folders": {k: plain(raw.get(f"{k}_folder") or default, 60) or default for k, default in FOLDERS.items()},
            "summary_template": plain(raw.get("summary_template") or SUMMARY_TEMPLATE, 200) or SUMMARY_TEMPLATE}


def leads(hub) -> list[str]:
    """The active people in the ``sbir-lead`` group, by id."""
    return [m["id"] for m in hub.active_holders("sbir-lead", persons_only=True)]


def lead_id(hub, named: str = "") -> str | None:
    """The one person who leads the month's review: ``named`` (the ``lead`` setting) when they are an active person in the
    ``sbir-lead`` group, else the only person in it. None when nobody is in it, or several are and the setting names none of them
    (``why_no_lead`` says which, in words)."""
    found = leads(hub)
    if named and named in found:
        return named
    return found[0] if len(found) == 1 else None


def why_no_lead(hub) -> str:
    """Why ``lead_id`` found no one, in words for the people who can mend it."""
    if not leads(hub):
        return ("nobody is in the SBIR lead group, so there is no one to review the month's topics: a member admin adds someone "
                "to it (an owner is told, and tries the month again from the work's page)")
    return ("more than one person is in the SBIR lead group and the settings name none of them: a policy owner names one as the "
            "Default owner under Settings, then tries the month again from the work's page")


def month_of(hub) -> str:
    """The organization's month now, as ``2026-12``."""
    return hub.engine.now().date().isoformat()[:7]


def batch_label(period: str, run=0) -> str:
    """What a batch is called: its month, with the batch's ``run`` after it when it has one. The month's first has none
    ("December 2026"), the second is "December 2026-2", the third "-3" (``next_run``). Every title, summary and template field
    reads the label from here, so a batch opened before module version 17, whose second run was 1, stays "December 2026-1"."""
    words, n = month_words(period), int(run or 0)
    return f"{words}-{n}" if n else words


def next_run(hub, period: str) -> int:
    """The run number the next batch of ``period`` gets: 0 for the month's first, 2 for its second, 3 for its third. A month
    begun before module version 17 (0, 1) goes on with its third, 3; a number a batch of the month has is never given again."""
    runs = [int(b.get("run") or 0) for b in hub.records.search("SbirBatch", limit=None) if b.get("period") == period]
    return max(len(runs), *runs) + 1 if runs else 0


def month_before(period: str) -> str:
    """``2026-01`` as ``2025-12``."""
    year, month = (int(x) for x in str(period).split("-"))
    return f"{year - 1}-12" if month == 1 else f"{year}-{month - 1:02d}"


def month_words(period: str) -> str:
    """``2026-12`` as ``December 2026``."""
    import calendar
    if not PERIOD.fullmatch(str(period or "")):
        return str(period or "")
    year, month = str(period).split("-")
    return f"{calendar.month_name[int(month)]} {year}"


def by_module_code(hub, workflow: str, version: int) -> bool:
    """Whether that version of a workflow runs the module's own code: a step of it names one of the actions of pack.py (an action
    the module or the organization has in a file is not one). The module's clock and checks act for runs of such a version."""
    wf, _ = hub.workflow(workflow, version)
    return any(str(s.action or "").startswith("sbir.") and s.action in hub.pack.actions for s in wf.steps)


def checked_otherwise(hub, skill: str, ctx: dict) -> bool:
    """Whether the guard pack.py has for ``skill`` is not asked of this answer: the run is on a version that runs none of the
    module's code, and its skill, at the version the run has, names a check of its own. The lead's pick of a template has no such
    check: the action that takes the answer refuses it."""
    at = ctx.get("run") or {}
    if not at.get("version") or by_module_code(hub, at["workflow"], at["version"]):
        return False
    if skill == "sbir-template" and at["workflow"] == "sbir-submission":
        return True
    run = hub.engine.run(at["id"])
    step = hub.workflow_of(run)[0].step(ctx["step"]["id"])
    pinned = hub.engine.skill_of(run, step)
    return bool(pinned and pinned.check)
