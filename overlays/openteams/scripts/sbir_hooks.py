"""SBIR opportunities: a monthly batch of new SBIR and STTR topics (collected by the clock from SBIR.gov, its website first and then its public API, or read
from an export a person attaches), an analyst agent's review of them against the company's own controlled documents (read through the step's sources), and the submissions the lead
picks from it: each accepted topic becomes an SBIR submission, a package of the submission template's documents that the analyst agent
fills field by field before the SME finishes it, a manager signs it off, document control releases it and the lead submits it to the agency. Which agencies,
programs and words, who leads, and the space the batches sit in are the overlay's settings (``[organization.sbir]``).

What it holds: ``ACTIONS`` (open the month's batch, read an export, write the analyst's draft review into the record's own
Word document, keep it or drop it, pick the topics to research on the web and write what the researcher agent found, accept a batch (one submission for each topic the lead assigned in the table of its Word document), fill a chunk of a
submission's documents with the analyst's answers, write the closed batch's summary into its Word document, tell the lead and the managers of a withdrawal
or the agency's answer),
``PROVIDERS`` (what the analyst is shown: the topics, framed as words from outside, and a submission's kept review; what the researcher is shown: the topics alone), ``GUARDS`` (the hard
rules on its drafts and on a person's decisions on them, and the monthly start's own words), ``STANDINS`` (the model-free analyst),
``TICKS`` (the collection, every 60 seconds, one ask at a time), ``OUTSIDE`` and ``UNREAD``. The other ``sbir_*.py`` scripts
hold what these call.

The agent only drafts. What it reads of a stranger's words reaches it through ``OUTSIDE`` (below), so the core checks that every
step of it leads to a person's own decision (``nova/web_access.py``), and nothing is made or moved before that. The researcher agent reads the open web, so
it is given nothing of the company's or the analyst's (``sbir_research.py``). The writes before a person reads
are ``UNREAD``'s: the review, as the agent wrote it, into the draft record's own Word document, under a note that no person has
checked it, for the lead to keep, send back or drop; what the researcher found, into a part of its own of the same draft; and the analyst's answers to one chunk of the fields of a submission's documents
(``sbir_fill.act_fill_document``) into that submission's draft documents, what it could not answer marked ``{REQUIRES INPUT}`` in red,
for the SME and then a manager and document control to read there before anything is released."""


# ----------------------------------------------------------------------------------------------------------- actions
def _act(part, name):
    def run(engine, run, step, params, actor):
        return getattr(getattr(scripts, f"sbir_{part}"), name)(engine, run, step, params, actor)   # noqa: F821
    run.__name__ = name
    return run


ACTIONS = {"openteams.sbir-open-batch": _act("collect", "act_open_batch"), "openteams.sbir-load-export": _act("collect", "act_load_export"),
           "openteams.sbir-stop-collecting": _act("collect", "act_stop_collecting"),
           "openteams.sbir-write-draft": _act("pages", "act_write_draft"),
           "openteams.sbir-keep-review": _act("pages", "act_keep_review"),
           "openteams.sbir-pick-research": _act("research", "act_pick_research"),
           "openteams.sbir-write-research": _act("research", "act_write_research"),
           "openteams.sbir-fill-document": _act("fill", "act_fill_document"),
           "openteams.sbir-accept-batch": _act("assign", "act_accept_batch"),
           "openteams.sbir-use-template": _act("assign", "act_use_template"),
           "openteams.sbir-new-template": _act("assign", "act_new_template"), "openteams.sbir-tell": _act("tell", "act_tell"),
           "openteams.sbir-write-summary": _act("summary", "act_write_summary"),
           "openteams.sbir-write-table": _act("tables", "act_write_table"),
           "openteams.sbir-read-assignees": _act("tables", "act_read_table_choices")}

# What each action's params are, as a literal (read with ``ast`` from the bytes that are hashed, never run: nova/overlay_scripts.py
# ``declared_params``): the field specs of nova/fields.py that the workflow editor draws a typed form from and that a workflow's step is
# checked against. Read from what the action reads of its params. An action that takes none is ``[]``, so a step may not give it any.
ACTION_PARAMS = {
    "openteams.sbir-open-batch": [],
    "openteams.sbir-load-export": [],
    "openteams.sbir-stop-collecting": [],
    "openteams.sbir-write-draft": [
        {"name": "title", "label": "Headline", "type": "string", "help": "a headline for the review, {{<step>.title}}"},
        {"name": "body", "label": "Review", "type": "text", "required": True, "help": "the analyst's review in words, {{<step>.body}}; nothing is written when it is empty"},
        {"name": "assessments", "label": "Assessments", "type": "json", "help": "one line for each topic, TOPIC | strong, possible or weak | yes or no | reason; text or a list of lines, {{<step>.assessments}}"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the analyst could not establish, {{<step>.gaps}}; written under the review"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the analyst agent's name, normally {{<step>.by_name}}; said in the note on its draft (\"the analyst agent\" when not given)"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person did the step (no note that nobody has checked it), otherwise an agent"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the draft when its agent read words from outside (kind web or words)"},
    ],
    "openteams.sbir-keep-review": [
        {"name": "title", "label": "Headline", "type": "string", "help": "a headline for the review, {{<step>.title}}"},
        {"name": "body", "label": "Review", "type": "text", "help": "the analyst's review in words, {{<step>.body}}; not needed with blank"},
        {"name": "assessments", "label": "Assessments", "type": "json", "help": "one line for each topic, TOPIC | strong, possible or weak | yes or no | reason; text or a list of lines, {{<step>.assessments}}"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the analyst could not establish, {{<step>.gaps}}; written under the review"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the analyst agent's name, normally {{<step>.by_name}}; said in the note on its draft (\"the analyst agent\" when not given)"},
        {"name": "person", "label": "Kept by", "type": "string", "help": "the person who keeps it, normally {{<step>.by_name}} (\"a person\" when not given)"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the draft when its agent read words from outside (kind web or words)"},
        {"name": "blank", "label": "Drop the draft", "type": "boolean", "help": "true: the batch's draft is dropped and its document says the month's topics alone"},
    ],
    "openteams.sbir-pick-research": [],
    "openteams.sbir-write-research": [
        {"name": "overview", "label": "Overview", "type": "text", "help": "what the research found across the topics, {{<step>.overview}}; each topic's own part is written from the agent's scratchpad"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the researcher could not establish, {{<step>.gaps}}; written at the end of the part"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the researcher agent's name, normally {{<step>.by_name}}; said in the note on what it wrote"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person finished the step in the agent's place: what the agent had kept by then is written, and nothing when it had kept nothing"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the answer when its agent read words from outside (kind web or words)"},
    ],
    "openteams.sbir-fill-document": [
        {"name": "fields", "label": "Answers", "type": "json", "help": "the analyst's answers, one line each, TAG | value, with [[DOC-12]] citations; text or a list of lines, {{<step>.fields}}"},
        {"name": "rows", "label": "More rows of its tables", "type": "json", "help": "one line for each item beyond the rows a table has, TAG | cell | cell, with [[DOC-12]] citations, {{<step>.rows}}; added after the table's last row, a wrong one left out and named in a comment"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the analyst could not establish, {{<step>.gaps}}; kept as a comment on the submission"},
        {"name": "notes", "label": "Why fields are blank", "type": "json", "help": "one line for each question about a field, TAG | missing, decision or check | the words, {{<step>.notes}}; written into the document as comments at the fields"},
        {"name": "figures", "label": "Figures", "type": "json", "help": "figures the analyst drew, as data, {{<step>.figures}}; checked by document control and ignored when a person did the step"},
        {"name": "left_blank", "label": "Why the document is left blank", "type": "text", "help": "in place of answers, why the chunk's whole document is not needed, {{<step>.left_blank}}; the document is marked as intentionally left blank, which document control lets an agent do only for one its template says is needed at times and that nobody has written in"},
        {"name": "by", "label": "Answered by", "type": "member", "help": "who answered, {{<step>.by}}: the document says they marked it as left blank"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the analyst agent's name, normally {{<step>.by_name}}; said in the note on its draft (\"the analyst agent\" when not given)"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person did the step (no note that nobody has checked it), otherwise an agent"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the draft when its agent read words from outside (kind web or words)"},
    ],
    "openteams.sbir-accept-batch": [
        {"name": "by", "label": "Accepted by", "type": "member", "help": "the member who accepts the batch, normally {{<step>.by}}; the person who moved it when not given"},
    ],
    "openteams.sbir-use-template": [
        {"name": "template", "label": "Template", "type": "ref", "help": "Template/<id> to make the submission's documents from, or {{<step>.template}}; when not given, the released template for the submission's agency and phase"},
        {"name": "strict", "label": "Refuse when none", "type": "boolean", "help": "true: with no released template the step fails in words instead of leaving the submission waiting in Template missing"},
    ],
    "openteams.sbir-new-template": [
        {"name": "start_from", "label": "Start from", "type": "ref", "help": "Template/<id> the new draft template is copied from, or {{<step>.start_from}}; the organization's generic template when not given"},
    ],
    "openteams.sbir-tell": [
        {"name": "ref", "label": "Submission", "type": "ref", "help": "Type/id of the submission it tells of; this run's record when not given, normally {{run.record}}"},
        {"name": "managers", "label": "Tell the managers too", "type": "boolean", "help": "true: each active manager is told as well as the SBIR lead"},
        {"name": "reason", "label": "Reason", "type": "text", "help": "why it was withdrawn, in the person's own words; the submission's own withdrawn reason when not given"},
        {"name": "answer", "label": "Agency's answer", "type": "text", "help": "what the agency said, in words; with it the notice tells of the answer, not a withdrawal"},
    ],
    "openteams.sbir-write-table": [
        {"name": "record", "label": "Record", "type": "string",
         "help": "the record whose Word file holds the table: Type/<id>, or {{run.record}} (the run's record when not given)"},
        {"name": "file", "label": "File field", "type": "string",
         "help": "the record's field that holds its Word file (file when not given)"},
        {"name": "field", "label": "Table field", "type": "string", "required": True,
         "help": "the record's table field whose rows are written"},
        {"name": "columns", "label": "Columns", "type": "json", "required": True,
         "help": "a list, one object for each column, in order: label (the column's head), field (the row's field it shows), and optionally "
                 "link (the row's field holding an address, which makes the words a link), group (a drop-down of the active people in "
                 "it), none (the words of its empty choice, Not assigned when not given) and weight (its relative width). Called again, only "
                 "the columns listed are updated"},
        {"name": "key", "label": "Key field", "type": "string",
         "help": "the row's field that names it (the first column's): a row is found again by it, so the table is updated in place"},
        {"name": "key_extra", "label": "Field that tells alike keys apart", "type": "string",
         "help": "a row whose key another row has too is named <this field>/<key>"},
        {"name": "place", "label": "Place", "type": "string",
         "help": "the tag of the template's field on a line of its own that takes the table"},
        {"name": "heading", "label": "Heading", "type": "string",
         "help": "when the file has no such place, the table goes at its end under this heading (the table field's label when not given)"},
        {"name": "size", "label": "Text size", "type": "number", "help": "in points (9 when not given)"},
        {"name": "make", "label": "Make the table", "type": "boolean",
         "help": "false: only update a table that is there, never make one"},
    ],
    "openteams.sbir-read-assignees": [
        {"name": "record", "label": "Record", "type": "string",
         "help": "the record whose Word file holds the table: Type/<id>, or {{run.record}} (the run's record when not given)"},
        {"name": "file", "label": "File field", "type": "string",
         "help": "the record's field that holds its Word file (file when not given)"},
        {"name": "field", "label": "Table field", "type": "string", "required": True,
         "help": "the record's table field the choices are written into"},
        {"name": "column", "label": "Row field", "type": "string", "required": True,
         "help": "the row's field of the drop-downs: the person chosen in each row is written to it"},
        {"name": "group", "label": "Group", "type": "string",
         "help": "the group a person chosen must be in (and be active)"},
        {"name": "key", "label": "Key field", "type": "string", "required": True,
         "help": "the row's field that names it, as openteams.sbir-write-table was given"},
        {"name": "key_extra", "label": "Field that tells alike keys apart", "type": "string",
         "help": "as openteams.sbir-write-table was given"},
        {"name": "title", "label": "Title field", "type": "string",
         "help": "the row's field said beside its key where a refusal names the row"},
        {"name": "none", "label": "When nobody is chosen", "type": "text",
         "help": "the refusal's words when no row has a person chosen; none given: that is not refused"},
        {"name": "missing", "label": "When the file has no drop-downs", "type": "text",
         "help": "the refusal's words when the Word file holds no such drop-downs (a document made before the table was put in it)"},
        {"name": "refusal", "label": "Leads a refusal", "type": "string",
         "help": "the words that start every refusal, such as 'Not accepted, the batch is still open.'"},
    ],
    "openteams.sbir-write-summary": [
        {"name": "how", "label": "How it closed", "type": "choice", "help": "accepted, rejected, nothing or closed (accepted when not given)", "choices": ["accepted", "rejected", "nothing", "closed"]},
        {"name": "by", "label": "Closed by", "type": "string", "help": "the name of the person who closed it, normally {{<step>.by_name}} (\"The lead\" when not given)"},
        {"name": "reason", "label": "Reason", "type": "text", "help": "the reason given for rejecting or closing the batch, normally {{<step>.comment}}"},
    ],
}


# --------------------------------------------------------------------------------------------------------- providers
def _provide_batch(engine, run, step, member):
    return scripts.sbir_providers.provide_batch(engine, run, step, member)   # noqa: F821


def _provide_topic(engine, run, step, member):
    return scripts.sbir_providers.provide_topic(engine, run, step, member)   # noqa: F821


def _provide_kept_review(engine, run, step, member):
    return scripts.sbir_providers.provide_kept_review(engine, run, step, member)   # noqa: F821


def _provide_research_topics(engine, run, step, member):
    return scripts.sbir_research.provide_topics(engine, run, step, member)   # noqa: F821


PROVIDERS = {"openteams-sbir-batch": _provide_batch, "openteams-sbir-topic": _provide_topic, "openteams-sbir-kept-review": _provide_kept_review,
             "openteams-sbir-research-topics": _provide_research_topics}

# What the core's check of outside work reads (nova/web_access.py): the providers whose words strangers wrote. A step an agent
# does that reads one is outside work, so its answer is only a draft a person decides on. openteams-sbir-kept-review is listed too: it carries
# the kept review, itself made of words from outside. Written as a literal table: it is read with ast, never run.
OUTSIDE = {"openteams-sbir-batch": "the titles and descriptions of solicitation topics (SBIR and STTR ones, for instance), written by the agencies and whoever republished them",
           "openteams-sbir-topic": "the title and description of one solicitation topic (an SBIR or STTR one, for instance) and its solicitation, written by the agency",
           "openteams-sbir-kept-review": "the batch's kept review of a month's topics, made of words from outside, and what an agent found on the web about one of them",
           "openteams-sbir-research-topics": "the titles and descriptions of the solicitation topics to research (SBIR and STTR ones, for instance), written by the agencies and whoever republished them"}

# The automations that may carry an outside-work step's answer before a person has read it (nova/web_access.py): the one unread
# automation on the edge out of each of the agents' steps. The review's writes the draft, as the agent wrote it, into the draft
# record's own Word document, under a note that no person has checked it; the person's next step reads it there and keeps it, asks
# for another draft or drops it. The research's adds what the researcher found on the web to the end of the same draft document, for the
# lead to read while assigning the topics. The submission's writes the agent's answers into the submission's draft documents and nothing
# else; the SME's finishing and the two signatures follow, and nothing is made, moved or released before. A literal table, read
# with ast, never run.
UNREAD = {"openteams.sbir-write-draft": {
              "params": ["title", "body", "assessments", "gaps", "agent", "by_kind", "outside"],
              "words": "writes the analyst agent's review, as it wrote it, into the batch's own Word document while the batch is a draft, "
                       "under a note that no person has checked it, for the lead to keep, send back or drop"},
          "openteams.sbir-write-research": {
              "params": ["overview", "gaps", "agent", "by_kind", "outside"],
              "words": "adds what the researcher agent found on the web about each topic, as it wrote it, at the end of the batch's own Word document "
                       "while the batch is a draft, under a note that an agent which reads the web wrote it and no person has checked it, every "
                       "address it had not opened taken out, and keeps the same words on the batch by topic, for the lead to read while assigning "
                       "the topics"},
          "openteams.sbir-fill-document": {
              "params": ["fields", "rows", "notes", "gaps", "figures", "left_blank", "by", "agent", "by_kind", "outside"],
              "words": "writes the fields the analyst agent answered, as it answered them, into the one draft document of the submission "
                       "its chunk is of, while the submission is drafting (each field it left empty marked {REQUIRES INPUT} in red, "
                       "the document's history saying the analyst agent filled them and, beside each field, which of the documents it was shown the "
                       "answer cited, the citations taken out of the words); rows it gave for a table of that document that is a list of "
                       "items, as it gave them: plain rows, not tracked changes, each a copy of the table's last row with its own words, added after it "
                       "once, at most 20 rows in a table or as many as its template says, an empty cell marked the same way (only a table with a "
                       "field of the chunk; a wrong row is left out and named in a comment); and its notes on those fields (what is missing, what a person has "
                       "to decide, what to check) as comments in that document at the fields, under its name; what concerns the chunk as "
                       "a whole, any document it cited that it was not shown and any note that could not be placed, as a comment on the "
                       "submission, and, when nothing is left to fill, a count of what is left for a person, for the SME to read, finish "
                       "and send to management; and the figures it "
                       "gave (a source in DOT, a chart spec or SVG for a text field of the chunk), drawn just after that field by document "
                       "control after its checks, a refused one left for a person and named in the comment; or, in place of all that, marks that one "
                       "document as intentionally left blank with the reason it gave (only a document its template says is needed at times and "
                       "that nobody has written in; a person takes the mark off with one move, and whoever approves the package is shown it)"}}


# ------------------------------------------------------------------------------------------------------------ guards
def _review_guard(values, ctx, hub=None):
    return scripts.sbir_guards.guard_review(values, ctx, hub=hub)   # noqa: F821


def _start_guard(values, ctx, hub=None):
    return scripts.sbir_guards.start_allowed(values, ctx, hub=hub)   # noqa: F821


def _fill_guard(values, ctx, hub=None):
    return scripts.sbir_fill.guard_fill(values, ctx, hub=hub)   # noqa: F821


def _template_guard(values, ctx, hub=None):
    return scripts.sbir_assign.guard_pick(values, ctx, hub=hub)   # noqa: F821


def _research_guard(values, ctx, hub=None):
    return scripts.sbir_research.guard_research(values, ctx, hub=hub)   # noqa: F821


GUARDS = {"openteams-sbir-review": _review_guard, "openteams-sbir-research": _research_guard, "openteams-sbir-fill": _fill_guard, "openteams-sbir-template": _template_guard,
          "openteams.sbir-start": _start_guard}


# ----------------------------------------------------------------------------------------------------------- stand-ins
def _review_standin(ctx):
    return scripts.sbir_drafts.review_standin(ctx)   # noqa: F821


def _fill_standin(ctx):
    return scripts.sbir_fill.fill_standin(ctx)   # noqa: F821


def _research_standin(ctx):
    return scripts.sbir_drafts.research_standin(ctx)   # noqa: F821


def _web_standin(ctx):
    return scripts.sbir_drafts.web_standin(ctx)   # noqa: F821


def _web_answer_standin(ctx):
    return scripts.sbir_drafts.web_answer_standin(ctx)   # noqa: F821


STANDINS = {"openteams-sbir-review": _review_standin, "openteams-sbir-fill": _fill_standin,
            "openteams-sbir-research": _web_answer_standin, "research:openteams-sbir-research": _web_standin,
            "research:openteams-sbir-review": _research_standin, "research:openteams-sbir-fill": _research_standin}


# ------------------------------------------------------------------------------------------------------------ checks
def check_final_once_released(record: dict, hub, before=None) -> list[str]:
    """openteams.sbir-final-once-released, a rule of every write of a batch or a submission. They are controlled documents that sit in
    their own workflow's hands: a released one is the record of what was decided and stays released (it is never revised, sent back or
    superseded), none is proposed for superseding, a batch is released by the lead's decision (never sent for review by hand) and is never
    discarded, and a submission is withdrawn only by the workflow's withdrawal (which says why)."""
    now, was = record.get("status"), (before or {}).get("status")
    kind = "batch" if record.get("resourceType") == "SbirBatch" else "submission"
    if was == "released" and now != "released":
        return [f"A released {kind} is the record of what was decided: it stays released, and is never revised or superseded."]
    if now == was:
        return []
    if now == "retiring":
        return [f"A {kind} is never proposed for superseding: it is released, and stays so."]
    if kind == "batch" and now == "review":
        return ["A batch is released by the lead's decision, never sent for review."]
    if kind == "batch" and now == "discarded":
        return ["A batch is never discarded: it is released when its month closes, even with no new topics."]
    if kind == "submission" and now == "withdrawn" and not str(record.get("withdrawn_reason") or record.get("withdrawn_because") or "").strip():
        return ["Withdraw a submission from its work (Withdraw it), which asks why: it is not withdrawn by hand."]
    return []


CHECKS = {"openteams.sbir-final-once-released": check_final_once_released}


# -------------------------------------------------------------------------------------------------------------- clock
def _collect(hub, now):
    return scripts.sbir_collect.collect(hub, now)   # noqa: F821


TICKS = {"openteams.sbir-collect": {"every": 60, "run": _collect, "name": "SBIR topics collection"}}
