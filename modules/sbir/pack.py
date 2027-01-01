"""SBIR opportunities: a monthly batch of new SBIR and STTR topics (collected by the clock from SBIR.gov, its website first and then its public API, or read
from an export a person attaches), an analyst agent's review of them against the company's own controlled documents (read through the step's sources), and the submissions the lead
picks from it: each accepted topic becomes an SBIR submission, a package of the submission template's documents that the analyst agent
fills field by field before the SME finishes it, a manager signs it off, document control releases it and the lead submits it to the agency. Which agencies,
programs and words, who leads, and the space the batches sit in are the organization's settings (``organization.sbir``, ``lib/config.py``).

What it holds: ``ACTIONS`` (open the month's batch, read an export, write the analyst's draft review into the record's own
Word document, keep it or drop it, pick the topics to research on the web and write what the researcher agent found, accept a batch (one submission for each topic the lead assigned in the table of its Word document), fill a chunk of a
submission's documents with the analyst's answers, write the closed batch's summary into its Word document, tell the lead and the managers of a withdrawal
or the agency's answer),
``PROVIDERS`` (what the analyst is shown: the topics, framed as words from outside, and a submission's kept review; what the researcher is shown: the topics alone), ``GUARDS`` (the hard
rules on its drafts and on a person's decisions on them, and the own words of a batch's start), ``STANDINS`` (the model-free analyst),
``TICKS`` (the collection, every 60 seconds, one ask at a time), ``MOVED`` (where the addresses of its two old pages lead),``OUTSIDE`` and ``UNREAD``. The other files, in ``lib/``, hold what these call.

The agent only drafts. What it reads of a stranger's words reaches it through ``OUTSIDE`` (below), so the core checks that every
step of it leads to a person's own decision (``nova/web_access.py``), and nothing is made or moved before that. The researcher agent reads the open web, so
it is given nothing of the company's or the analyst's (``lib/research.py``). The writes before a person reads
are ``UNREAD``'s: the review, as the agent wrote it, into the draft record's own Word document, under a note that no person has
checked it, for the lead to keep, send back or drop; what the researcher found, into a part of its own of the same draft; and the analyst's answers to one chunk of the fields of a submission's documents
(``fill.act_fill_document``) into that submission's draft documents, what it could not answer marked ``{REQUIRES INPUT}`` in red,
for the SME and then a manager and document control to read there before anything is released."""
import functools



# ----------------------------------------------------------------------------------------------------------- actions
def _act(part, name):
    def run(engine, run, step, params, actor):
        return getattr(getattr(lib, part), name)(engine, run, step, params, actor)   # noqa: F821
    return functools.wraps(getattr(getattr(lib, part), name))(run)   # noqa: F821 - so its code and docstring can be read (the Actions page)


ACTIONS = {"sbir.open-batch": _act("collect", "act_open_batch"), "sbir.load-export": _act("collect", "act_load_export"),
           "sbir.write-draft": _act("pages", "act_write_draft"),
           "sbir.keep-review": _act("pages", "act_keep_review"),
           "sbir.pick-research": _act("research", "act_pick_research"),
           "sbir.write-research": _act("research", "act_write_research"),
           "sbir.fill-document": _act("fill", "act_fill_document"), "sbir.close-fill": _act("fill", "act_close"),
           "sbir.accept-batch": _act("assign", "act_accept_batch"),
           "sbir.use-template": _act("assign", "act_use_template"),
           "sbir.new-template": _act("assign", "act_new_template"), "sbir.tell": _act("tell", "act_tell"),
           "sbir.write-summary": _act("summary", "act_write_summary"),
           "sbir.write-table": _act("tables", "act_write_table"),
           "sbir.read-assignees": _act("tables", "act_read_table_choices"),
           "sbir.pick-changes": lib.changes._going_on(lib.changes.act_pick, improve=False),
           "sbir.save-changes": lib.changes._going_on(lib.changes.act_save, changed=0),
           "sbir.check-dossier": lib.dossier.act_check,
           "sbir.write-dossier": lib.dossier.act_write,
           "sbir.without-dossier": lib.dossier.act_without,
           "sbir.start-scoring": lib.scores.act_start,
           "sbir.save-score": lib.scores.act_save,
           "sbir.scoring-next": lib.scores.act_next,
           "sbir.leave-suggestions": lib.scores.act_leave,
           "sbir.write-profile": lib.solicitation.act_write_profile,
           "sbir.supersede-profile": lib.solicitation.act_supersede}

# What each action gives back, as a literal too, read with ast: an organization's own version of one gives back each of these
# (nova/replaced.py).
ACTION_OUTPUT = {
    "sbir.open-batch": [{"name": "reference", "type": "string"}, {"name": "made", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "sbir.load-export": [{"name": "topics", "type": "number"}, {"name": "left_out", "type": "number"},
        {"name": "reference", "type": "string"}, {"name": "summary", "type": "text"}],
    "sbir.write-draft": [{"name": "opened", "type": "list"}, {"name": "summary", "type": "text"}],
    "sbir.keep-review": [{"name": "summary", "type": "text"}],
    "sbir.pick-research": [{"name": "topics", "type": "number"}, {"name": "summary", "type": "text"}],
    "sbir.write-research": [{"name": "topics", "type": "number"}, {"name": "summary", "type": "text"}],
    "sbir.fill-document": [{"name": "document", "type": "string"}, {"name": "written", "type": "number"},
        {"name": "marked", "type": "number"}, {"name": "rows", "type": "number"}, {"name": "left_blank", "type": "boolean"},
        {"name": "checked", "type": "boolean"}, {"name": "errors", "type": "list"}, {"name": "more", "type": "number"},
        {"name": "summary", "type": "text"}],
    "sbir.close-fill": [{"name": "left", "type": "number"}, {"name": "summary", "type": "text"}],
    "sbir.accept-batch": [{"name": "made", "type": "list"}, {"name": "summary", "type": "text"}],
    "sbir.use-template": [{"name": "found", "type": "boolean"}, {"name": "package", "type": "string"},
        {"name": "template", "type": "string"}, {"name": "summary", "type": "text"}],
    "sbir.new-template": [{"name": "template", "type": "string"}, {"name": "summary", "type": "text"}],
    "sbir.tell": [{"name": "told", "type": "list"}, {"name": "summary", "type": "text"}],
    "sbir.write-summary": [{"name": "written", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "sbir.write-table": [{"name": "written", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "sbir.read-assignees": [{"name": "chosen", "type": "list"}, {"name": "summary", "type": "text"}],
    "sbir.pick-changes": [{"name": "improve", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "sbir.save-changes": [{"name": "changed", "type": "number"}, {"name": "summary", "type": "text"}],
    "sbir.check-dossier": [{"name": "research", "type": "boolean"}, {"name": "summary", "type": "text"}],
    "sbir.write-dossier": [{"name": "areas", "type": "number"}, {"name": "summary", "type": "text"}],
    "sbir.without-dossier": [{"name": "summary", "type": "text"}],
    "sbir.start-scoring": [{"name": "next", "type": "string"}, {"name": "summary", "type": "text"}],
    "sbir.save-score": [{"name": "summary", "type": "text"}],
    "sbir.scoring-next": [{"name": "next", "type": "string"}, {"name": "summary", "type": "text"}],
    "sbir.leave-suggestions": [{"name": "placed", "type": "number"}, {"name": "summary", "type": "text"}],
    "sbir.write-profile": [{"name": "summary", "type": "text"}],
    "sbir.supersede-profile": [{"name": "superseded", "type": "list"}, {"name": "summary", "type": "text"}],
}

# What each action's params are, as a literal (read with ``ast`` from the bytes that are hashed, never run: nova/web_access.py
# ``read_action_params``): the field specs of nova/fields.py that the workflow editor draws a typed form from and that a workflow's step is
# checked against. Read from what the action reads of its params. An action that takes none is ``[]``, so a step may not give it any.
ACTION_PARAMS = {
    "sbir.open-batch": [],
    "sbir.load-export": [],
    "sbir.write-draft": [
        {"name": "title", "label": "Headline", "type": "string", "help": "a headline for the review, {{<step>.title}}"},
        {"name": "body", "label": "Review", "type": "text", "required": True, "help": "the analyst's review in words, {{<step>.body}}; nothing is written when it is empty"},
        {"name": "assessments", "label": "Assessments", "type": "json", "help": "one line for each topic, TOPIC | strong, possible or weak | yes or no | reason; text or a list of lines, {{<step>.assessments}}"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the analyst could not establish, {{<step>.gaps}}; written under the review"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the analyst agent's name, normally {{<step>.by_name}}; said in the note on its draft (\"the analyst agent\" when not given)"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person did the step (no note that nobody has checked it), otherwise an agent"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the draft when its agent read words from outside (kind web or words)"},
    ],
    "sbir.keep-review": [
        {"name": "title", "label": "Headline", "type": "string", "help": "a headline for the review, {{<step>.title}}"},
        {"name": "body", "label": "Review", "type": "text", "help": "the analyst's review in words, {{<step>.body}}; not needed with blank"},
        {"name": "assessments", "label": "Assessments", "type": "json", "help": "one line for each topic, TOPIC | strong, possible or weak | yes or no | reason; text or a list of lines, {{<step>.assessments}}"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the analyst could not establish, {{<step>.gaps}}; written under the review"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the analyst agent's name, normally {{<step>.by_name}}; said in the note on its draft (\"the analyst agent\" when not given)"},
        {"name": "person", "label": "Kept by", "type": "string", "help": "the person who keeps it, normally {{<step>.by_name}} (\"a person\" when not given)"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the draft when its agent read words from outside (kind web or words)"},
        {"name": "blank", "label": "Drop the draft", "type": "boolean", "help": "true: the batch's draft is dropped and its document says the month's topics alone"},
    ],
    "sbir.pick-research": [],
    "sbir.write-research": [
        {"name": "overview", "label": "Overview", "type": "text", "help": "what the research found across the topics, {{<step>.overview}}; each topic's own part is written from the agent's scratchpad"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the researcher could not establish, {{<step>.gaps}}; written at the end of the part"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the researcher agent's name, normally {{<step>.by_name}}; said in the note on what it wrote"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person finished the step in the agent's place: what the agent had kept by then is written, and nothing when it had kept nothing"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the answer when its agent read words from outside (kind web or words)"},
    ],
    "sbir.fill-document": [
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
    "sbir.accept-batch": [
        {"name": "by", "label": "Accepted by", "type": "member", "help": "the member who accepts the batch, normally {{<step>.by}}; the person who moved it when not given"},
    ],
    "sbir.use-template": [
        {"name": "template", "label": "Template", "type": "record", "of": "Template", "offer": "dms.released", "exact": True,
         "help": "the template the submission's documents are made from; when not given, the released template for the submission's agency and phase"},
        {"name": "strict", "label": "Refuse when none", "type": "boolean", "help": "true: with no released template the step fails in words instead of leaving the submission waiting in Template missing"},
    ],
    "sbir.new-template": [
        {"name": "start_from", "label": "Start from", "type": "record", "of": "Template", "exact": True,
         "help": "the template the new draft template is copied from; the organization's generic template when not given"},
    ],
    "sbir.tell": [
        {"name": "ref", "label": "Submission", "type": "record", "of": "SbirPackage", "exact": True,
         "help": "the submission it tells of; this record when not given"},
        {"name": "managers", "label": "Tell the managers too", "type": "boolean", "help": "true: each active manager is told as well as the SBIR lead"},
        {"name": "reason", "label": "Reason", "type": "text", "help": "why it was withdrawn, in the person's own words; the submission's own withdrawn reason when not given"},
        {"name": "answer", "label": "Agency's answer", "type": "text", "help": "what the agency said, in words; with it the notice tells of the answer, not a withdrawal"},
    ],
    "sbir.write-table": [
        {"name": "record", "label": "Record", "type": "record", "of": "*",
         "help": "the record whose Word file holds the table; this record when not given"},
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
    "sbir.read-assignees": [
        {"name": "record", "label": "Record", "type": "record", "of": "*",
         "help": "the record whose Word file holds the table; this record when not given"},
        {"name": "file", "label": "File field", "type": "string",
         "help": "the record's field that holds its Word file (file when not given)"},
        {"name": "field", "label": "Table field", "type": "string", "required": True,
         "help": "the record's table field the choices are written into"},
        {"name": "column", "label": "Row field", "type": "string", "required": True,
         "help": "the row's field of the drop-downs: the person chosen in each row is written to it"},
        {"name": "group", "label": "Group", "type": "string",
         "help": "the group a person chosen must be in (and be active)"},
        {"name": "key", "label": "Key field", "type": "string", "required": True,
         "help": "the row's field that names it, as sbir.write-table was given"},
        {"name": "key_extra", "label": "Field that tells alike keys apart", "type": "string",
         "help": "as sbir.write-table was given"},
        {"name": "title", "label": "Title field", "type": "string",
         "help": "the row's field said beside its key where a refusal names the row"},
        {"name": "none", "label": "When nobody is chosen", "type": "text",
         "help": "the refusal's words when no row has a person chosen; none given: that is not refused"},
        {"name": "missing", "label": "When the file has no drop-downs", "type": "text",
         "help": "the refusal's words when the Word file holds no such drop-downs (a document made before the table was put in it)"},
        {"name": "refusal", "label": "Leads a refusal", "type": "string",
         "help": "the words that start every refusal, such as 'Not accepted, the batch is still open.'"},
    ],
    "sbir.write-summary": [
        {"name": "how", "label": "How it closed", "type": "choice", "help": "accepted, rejected, nothing or closed (accepted when not given)", "choices": ["accepted", "rejected", "nothing", "closed"]},
        {"name": "by", "label": "Closed by", "type": "string", "help": "the name of the person who closed it, normally {{<step>.by_name}} (\"The lead\" when not given)"},
        {"name": "reason", "label": "Reason", "type": "text", "help": "the reason given for rejecting or closing the batch, normally {{<step>.comment}}"},
    ],
    "sbir.pick-changes": [
        {"name": "asked_again", "label": "Asked for again", "type": "json", "help": "true, or the outcome of the SME's task when it is score-again: the SME asked for this score, so the analyst agent changes nothing"},
    ],
    "sbir.save-changes": [
        {"name": "changes", "label": "Changes", "type": "json", "help": "{{<step>.changes}}: document | tag | the field's new words; a field an agent did not fill, or that a person changed since, is left as it is"},
        {"name": "done", "label": "What was done", "type": "json", "help": "{{<step>.done}}: number | done or left | what was changed, or why not, one line for each suggestion"},
        {"name": "agent", "label": "Changed by", "type": "string", "help": "the agent's name, normally {{<step>.by_name}}; the documents' history carries it"},
        {"name": "by_kind", "label": "Changed by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person finished the step in the agent's place"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the answer when its agent read words from outside (kind web or words)"},
    ],
    "sbir.check-dossier": [],
    "sbir.close-fill": [],
    "sbir.without-dossier": [],
    "sbir.write-dossier": [
        {"name": "argument", "label": "Strongest argument", "type": "text", "help": "the strongest argument for this proposal, {{<step>.argument}}; each area's own part is written from the agent's scratchpad"},
        {"name": "risks", "label": "Main risks", "type": "text", "help": "the main risks, {{<step>.risks}}"},
        {"name": "contradictions", "label": "Where the areas disagree", "type": "text", "help": "what one area says against another, {{<step>.contradictions}}"},
        {"name": "decisions", "label": "What a person must decide", "type": "text", "help": "what is left for a person to decide, {{<step>.decisions}}"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the agent's name, normally {{<step>.by_name}}; said in the note on the document"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person finished the step in the agent's place: what the agent had kept by then is saved, and nothing when it had kept nothing"},
        {"name": "comment", "label": "The SME's note", "type": "text", "help": "{{<step>.comment}}: what a person who finished the step in the agent's place wrote as they went on; said on the submission, and so to the fill"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the answer when its agent read words from outside (kind web or words)"},
    ],
    "sbir.start-scoring": [
        {"name": "again", "label": "Again", "type": "json", "help": "a full review once more, when a person asks for one: true, or the outcome of the SME's task when it is score-again; left out, a submission that has a score is not scored again"},
        {"name": "after_changes", "label": "After the changes", "type": "boolean", "help": "score the criteria alone, to see what the changes to the documents did; nothing is scored when nothing was changed"},
        {"name": "strict", "label": "Refuse when it cannot", "type": "boolean", "help": "true: when nothing here can score it, the step fails in words instead of going on without a score"},
    ],
    "sbir.scoring-next": [],
    "sbir.leave-suggestions": [],
    "sbir.save-score": [
        {"name": "score", "label": "Score", "type": "json", "help": "a whole number from 1 to 5, {{<step>.score}}; a check has none"},
        {"name": "why", "label": "Why", "type": "text", "help": "what keeps the score from the next level, or what the check found, {{<step>.why}}"},
        {"name": "passages", "label": "Passages", "type": "json", "help": "the lines it rests on, {{<step>.passages}}: document | heading | the words quoted; one that is not in its document is left out"},
        {"name": "suggestions", "label": "Suggestions", "type": "json", "help": "{{<step>.suggestions}}: document | heading or field | wrong or better | level, some or none | agent or person | what to change; one whose place is not there is left out"},
        {"name": "agent", "label": "Scored by", "type": "string", "help": "the agent's name, normally {{<step>.by_name}}; the scores and comments carry it"},
        {"name": "by_kind", "label": "Scored by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person finished the step in the agent's place: with no score, the scoring ends there"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the answer when its agent read words from outside (kind web or words)"},
    ],
    "sbir.write-profile": [
        {"name": "profile", "label": "Profile", "type": "json", "required": True, "help": "the analyst's guarded profile of the solicitation, {{<step>.profile}}; written into the record's fields and tables"},
        {"name": "gaps", "label": "What it could not establish", "type": "text", "help": "what the analyst could not establish, {{<step>.gaps}}; kept as a comment on the record"},
        {"name": "agent", "label": "Written by", "type": "string", "help": "the analyst agent's name, normally {{<step>.by_name}}; said in the note on its draft (\"the analyst agent\" when not given)"},
        {"name": "by_kind", "label": "Written by (kind)", "type": "string", "help": "{{<step>.by_kind}}: \"person\" when a person did the step (no note that nobody has checked it), otherwise an agent"},
        {"name": "outside", "label": "Read outside words", "type": "json", "help": "{{<step>.outside}}: the mark the hub put on the draft when its agent read words from outside (kind web or words)"},
    ],
    "sbir.supersede-profile": [
        {"name": "by", "label": "Checked by", "type": "member", "help": "the member who checked the new profile, normally {{<step>.by}}; the note on the older profiles is written as them"},
    ],
}


# --------------------------------------------------------------------------------------------------------- providers
def _provide_batch(engine, run, step, member):
    return lib.providers.provide_batch(engine, run, step, member)   # noqa: F821


def _provide_topic(engine, run, step, member):
    return lib.providers.provide_topic(engine, run, step, member)   # noqa: F821


def _provide_kept_review(engine, run, step, member):
    return lib.providers.provide_kept_review(engine, run, step, member)   # noqa: F821


def _provide_research_topics(engine, run, step, member):
    return lib.research.provide_topics(engine, run, step, member)   # noqa: F821


# What each provider gives, of which records, and whether it asks if its reader may open them: whoever approves a workflow that names
# one reads it (nova/context_actions.py). Written from what the code does: change it with the code.
PROVIDER_GIVES = {
    "sbir-batch": {"of": ["SbirBatch"], "asks": False,
        "gives": "the published text of every topic of the batch (its number, title, description, subtopics, solicitation, dates and link), and nothing of how it was rated or of the company"},
    "sbir-topic": {"of": ["SbirPackage", "SbirBatch"], "asks": False,
        "gives": "the published text of the submission's topic and solicitation, from the batch's copy, or the submission's title where that no longer holds it"},
    "sbir-kept-review": {"of": ["SbirBatch"], "asks": False, "reads": ["SbirPackage"], "beyond": ["whether the lead kept or dropped the review, which the batch's workflow holds",
                   "whether a limit keeps the batch from more people than the submission",
                   "the module's wording that marks web research as outside evidence"],
        "gives": "what the batch's kept review says of the submission's topic (its summary of the month, the topic's section, fit, recommendation, reason and web research), or, where the topic's section is not found, the month's summary and that it was not found, and no other topic's section; nothing where a limit keeps the batch from more people than the submission"},
    "sbir-research-topics": {"of": ["SbirBatch"], "asks": False,
        "gives": "the published text of the topics the kept review rated strong or possible, without the rating, the reason or the company's match"},
    "sbir-changes": {"of": ["SbirPackage", "Document"], "asks": False, "reads": ["DocumentFolder"], "beyond": ["which fields an agent filled and nobody has changed since",
                   "what each document's template says goes in a field, beyond who fills it",
                   "which documents are kept from more people than the submission",
                   "the module's rule that never offers a signature or certification field"],
        "gives": "the reviewer agent's open suggestions and the words of the fields they are about, from the submission's documents, but for a document that a limit keeps from more people than the submission"},
    "sbir-research-areas": {"of": ["SbirPackage", "SbirBatch", "SbirSolicitation", "Document"], "asks": False,
        "gives": "for each research area: the topic, the short brief from the month's review, what the solicitation's approved profile requires, the titles of the submission's fields still to fill with what goes in each, and the pages opened for earlier areas"},
    "sbir-dossier": {"of": ["SbirPackage"], "asks": False, "beyond": ["the module's standing note on how the research may be used"],
        "gives": "the submission's saved deep research in short: its overall summary, each area's summary and what was not finished"},
    "sbir-dossier-notes": {"of": ["SbirPackage"], "asks": False, "reads": ["Document"], "beyond": ["the organization's list of research areas",
                   "which part of which document is being filled now",
                   "what each document's template says goes in each field",
                   "which documents are kept from more people than the submission"],
        "gives": "the saved research notes in full of the areas that best match the fields being filled"},
    "sbir-facts": {"of": ["Document"], "asks": False, "reads": ["SbirPackage"], "beyond": ["the facts workbook itself, when an agent does the step",
                   "which document the organization names as its facts workbook",
                   "whether the submission's SME is still active, and what they may open",
                   "the last released version of the workbook while a new one is being revised",
                   "whether a limit keeps the workbook from more people than the submission",
                   "the module's rules for which past performance and capability claims may be shown",
                   "the module's note on how unknown and unchecked facts are to be treated"],
        "gives": "the released facts workbook's company profile, compliance, checked past performance and capability statements, as far as the submission's SME (not whoever does the step) may read it"},
    "sbir-scoring-documents": {"of": ["SbirPackage", "Document", "SbirSolicitation"], "asks": False, "reads": ["DocumentFolder"], "beyond": ["what each score means, which is written in a module's code",
                   "how much the reviewer's model can hold",
                   "which documents and solicitation profiles are kept from more people than the submission"],
        "gives": "the words of the submission's documents, the topic, what the solicitation's approved profile asks and what each score means, but for a document left blank or one that a limit keeps from more people than the submission"},
    "sbir-scoring-next": {"of": ["SbirPackage", "Document", "SbirSolicitation"], "asks": False, "reads": ["DocumentFolder"], "beyond": ["which fields an agent filled and nobody has changed since, and the documents each was written from",
                   "what each check asks the reviewer to do, which is written in the module's code",
                   "Nova's own measuring of what is over a limit",
                   "how much the reviewer's model can hold",
                   "which documents and solicitation profiles are kept from more people than the submission"],
        "gives": "the criterion or check to do next and, for a check, the statements agents wrote with the company documents they cite, what is left blank and why, what is over a limit and the words of the submission's documents, but for one that a limit keeps from more people than the submission"},
    "sbir-left-to-score": {"of": ["SbirPackage"], "asks": False,
        "gives": "the names of the criteria of the submission still to score"},
    "sbir-left-to-check": {"of": ["SbirPackage"], "asks": False,
        "gives": "the titles of the checks of the submission still to make"},
    "sbir-before-approval": {"of": ["SbirPackage", "Document"], "asks": True,
        "gives": "which documents are left blank and why, the reviewer agent's score in short and the captions of the figures Nova drew, naming only what its reader may open"},
    "sbir-solicitation": {"of": ["SbirSolicitation"], "asks": False, "beyond": ["how much the model reading it can hold",
                   "the whole of a very long file, and where each page ends"],
        "gives": "the words of the solicitation file of the record the step is about, as many as the model reading them can hold"},
    "sbir-asks": {"of": ["SbirSolicitation"], "asks": False, "reads": ["SbirPackage", "Document"], "beyond": ["which document is being filled now, and whether it is needed only at times and no person has written in it",
                   "whether a limit keeps a solicitation profile from more people than the submission"],
        "gives": "what the solicitation's approved profile asks of the submission's phase: its sections, portal parts, options and page limits"},
}
PROVIDER_WORDS = {
    "sbir-batch": "the topics of this batch",
    "sbir-topic": "the submission's topic and solicitation",
    "sbir-kept-review": "what the batch's kept review says of this topic",
    "sbir-research-topics": "the topics to research",
    "sbir-changes": "the reviewer's suggestions that may be acted on",
    "sbir-research-areas": "the areas to research for this submission",
    "sbir-dossier": "the submission's deep research, in short",
    "sbir-dossier-notes": "the research notes for the fields being filled",
    "sbir-facts": "the organization's facts workbook",
    "sbir-scoring-documents": "the documents every criterion is scored from",
    "sbir-scoring-next": "the criterion or check to do next",
    "sbir-left-to-score": "the criteria still to score",
    "sbir-left-to-check": "the checks still to make",
    "sbir-before-approval": "what to know before approving the submission",
    "sbir-solicitation": "the words of the solicitation file",
    "sbir-asks": "what the solicitation asks of this phase",
}
PROVIDERS = {"sbir-batch": _provide_batch, "sbir-topic": _provide_topic, "sbir-kept-review": _provide_kept_review,
             "sbir-research-topics": _provide_research_topics,
             "sbir-changes": lib.changes.provide_changes,
             "sbir-research-areas": lib.dossier.provide_areas,
             "sbir-dossier": lib.dossier.provide_dossier,
             "sbir-dossier-notes": lib.dossier.provide_notes,
             "sbir-facts": lib.facts.provide,
             "sbir-scoring-documents": lib.scores.provide_documents,
             "sbir-scoring-next": lib.scores.provide_next,
             "sbir-left-to-score": lib.scores.provide_left_to_score,
             "sbir-left-to-check": lib.scores.provide_left_to_check,
             "sbir-before-approval": lib.scores.provide_before_approval,
             "sbir-solicitation": lib.solicitation.provide,
             "sbir-asks": lib.solicitation.provide_asks}

# Of the company's bid workbook, no agent finds or reads the rows that no chunk is given (nova/agent_reads.py).
AGENT_READS = {"sbir.bid-workbook": lib.facts.agent_part}   # noqa: F821

# What the core's check of outside work reads (nova/web_access.py): the providers whose words strangers wrote. A step an agent
# does that reads one is outside work, so its answer is only a draft a person decides on. sbir-kept-review is listed too: it carries
# the kept review, itself made of words from outside. Written as a literal table: it is read with ast, never run.
OUTSIDE = {"sbir-batch": "the titles and descriptions of solicitation topics (SBIR and STTR ones, for instance), written by the agencies and whoever republished them",
           "sbir-topic": "the title and description of one solicitation topic (an SBIR or STTR one, for instance) and its solicitation, written by the agency",
           "sbir-kept-review": "the batch's kept review of a month's topics, made of words from outside, and what an agent found on the web about one of them",
           "sbir-research-topics": "the titles and descriptions of the solicitation topics to research (SBIR and STTR ones, for instance), written by the agencies and whoever republished them",
           "sbir-changes": "the suggestions of the reviewer agent and the fields they are about, written by agents that read the web and the agency's words",
           "sbir-research-areas": "the topic, its solicitation's requirements and the first web research on it, for each area to research, written by the agency and by an agent that read the web",
           "sbir-dossier": "the deep research made for one submission, in short, written by an agent after it read pages on the web",
           "sbir-dossier-notes": "the deep research made for one submission, the areas that match the fields being filled, written by an agent after it read pages on the web",
           "sbir-scoring-documents": "the documents of one submission, written by an agent that read the web, with the topic and the solicitation, written by the agency",
           "sbir-scoring-next": "what the reviewer looks at next in one submission: a criterion in the agency's words, or statements and documents written by an agent that read the web",
           "sbir-solicitation": "the text of one solicitation, written by the agency"}

# The automations that may carry an outside-work step's answer before a person has read it (nova/web_access.py): the one unread
# automation on the edge out of each of the agents' steps. The review's writes the draft, as the agent wrote it, into the draft
# record's own Word document, under a note that no person has checked it; the person's next step reads it there and keeps it, asks
# for another draft or drops it. The research's adds what the researcher found on the web to the end of the same draft document, for the
# lead to read while assigning the topics. The submission's writes the agent's answers into the submission's draft documents and nothing
# else; the SME's finishing and the two signatures follow, and nothing is made, moved or released before. A literal table, read
# with ast, never run.
UNREAD = {"sbir.write-draft": {
              "params": ["title", "body", "assessments", "gaps", "agent", "by_kind", "outside"],
              "words": "writes the analyst agent's review, as it wrote it, into the batch's own Word document while the batch is a draft, "
                       "under a note that no person has checked it, for the lead to keep, send back or drop"},
          "sbir.write-research": {
              "params": ["overview", "gaps", "agent", "by_kind", "outside"],
              "words": "adds what the researcher agent found on the web about each topic, as it wrote it, at the end of the batch's own Word document "
                       "while the batch is a draft, under a note that an agent which reads the web wrote it and no person has checked it, every "
                       "address it had not opened taken out, and keeps the same words on the batch by topic, for the lead to read while assigning "
                       "the topics"},
          "sbir.fill-document": {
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
                       "that nobody has written in; a person takes the mark off with one move, and whoever approves the package is shown it)"},
          "sbir.save-changes": {
              "params": ["changes", "done", "agent", "by_kind", "outside"],
              "words": "writes the analyst agent's changes into a submission's draft documents, once, after the first score: only in fields an agent "
                       "filled that no person has changed since, at the places the reviewer agent named, each said in the document's history; what was "
                       "done about each suggestion is kept beside it"},
          "sbir.write-dossier": {
              "params": ["argument", "risks", "contradictions", "decisions", "agent", "by_kind", "comment", "outside"],
              "words": "saves the analyst agent's deep research, as it wrote it, as one internal Word document on the submission, under a note that no "
                       "person has checked it, every address it had not opened and every document it was not shown taken out; the fill of the "
                       "submission's draft documents uses it at once, and nothing of it is sent to the agency"},
          "sbir.save-score": {
              "params": ["score", "why", "passages", "suggestions", "agent", "by_kind", "outside"],
              "words": "saves the reviewer agent's score of a submission's draft documents and its suggestions on the submission, labelled as an "
                       "agent's estimate, every quoted passage that is not in its document and every suggestion whose place is not there left out; it "
                       "changes no document, stops nothing, and nothing of it is sent to the agency"},
          "sbir.write-profile": {
              "params": ["profile", "gaps", "agent", "by_kind", "outside"],
              "words": "writes the fields and tables of the analyst agent's profile of a solicitation, as it wrote them, into the draft profile, for "
                       "the SBIR lead to check, edit and approve or send back"}}


# ------------------------------------------------------------------------------------------------------------ guards
def _review_guard(values, ctx, hub=None):
    return lib.guards.guard_review(values, ctx, hub=hub)   # noqa: F821


def _start_guard(values, ctx, hub=None):
    return lib.guards.start_allowed(values, ctx, hub=hub)   # noqa: F821


def _start_note(values, ctx, hub=None):
    return lib.guards.start_note(values, ctx, hub=hub)   # noqa: F821


def _fill_guard(values, ctx, hub=None):
    return lib.fill.guard_fill(values, ctx, hub=hub)   # noqa: F821


def _template_guard(values, ctx, hub=None):
    return lib.assign.guard_pick(values, ctx, hub=hub)   # noqa: F821


def _research_guard(values, ctx, hub=None):
    return lib.research.guard_research(values, ctx, hub=hub)   # noqa: F821


GUARDS = {"sbir-review": _review_guard, "sbir-research": _research_guard, "sbir-fill": _fill_guard, "sbir-template": _template_guard,
          "sbir.start": _start_guard, "sbir.start-note": _start_note,
          "sbir-improve": lib.changes.guard_changes,
          "sbir-dossier": lib.dossier.guard_dossier,
          "sbir-reviewer": lib.scores.guard_scores,
          "sbir-solicitation": lib.solicitation.guard}


def _unless_checked_otherwise(skill, guard):
    """``guard``, but for a run that is on a version of its workflow that runs none of the module's code and whose skill has a check
    of its own: that answer is asked only that check (``lib/config.py``, ``checked_otherwise``)."""
    def run(values, ctx, hub=None):
        if hub is not None and lib.config.checked_otherwise(hub, skill, ctx):   # noqa: F821
            return []
        return guard(values, ctx, hub=hub)
    return run


# (the two of a start are named by the version that names them, and by no other)
GUARDS = {name: guard if name.startswith("sbir.") else _unless_checked_otherwise(name, guard) for name, guard in GUARDS.items()}


# ----------------------------------------------------------------------------------------------------------- stand-ins
def _review_standin(ctx):
    return lib.drafts.review_standin(ctx)   # noqa: F821


def _fill_standin(ctx):
    return lib.fill.fill_standin(ctx)   # noqa: F821


def _research_standin(ctx):
    return lib.drafts.research_standin(ctx)   # noqa: F821


def _web_standin(ctx):
    return lib.drafts.web_standin(ctx)   # noqa: F821


def _web_answer_standin(ctx):
    return lib.drafts.web_answer_standin(ctx)   # noqa: F821


STANDINS = {"sbir-review": _review_standin, "sbir-fill": _fill_standin,
            "sbir-research": _web_answer_standin, "research:sbir-research": _web_standin,
            "research:sbir-review": _research_standin, "research:sbir-fill": _research_standin,
            "sbir-improve": lib.changes.standin,
            "research:sbir-improve": lib.changes.reading_standin,
            "sbir-dossier": lib.dossier.answer_standin,
            "research:sbir-dossier": lib.dossier.area_standin,
            "sbir-reviewer": lib.scores.standin,
            "research:sbir-reviewer": lib.scores.reading_standin,
            "sbir-solicitation": lib.solicitation.standin}


# ------------------------------------------------------------------------------------------------------------ checks
def _frozen(hub, record: dict) -> bool:
    """Whether its workflow holds what is in the submission frozen where it stands, which is where it is withdrawn."""
    rt, _ = hub.moves_on(record)
    return rt is not None and hub.package_hold(rt, rt.state_of(record)) == "frozen"


def check_final_once_released(record: dict, hub, before=None) -> list[str]:
    """sbir.final-once-released, a rule of every write of a batch or a submission. They are controlled documents that sit in
    their own workflow's hands: a released one is the record of what was decided and stays released (it is never revised, sent back or
    superseded), none is proposed for superseding, a batch is released by the lead's decision (never sent for review by hand) and is never
    discarded, and a submission is withdrawn only by the workflow's withdrawal (which says why)."""
    now, was = record.get("status"), (before or {}).get("status")
    kind = "batch" if record.get("resourceType") == "SbirBatch" else "submission"
    def decided(r: dict | None) -> bool:   # a batch is in force; a submission is released, which no mark says (a package is never in force)
        return bool(r) and (hub.marked({"resourceType": record.get("resourceType"), **r}, "finished") if kind == "batch" else r.get("status") == "released")

    if decided(before) and not decided(record):
        return [f"A released {kind} is the record of what was decided: it stays released, and is never revised or superseded."]
    if now == was:
        return []
    if now == "retiring":
        return [f"A {kind} is never proposed for superseding: it is released, and stays so."]
    if kind == "batch" and hub.marked(record, "locked") and not hub.marked(record, "finished"):
        return ["A batch is released by the lead's decision, never sent for review."]
    if kind == "batch" and hub.marked(record, "put_aside"):
        return ["A batch is never discarded: it is released when its month closes, even with no new topics."]
    if kind == "submission" and _frozen(hub, record) and not str(record.get("withdrawn_reason") or record.get("withdrawn_because") or "").strip():
        return ["Withdraw a submission from its work (Withdraw it), which asks why: it is not withdrawn by hand."]
    return []


CHECKS = {"sbir.final-once-released": check_final_once_released}


# ------------------------------------------------------------------------------------------------ cards and pages
# lib/month.py: where the addresses of the two pages lead that are views now
MOVED = {**lib.month.MOVED}   # noqa: F821


# -------------------------------------------------------------------------------------------------------------- clock
def _collect(hub, now):
    return lib.collect.collect(hub, now)   # noqa: F821


TICKS = {"sbir.collect": {"every": 60, "run": _collect, "name": "SBIR topics collection"}}


# ---------------------------------------------------------------------------------------------------------- upgrades
# what a newer version does to records an older one left, each run once
UPGRADES = {
    "sbir-1-space-roles": lib.upgrades.upgrade_space_roles,
    "sbir-2-researcher-reach": lib.upgrades.upgrade_researcher_reach,
    "sbir-3-reviewer-reach": lib.upgrades.upgrade_reviewer_reach,
    "sbir-4-review-lists": lib.upgrades.upgrade_review_lists,
    "sbir-5-analyst-lists": lib.upgrades.upgrade_analyst_lists,
    "sbir-6-batch-list": lib.upgrades.upgrade_batch_list,
    "sbir-7-page-state": lib.upgrades.upgrade_page_state,
    "sbir-8-archive-retired-agencies": lib.upgrades.upgrade_retired_agencies,
}
