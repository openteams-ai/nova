"""The batch's summary of the month: when a batch closes, its Word document opens with the month's summary.

The batch is a controlled document whose text is its own Word file, made from the monthly summary template (``lib/templates.py``).
At each edge of its workflow that closes it (accepted, rejected, no new topics found, closed without topics;
``sbir.write-summary``), the template's summary fields are filled: the month, how many new topics there are, their programs,
the lead, the date and two or three plain sentences about what people decided. The analyst's review, as the lead kept it (or the
month's topics, when the lead dropped it), is in the template's own place for it and stays as it was. A file that has no such fields
(a plain document: there was no released template when it was written) has a section, "Monthly summary", put right after its note,
as before. A batch with no Word file (no topics were found, so there was nothing to review) gets the template with those fields
filled and a body saying no topics were reviewed, or, with no released template, a plain document that holds the summary alone, and
says so. The month's programs are also written on the batch's Programs field.

The words of the summary are made only of what people decided on the batch (who kept or dropped the review and what they wrote
when they did, who was given which topic, who rejected the batch and why) and of counts and keys the hub wrote. The analyst
agent's prose is never copied into it: those words are text from outside the organization. Its recommendations reach the summary
as numbers only, counted from the Recommended column of the topics table.

Writing the summary never stops a batch from closing: anything it is refused for is said in the action's answer (the run's note) and
the batch closes as it would have. It is written once: a step tried again finds the batch's Programs written and leaves the file as
it is."""

CAP = 300   # characters of a person's own note or reason quoted in the summary


def _lb():
    """The module\'s own code by name (``config``, ``source``...)."""
    return lib   # noqa: F821


def _ref(v) -> str:
    v = v.get("reference") if isinstance(v, dict) else v
    return v if isinstance(v, str) and "/" in v else ""


def _words(text, cap: int = CAP) -> str:
    """A person's own words on one line, cut at ``cap`` characters, and without the full stop that ends them."""
    s = " ".join(str(text or "").split())
    s = s if len(s) <= cap else s[: cap - 1].rstrip() + "…"
    return s.rstrip(".")


def _same(a, b) -> bool:
    return " ".join(str(a or "").split()).casefold() == " ".join(str(b or "").split()).casefold()


def _name(hub, mid) -> str:
    try:
        return str(hub.member(str(mid))["name"])
    except Exception:  # noqa: BLE001 - a member that is gone: its id says who
        return str(mid)


def programs_of(rows: list[dict]) -> str:
    """The distinct programs of the batch's topics, in the order they first appear: ``SBIR, STTR``."""
    seen: dict[str, str] = {}
    for r in rows:
        for p in _lb().source.said(r, "program").split(" and "):   # a topic of both programs counts for each
            if p:
                seen.setdefault(p.casefold(), p)
    return ", ".join(seen.values())


def recommended(rows: list[dict]) -> tuple[int, int] | None:
    """``(recommended, assessed)``: how many topics of the batch the analyst recommended, of those it assessed (a row with a fit);
    None when it assessed none (a review dropped, or never kept)."""
    assessed = [r for r in rows if r.get("fit")]
    return (sum(1 for r in assessed if r.get("pursue") is True), len(assessed)) if assessed else None


def _look(ctx: dict):
    """What the lead decided on the analyst's review (the batch run's ``look-again`` step, else its ``look``), or None when it was never read."""
    got = ctx.get("look-again") if isinstance(ctx.get("look-again"), dict) else ctx.get("look")
    return got if isinstance(got, dict) else None


def review_kept(batch: dict, ctx: dict) -> bool | None:
    """Whether the lead kept the analyst's review (its outcome starts with keep; with no outcome, whether any topic's row holds a fit),
    False when it was dropped and None when the review was never read."""
    got = _look(ctx)
    if got is None:
        return None
    outcome = str(got.get("outcome") or "")
    return outcome.startswith("keep") if outcome else any(r.get("fit") for r in batch.get("topics") or [])


def _review_sentence(batch: dict, ctx: dict, count: int) -> str:
    """What the lead did with the analyst's review: kept it (with their note, when they wrote one) or dropped it. A batch whose
    review was never read says nothing of it."""
    got, kept = _look(ctx), review_kept(batch, ctx)
    if got is None:
        return ""
    who = " ".join(str(got.get("by_name") or "").split()) or "The lead"
    note = _words(got.get("comment"))
    seen = recommended(batch.get("topics") or []) if kept else None
    if kept:
        head = (f"The analyst recommended {seen[0]} of the {seen[1]} topics it assessed" if seen
                else f"The analyst reviewed the {count} new topics")
        return f"{head}, and {who} kept the review" + (f", noting: “{note}”" if note else "") + "."
    return f"{who} dropped the analyst's review and went on with the topics alone" + (f", noting: “{note}”" if note else "") + "."


def _assigned(hub, ref: str) -> list[str]:
    """``KEY (topic number) to Name`` for each SBIR submission the batch made, in the order of their keys, but those that fewer may see than the
    batch (``Hub.kept_closer``): its document is there for everybody who opens it."""
    out, mine = [], [p for p in hub.records.search("SbirPackage", limit=None) if _ref(p.get("batch")) == ref]
    closer = hub.kept_closer([f"SbirPackage/{p['id']}" for p in mine], ref)
    for p in mine:
        if f"SbirPackage/{p['id']}" in closer:
            continue
        key = hub.key_of(f"SbirPackage/{p['id']}") or str(p["id"])
        number = _words(p.get("topic_number"), 60)
        text = key + (f" ({number})" if number else "") + (f" to {_name(hub, p['sme'])}" if p.get("sme") else "")
        out.append((len(key), key, text))
    return [text for _, _, text in sorted(out)]


def sentences(hub, batch: dict, how: str, params: dict, ctx: dict) -> str:
    """The summary field: two or three plain sentences for the way the batch closed (``how``: accepted, rejected, nothing or closed)."""
    count = int(batch.get("topic_count") or 0)
    who = " ".join(str(params.get("by") or "").split()) or "The lead"
    reason = _words(params.get("reason"))
    if how == "nothing" or (how == "closed" and not reason and not count):
        when = "since the month's batch before this one" if batch.get("run") else "this month"   # the month's others have what they found
        return f"No new topics were found {when}, so there was nothing to review or assign."
    if how == "closed":
        return (f"The month's topics could not be read from SBIR.gov. {who} closed the batch without topics"
                + (f": {reason}." if reason else "."))
    review = _review_sentence(batch, ctx, count)
    if how == "rejected":
        why = f" the lead gave this reason: “{reason}”" if reason else ""
        return " ".join(s for s in (review, f"{who} rejected the whole batch, so no topic became a submission;{why}." if why
                                    else f"{who} rejected the whole batch, so no topic became a submission.") if s)
    made = _assigned(hub, f"SbirBatch/{batch['id']}")
    if not made:
        return " ".join(s for s in (review, f"{who} accepted the batch, but no topic was assigned.") if s)
    return " ".join(s for s in (review, f"{who} accepted the batch and assigned {len(made)} topic{'' if len(made) == 1 else 's'}: "
                                        + "; ".join(made) + ".") if s)


def values_for(hub, batch: dict, how: str, params: dict, ctx: dict) -> dict:
    """The four fields' words: ``month``, ``topic_count``, ``programs`` and ``summary``. A field is never left empty (a blank value
    would leave the template's guidance showing): no programs is ``None``."""
    lb = _lb()
    period = str(batch.get("period") or "")
    month = lb.config.batch_label(period, batch.get("run")) if period else " ".join(str(batch.get("title") or "").split())
    return {"month": month or "Not known", "topic_count": str(int(batch.get("topic_count") or 0)),
            "programs": programs_of(batch.get("topics") or []) or "None", "summary": sentences(hub, batch, how, params, ctx)}


HEADING = "# Monthly summary"


def section(values: dict) -> str:
    """The summary's section: its heading, the month, the number of new topics and the programs, then the sentences."""
    return (f"{HEADING}\n\n- Month: {values['month']}\n- New topics: {values['topic_count']}\n- Programs: {values['programs']}\n\n"
            f"{values['summary']}")


def act_write_summary(engine, run, step, params, actor):
    """``sbir.write-summary``: on each edge that closes the batch, put the month's summary into its Word document. A file
    made from the monthly summary template has its summary fields (the month, the number of new topics, the programs, the lead, the
    date and the summary) filled: a field a person wrote in stays. A file that has none (a plain document, or one whose fields were
    taken out) has a section put right after its note, as before. A batch with no Word document gets the template with those
    fields filled and a body saying no topics were reviewed, or, with no released template, a plain document that holds the summary
    alone, said in words. ``how`` says which edge: ``accepted``, ``rejected``, ``nothing`` (no topics found) or ``closed`` (closed
    without topics); ``by`` is the name of the person who decided it, ``reason`` the reason they gave. It never fails: what stopped
    it is said in the answer."""
    hub, pages = engine.hub, _lb().pages
    ref = str(run.get("record") or "")
    batch = hub.records.read(*ref.split("/", 1)) if ref.startswith("SbirBatch/") else None
    if batch is None:
        return {"written": False, "summary": "No summary was written: the run is not about a batch."}
    if str(batch.get("programs") or "").strip():   # the summary alone writes it: a step tried again
        return {"written": False, "summary": "The month's summary is already in the batch's Word document."}
    try:
        values = values_for(hub, batch, str(params.get("how") or "accepted"), params, run.get("ctx") or {})
        t, word = _lb().templates, pages._word(hub)
        fields = {**values, "date": pages._today(engine), "lead": t.lead_of(hub, batch)}
        batch, data = pages._now_file(hub, ref, batch)
        title = " ".join(str(batch.get("title") or "").split()) or "SBIR batch"
        comment, said, tpl = "The month's summary, written when the batch closed.", "", None
        if data is not None and t.has_places(hub, data, "summary"):
            data = t.fill(hub, data, fields)   # the template's own fields: what a person wrote in one stays
        elif data is not None:
            data = word.insert_after_note(data, section(values), link=pages._link(hub))
        else:
            note = [f"Written by Nova on {pages._today(engine)} when the batch closed."]
            body = (f"No topics were reviewed {'in this batch' if batch.get('run') else 'this month'}." if not int(batch.get("topic_count") or 0)
                    else "No review of the month's topics is kept in this document.")
            data, said, tpl = t.compose(hub, t.titles(hub)["summary"], "summary", fields, {"review": body}, note, link=pages._link(hub),
                                        doc_title=title)
            if data is None:
                data = word.document(f"# {title}\n\n{section(values)}", title=title, note=note)
            comment += f" {said}"
        att = hub.add_file(actor, "SbirBatch", data, pages._words(hub).file_name(title), word.DOCX)
        with hub.db:   # a write refused halfway leaves nothing behind
            hub.update_record(actor, ref, {"file": att, "programs": values["programs"][:120]}, run_id=run.get("id"), comment=comment, copied_from=tpl)
        return {"written": True, "summary": f"Wrote the month's summary into the batch's Word document: {values['topic_count']} new "
                                            f"topics, programs {values['programs']}." + (f" {said}" if said else "")}
    except Exception as exc:  # noqa: BLE001 - the batch closes whatever happens here
        why = " ".join(" ".join(getattr(exc, "problems", None) or [str(exc)]).split())
        return {"written": False, "summary": f"The month's summary was not written: {why[:300]}"}
