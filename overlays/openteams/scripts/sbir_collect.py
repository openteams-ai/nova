"""The month's topics: collected by the clock (``collect``, the tick), or read from an export a person attached
(``from_export``, used by the batch's ``loaded`` edge and its guard), and written on the batch.

The tick is the only place that reaches SBIR.gov, and it runs outside any database transaction (``Engine._module_ticks``):
a workflow's actions run inside one, so none of them calls out. The website's file of topics is asked for first, then the
public API. An outside error never raises out of it: a try in which neither answered is counted on the batch and made again
later, and after three in a row the batch says in words what each of the two said (``fetch_error``), which ends its wait and
asks the lead for the month's export. What is read so far is kept between ticks (the ``sbir_collect`` setting), a page at a time."""

import types
import json

ACTOR = {"id": "tick:openteams.sbir-collect", "kind": "automation", "name": "SBIR.gov", "status": "active"}
STATE = "sbir_collect"
MAX_FOUND = 400          # topics held between ticks: more than any batch keeps (the table's own limit is 200)


def _lb():
    """The overlay's SBIR scripts by their short names (``config``, ``source``...)."""
    return types.SimpleNamespace(**{k[5:]: v for k, v in vars(scripts).items() if k.startswith("sbir_")})   # noqa: F821


def _load(hub) -> dict:
    return hub.db.get_setting(STATE, {}) or {}


def _save(hub, state: dict) -> None:
    hub.db.set_setting(STATE, state)


# ------------------------------------------------------------------------------------------------------- what is new
def held_keys(hub, batch_id: str) -> set:
    """What names each topic the other batches hold, so none is ever reviewed twice: ``(its solicitation's number, its own)`` and, for
    one with an address, ``(that address, its own number)``. The website's file gives no solicitation's number, so Nova makes one of the
    agency, the program and the close date (``sbir_source._made_number``): a topic whose close date the agency moves, or that comes once
    from the file and once from the API, is known again by its page."""
    out = set()
    for b in hub.records.search("SbirBatch", limit=None):
        if b["id"] == batch_id:
            continue
        for r in b.get("topics") or []:
            number = str(r.get("topic_number") or "")
            out.add((str(r.get("solicitation_number") or ""), number))
            if r.get("link"):
                out.add((str(r["link"]), number))
    return out


def narrowed_words(cfg: dict) -> str:
    """What the batch was narrowed by, in a line a reader takes in: the agencies, the programs and the words the organization's
    settings follow ("Agencies: DOE, NSF · Programs: SBIR, STTR · Keywords: python, cloud"); a list left empty follows all."""
    def part(label, words, every, most=8):
        shown = ", ".join(words[:most]) + (f" and {len(words) - most} more" if len(words) > most else "")
        return f"{label}: {shown or every}"
    parts = [part("Agencies", cfg["agencies"], "all"), part("Programs", cfg["programs"], "all"), part("Keywords", cfg["keywords"], "any")]
    if cfg.get("agencies_skipped"):   # no code to ask SBIR.gov for: it is left out, said here, never asked by its full name
        parts.append("Not asked, no code: " + ", ".join(cfg["agencies_skipped"][:6]) + (" and more" if len(cfg["agencies_skipped"]) > 6 else ""))
    return " · ".join(parts)[:400]


def build(hub, cfg: dict, batch: dict, narrowed: list[dict]) -> dict:
    """The rows, the snapshot and the counts a batch is written with, from solicitations already filtered by what the organization
    follows (``sbir_source.narrow``): without what another batch holds, at most ``max_topics``. ``left_out`` counts the topics that
    matched and were not kept (held already, or past the most)."""
    src = _lb().source
    rows = src.rows_of(narrowed)
    held, pages = held_keys(hub, batch["id"]), src.own_pages(narrowed)
    keys = [(r.get("solicitation_number", ""), r["topic_number"]) for r in rows]
    fresh = [r for r, key in zip(rows, keys) if key not in held and (pages.get(key), key[1]) not in held]
    left_out = len(rows) - len(fresh)
    if len(fresh) > cfg["max_topics"]:
        left_out += len(fresh) - cfg["max_topics"]
        fresh = fresh[:cfg["max_topics"]]
    kept = {(r.get("solicitation_number", ""), r["topic_number"]) for r in fresh}
    snapshot = []
    for s in narrowed:
        topics = [t for t in s["solicitation_topics"] if src.topic_key(s, t) in kept]
        if topics:
            snapshot.append({**s, "solicitation_topics": topics})
    return {"rows": fresh, "snapshot": snapshot, "left_out": left_out, "narrowed": narrowed_words(cfg)}


def write(hub, actor: dict, ref: str, built: dict) -> dict:
    """Write what was read on the batch: the rows, the counts, the filtered solicitations as a file (so the month can be
    checked later). Called with the tick's
    actor, or the workflow's."""
    rec = hub.records.read(*ref.split("/", 1))
    period = str(rec.get("period") or "month")
    run = int(rec.get("run") or 0)       # a month's first run keeps the plain name; each further run has its own
    att = hub.add_file(actor, "SbirBatch", json.dumps(built["snapshot"], indent=1).encode(),
                       name=f"sbir-{period}{f'-{run}' if run else ''}-topics.json", content_type="application/json")
    data = {**rec, "topics": built["rows"], "topic_count": len(built["rows"]), "left_out": built["left_out"],
            "narrowed_to": built["narrowed"], "snapshot": att, "fetch_failures": 0}
    hub.update_record(actor, ref, data)
    return {"topics": len(built["rows"]), "left_out": built["left_out"]}


# -------------------------------------------------------------------------------------------------------- an export
def from_export(hub, batch: dict) -> dict:
    """What the export attached to the batch holds, built as the clock's collection builds it. Raises ValueError, in words a
    lead can act on: nothing attached, not readable, or nothing new in it."""
    att = batch.get("export") if isinstance(batch.get("export"), dict) else None
    if not att or not att.get("blob"):
        raise ValueError("Attach the month's export to this batch first (its Export field), then choose Load the "
                         "export.")
    got = hub.db.get_file(att["blob"])
    if got is None:
        raise ValueError("the attached export cannot be read: attach it again")
    cfg = _lb().config.settings(hub)
    try:
        sols = _lb().source.parse_export(got[0], att.get("name") or "")
        built = build(hub, cfg, batch, _lb().source.narrow(cfg, sols, by_agency=True))
    except ValueError:
        raise
    except Exception:  # noqa: BLE001 - a file a stranger made can be any shape: it is refused in words, never a server error
        raise ValueError("the attached export has a shape Nova cannot read: export JSON or CSV from SBIR.gov again") from None
    if not built["rows"]:
        raise ValueError("The export holds no new topics for the agencies, programs and words the organization follows"
                         + (f" ({built['left_out']} matched, and another batch has them already)" if built["left_out"] else "")
                         + ". Attach another export, or choose Release without topics.")
    return built


def act_load_export(engine, run, step, params, actor):
    """``openteams.sbir-load-export``: the batch's ``loaded`` edge. Reads the attached export from the file store (a local read, so it
    is safe inside the transaction) and writes the same rows, counts and snapshot the clock's collection writes."""
    hub, ref = engine.hub, str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if not batch:
        raise ValueError("openteams.sbir-load-export: the run is about a batch")
    out = write(hub, actor, ref, from_export(hub, batch))
    return {**out, "reference": ref, "summary": f"Read the export: {out['topics']} new topic(s)"
                                                f"{', ' + str(out['left_out']) + ' left out' if out['left_out'] else ''}."}


# ----------------------------------------------------------------------------------------------- reading the snapshot
def snapshot_of(hub, batch: dict) -> list[dict]:
    """The solicitations a batch kept (its snapshot file), or nothing when it has none or it cannot be read."""
    att = batch.get("snapshot") if isinstance(batch.get("snapshot"), dict) else None
    got = hub.db.get_file(att["blob"]) if att and att.get("blob") else None
    if got is None:
        return []
    try:
        data = json.loads(got[0].decode("utf-8"))
    except ValueError:
        return []
    return [s for s in data if isinstance(s, dict)] if isinstance(data, list) else []


def snapshot_links(hub, batch: dict) -> set:
    """Every address the batch's solicitations and topics gave (the only ones a review or an application may name)."""
    out = {r.get("link") for r in batch.get("topics") or [] if r.get("link")}
    for s in snapshot_of(hub, batch):
        if s.get("solicitation_agency_url"):
            out.add(s["solicitation_agency_url"])
        for t in s.get("solicitation_topics") or []:
            if t.get("sbir_topic_link"):
                out.add(t["sbir_topic_link"])
    return {x for x in out if x}


def snapshot_addresses(hub, batch: dict) -> set:
    """Every address the agencies gave: those of :func:`snapshot_links` and those in the words of the solicitations and their topics."""
    from nova import web_access
    return snapshot_links(hub, batch) | set(web_access.addresses_in(snapshot_of(hub, batch)))


# ---------------------------------------------------------------------------------------------------- the clock's work
WEBSITE, API = "SBIR.gov's website", "SBIR.gov's public API"     # the two ways in, as a person is told of them
GET_THE_EXPORT = ("On SBIR.gov's topic search (www.sbir.gov/topics), with the status set to open, choose Download. Attach the file to this "
                  "batch (the Export field), then choose Load the export.")


def why(exc, who: str) -> str:
    """Why ``who`` (one of the two ways in) was not read, in words, with nothing the service wrote repeated beyond a few cleaned words."""
    from nova import outside
    cf = _lb().config
    if isinstance(exc, outside.RateLimited):
        return f"{who} is limiting how often Nova may ask"
    if isinstance(exc, outside.Refused):
        status = getattr(exc, "status", "")
        return f"{who} refused the request ({status})" if status else f"{who} refused the request"
    if isinstance(exc, outside.Blocked):
        return f"Nova may not reach {who}: {cf.plain(exc, 160)}"
    return f"{who} could not be read: {cf.plain(exc, 160)}"


def too_large(exc) -> bool:
    return "larger than the 2 MB" in str(exc)


BACKOFF = (300, 1800)    # seconds to wait after a first and a second failure in a row; the third ends the wait


def _instant(hub, now):
    """``now`` as an aware UTC instant (the tick's own time; a naive one is the organization's wall time)."""
    from nova import clock
    return clock.utc(now, hub.engine.zone())


def _until_of(exc):
    """When a rate limit ends (``RateLimited.until``), as an aware UTC time, or None."""
    from datetime import datetime, timezone
    t = getattr(exc, "until", None)
    if isinstance(t, datetime):
        return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return None


def _over(until, instant) -> bool:
    """Whether a time kept in the cursor (or none) is past."""
    from datetime import datetime
    return not until or instant >= datetime.fromisoformat(until)


def _failed(hub, batch: dict, state: dict, exc, now) -> dict:
    """The API's read failed too. Too big a page: asked again half the size (not a failure, unless it cannot be smaller). A rate limit:
    the time the service gave is kept in the cursor and no tick asks before it (not a failure either). Any other failure is
    counted on the batch and waited out (``BACKOFF``) before the next ask; the third in a row says so in words, what the website
    said and what the API said, which ends the batch's wait. After a wait the website is asked first again (``csv_asked``): a file
    that did not come once may well come the next time. The batch's own three days bound all of it."""
    from datetime import timedelta
    cf, ref = _lb().config, f"SbirBatch/{batch['id']}"
    keep = lambda st: _save(hub, {**_load(hub), batch["id"]: st})   # noqa: E731
    if too_large(exc) and state["rows"] > cf.MIN_ROWS:
        state["rows"] = max(cf.MIN_ROWS, state["rows"] // 2)
        keep(state)
        return {"batch": ref, "retry": f"asking for {state['rows']} at a time"}
    instant = _instant(hub, now)
    from nova import outside
    if isinstance(exc, outside.RateLimited):
        until = _until_of(exc) or instant + timedelta(minutes=15)
        keep({**state, "until": until.isoformat(), "csv_asked": False})
        return {"batch": ref, "rate_limited_until": until.isoformat()}
    n = int(batch.get("fetch_failures") or 0) + 1
    rec = hub.records.read("SbirBatch", batch["id"])
    change = {"fetch_failures": n}
    if n >= cf.FAILURES:
        said = [w for w in (state.get("csv_failed"), why(exc, API)) if w]
        change["fetch_error"] = f"{'. '.join(said)}. Nova tried {n} times and has stopped asking. {GET_THE_EXPORT}"
        _forget(hub, batch)
    else:
        keep({**state, "until": (instant + timedelta(seconds=BACKOFF[min(n, len(BACKOFF)) - 1])).isoformat(), "csv_asked": False})
    hub.update_record(ACTOR, ref, {**rec, **change})
    return {"batch": ref, "failed": n}


def _waits(batch: dict) -> bool:
    """Whether the batch still waits for its topics: a draft with nothing read and no error said."""
    return batch.get("status") == "draft" and not batch.get("snapshot") and not batch.get("fetch_error")


def _worked(hub, batch: dict) -> bool:
    """Whether the batch's own work is going on. One whose work was cancelled stays a draft: topics written on it would be reviewed
    by nobody and kept from every later batch."""
    return any(r["workflow_id"] == "openteams-sbir-batch" for r in hub.engine.runs(record=f"SbirBatch/{batch['id']}", status="running"))


def _forget(hub, batch: dict) -> None:
    """The batch's cursor, gone: nothing more is asked for it."""
    _save(hub, {k: v for k, v in _load(hub).items() if k != batch["id"]})


def _kept(hub, cfg: dict, batch: dict, narrowed: list[dict]) -> dict:
    """What SBIR.gov gave, written on the batch. It is compared with the other batches and written in one transaction, so a topic that two
    batches are given at the same moment (one by the clock, one by a lead who loads an export) is kept by one of them. The read took a
    while, so the batch is looked at again first: one a file was attached to meanwhile holds what the file holds, and one whose
    wait ended meanwhile is left as it is."""
    ref = f"SbirBatch/{batch['id']}"

    def act():
        rec = hub.records.read("SbirBatch", batch["id"]) or {}
        if not _waits(rec):
            return {"late": True}
        return None if (rec.get("export") or {}).get("blob") else write(hub, ACTOR, ref, build(hub, cfg, rec, narrowed))
    out = hub.db.atomic(act)
    _forget(hub, batch)
    return _attached(hub, batch) if out is None else {"batch": ref, **out}


def _attached(hub, batch: dict) -> dict:
    """A batch whose lead attached the topics before they were collected: they are what it holds, and SBIR.gov is not asked. It is the way in for
    a topic SBIR.gov does not list yet (one in pre-release). A file that cannot be used ends the wait in words, as a read that failed does."""
    ref = f"SbirBatch/{batch['id']}"

    def act():
        rec = hub.records.read("SbirBatch", batch["id"])
        try:
            built = from_export(hub, rec)
        except ValueError as exc:
            said = str(exc).rstrip(".")
            hub.update_record(ACTOR, ref, {**rec, "fetch_error": f"The attached export was not read: {said}. SBIR.gov was not asked."})
            return {"failed": 1}
        return write(hub, ACTOR, ref, built)
    return {"batch": ref, "source": "export", **hub.db.atomic(act)}


def _step(hub, cfg: dict, batch: dict, now) -> dict:
    """One ask for one batch: the website's file, which has every topic, and when it does not come the API's next page, in the same
    tick; the batch is written when every agency has been read. Everything that can fail on what comes back (a reply of the wrong
    shape included) is inside a ``try``, so it is counted as any failed read. Between two pages of the API the website is not asked."""
    cf, src = _lb().config, _lb().source
    ref = f"SbirBatch/{batch['id']}"
    agencies = cfg["agencies"] or [""]
    fresh = {"agency": 0, "start": 0, "rows": cf.PAGE_ROWS, "pages": 0, "found": [], "agencies": agencies}
    state = {**fresh, **(_load(hub).get(batch["id"]) or {})}
    if state.get("agencies") != agencies:   # the organization changed the agencies it follows: read them from the start
        state = fresh
    instant = _instant(hub, now)
    if not _over(state.get("until"), instant):
        return {"batch": ref, "waiting": state["until"]}
    state.pop("until", None)
    if not state.get("csv_asked") and _over(state.get("csv_until"), instant):   # never before the time the website itself gave
        try:
            found = src.narrow(cfg, src.fetch_export(src.connect_site(hub, cfg, ACTOR), cfg), by_agency=True)
        except Exception as exc:  # noqa: BLE001 - any failure of this route (outside or a file of an odd shape) sends the batch to the API
            until = _until_of(exc)
            state.update(csv_asked=True, csv_failed=why(exc, WEBSITE), csv_until=until.isoformat() if until else None)
        else:
            return {"source": "csv", **_kept(hub, cfg, batch, found)}
    try:
        page = src.fetch_page(src.connect(hub, cfg, ACTOR), agencies[state["agency"]], state["start"], state["rows"])
        state["found"] = [*state["found"], *src.narrow(cfg, page, by_agency=False)]
        state["pages"] += 1
        topics = sum(len(s["solicitation_topics"]) for s in state["found"])
        if len(page) >= state["rows"] and state["pages"] < cf.MAX_PAGES and topics < MAX_FOUND:
            state["start"] += state["rows"]
        else:
            state.update(agency=state["agency"] + 1, start=0, pages=0)
        done = state["agency"] >= len(agencies) or topics >= MAX_FOUND
    except Exception as exc:  # noqa: BLE001 - an outside error, or a reply of a shape nobody expected: counted, tried again, never raised
        return _failed(hub, batch, state, exc, now)
    if done:
        return _kept(hub, cfg, batch, state["found"])
    _save(hub, {**_load(hub), batch["id"]: state})
    if int(batch.get("fetch_failures") or 0):   # a read that works ends a run of failures
        hub.update_record(ACTOR, ref, {**hub.records.read("SbirBatch", batch["id"]), "fetch_failures": 0})
    return {"batch": ref, "page": state["pages"]}


def collect(hub, now) -> dict:
    """``TICKS["openteams.sbir-collect"]``: for the oldest batch that waits for its topics and is worked on, the next ask of SBIR.gov, or
    (``stand_in``) the invented topics at once. One batch at a time, in the order they were opened (their ids sort so): the second of
    two started together is given only what the first one does not hold."""
    waiting = sorted((b for b in hub.records.search("SbirBatch", limit=None) if _waits(b) and _worked(hub, b)),
                     key=lambda b: (str(b.get("period") or ""), b["id"]))
    if not waiting:
        return {}   # nothing to collect: the settings are not read, so a tick with nothing to do stays quiet
    try:
        cfg = _lb().config.settings(hub)
    except ValueError as exc:
        # a batch is waiting for topics and the settings cannot ask for any (every agency retired, none with a code, a bad address):
        # the tick fails in words, and the engine (``Engine._tick_failed``) tells the escalation role once it has failed three times
        # running, until the settings are mended; never a silent skip that leaves the month's batch with no topics
        raise ValueError(f"The month's topics cannot be collected: {exc}") from None
    batch = waiting[0]
    if cfg["stand_in"]:
        today = hub.engine.now().date()
        return _kept(hub, cfg, batch, _lb().source.narrow(cfg, _lb().standin.solicitations(today), by_agency=True))   # the agencies chosen
    if (batch.get("export") or {}).get("blob"):
        return _attached(hub, batch)
    return _step(hub, cfg, batch, now)


# ------------------------------------------------------------------------------------------------ opening the month
def act_open_batch(engine, run, step, params, actor):
    """``openteams.sbir-open-batch``: the monthly workflow's one automation. Makes this month's batch ("SBIR topics: December 2026", the organization's ``name`` first, keeper:
    the lead the organization's settings name, when they hold the lead role; else the one person who holds it; else whoever started the run, when that is a lead; else the run stops and says so) in the Topics folder of the month's folder ("December 2026") of the organization's SBIR space (a document space found by its
    name or key, or made when it is not there; the month's folders, Topics, Proposals and Submissions, made with it), and does
    nothing when the clock starts it and the month already has one (a person's start always opens the month's next run, labelled -1, -2). The batch's own workflow starts with it, and the clock's collection fills it."""
    hub, cf = engine.hub, _lb().config
    cfg = cf.settings(hub)
    period = cf.month_of(hub)
    # The clock opens the month's batch once and does nothing when the month has any (its tick, and a lead's start by hand before
    # it, both count): it fires every month, never again for the same one. A person who starts the workflow always opens a new
    # run of the month: the first keeps the plain label, the next are "December 2026-1", "-2".
    starter = hub.db.members.get(str(run.get("started_by") or "")) or {}
    by_person = starter.get("kind") == "person"
    if not by_person and cf.next_run(hub, period):
        have = next(b for b in hub.records.search("SbirBatch", limit=None) if b.get("period") == period)
        ref = f"SbirBatch/{have['id']}"
        return {"reference": ref, "made": False, "summary": f"{cf.month_words(period)} already has its batch: nothing was made."}
    number = cf.next_run(hub, period)
    label = cf.batch_label(period, number)
    leads = set(cf.leads(hub))
    started = str(run.get("started_by") or "")
    owner = cf.lead_id(hub, cfg["lead"]) or (started if started in leads else None)
    if owner is None:
        raise ValueError(f"The month's batch is not opened: {cf.why_no_lead(hub)}")
    space = _lb().pages.ensure_space(hub, actor, cfg, owner)
    _lb().pages.ensure_space(hub, actor, cfg, owner, "templates_space")   # a new organization has neither space: both are made with its first month
    month = _lb().pages.month_folders(hub, actor, f"DocumentSpace/{space['id']}", period, run.get("id"))
    made = hub.create_record(actor, "SbirBatch", {"title": f"{cfg['name']} topics: {label}", "period": period, "run": number, "keeper": owner,
                                                  "parent": {"reference": month["topics"]}}, run_id=run.get("id"))
    ref = f"SbirBatch/{made['id']}"
    return {"reference": ref, "made": True, "summary": f"Opened the batch for {label}."}


def act_stop_collecting(engine, run, step, params, actor):
    """``openteams.sbir-stop-collecting``: the batch's ``unread`` edge (the wait ended with nothing read, or with an error). The clock's
    collection works on a draft batch with no snapshot and no error, so a batch with none of those is given a true one: it
    stops asking, and a page that comes in late can no longer write topics on a batch the lead is about to load or close."""
    hub, cf = engine.hub, _lb().config
    ref = str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if not batch:
        raise ValueError("openteams.sbir-stop-collecting: the run is about a batch")
    _forget(hub, batch)
    if batch.get("fetch_error") or batch.get("snapshot"):
        return {"summary": "Nothing more is asked of SBIR.gov for this batch."}
    hub.update_record(actor, ref, {**batch, "fetch_error": (
        f"Nova did not finish reading SBIR.gov within 3 days, so it has stopped asking. {GET_THE_EXPORT}")})
    return {"summary": "Stopped asking SBIR.gov: the batch waits for an export."}
