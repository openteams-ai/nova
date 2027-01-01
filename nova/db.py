"""The hub's database: MongoDB (see ``store``). This module is the statement of what is stored: ``SHAPES`` names every
collection, how its ``_id`` is built and the fields of its documents; ``INDEXES`` names its indexes. A field or a
collection that is not written down here fails the tests (``tests/conftest.py``, ``stored_as_written_down``): add it
here when you add it, and take it out when nothing writes it any more.

The same in every collection:

* ``_id`` is the document's key, built as its collection says below. The fields it is built from (``id``, ``seq``,
  ``workflow_id`` and ``version``...) are kept beside it, so code reads ``doc["id"]``.
* A value with parts is stored with its parts: ``members.profile``, ``runs.ctx``, ``runs.steps``, ``runs.laps``, ``items.output``,
  ``events.data``, ``records.data``, ``record_versions.data``, ``settings.value``.
* A flag is 0 or 1 (``tokens.revoked``, ``sessions.revoked``, ``portal_sessions.revoked``, ``items.persons_only``,
  ``outbox.escalated``). ``items.escalated`` is not a flag: it is how many times the item has gone up. An optional
  field with nothing in it is ``None``.
* A time is an ISO 8601 string in UTC (``store.utcnow``), named ``at`` or ``..._at``. The live editing collections
  (``live_*``) keep seconds since the epoch instead, since they only compare and subtract them.
* Numbers in order come from ``store.next_seq(name)``: ``outbox.id`` ("outbox"), ``items.n`` ("items"), ``runs.n`` ("runs"),
  an import's number (``importer.run``, "imports"; named by its ``records.imported`` event) and a
  record's key, ``records.key`` (ENG-12: its type's key and ``records.kn``, its number within that key, counted as
  "key:<type key>" and never reset; a type under another without a key of its own shares its parent's; a type keyed
  from a record, ``key = { from = ... }``, counts "key:<the code that record holds>", claimed, at 0, when the code is
  written (``holder``: the record that holds the code, inserted with the claim, which is what refuses a second), and the key a record was given by one scope it loses on moving to another is named by a
  ``record.rekeyed`` event, ``data.from_key``), and a
  record's own number (``records.number``, for a type with ``[number]``), counted per series as
  "number:<type>:<series>" (``schema.number_series``), the type being the one that numbers (``records.number_of``:
  the types under it number in its series).
  ``events.seq`` does not: it is the head's plus one and is the event's ``_id``, so two writers cannot both append
  (``track.py``).

What the lists below cannot say:

``runs.steps`` is ``{step id: {"state": pending | active | waiting | done | skipped | failed, ...}}`` (a block
automation run by a worker is also queued, then running; ``runs.jobs`` lists those, None when there are none) and ``runs.ctx``
what each step produced, with ``ctx.run`` (the run's own: record, subject, started_by, parent, previous, origin...)
and ``ctx.input``. ``runs.status`` is running, completed or cancelled. ``runs.refs`` is every record the run carries;
``runs.waits_on`` the record its waits can see ("*": any), ``runs.resting`` that nothing is to be done about it;
``runs.item`` its one work item (None: its workflow asks nothing of anyone); ``runs.at`` where its record is, for a
workflow state the record's own field has no value for; ``runs.picks`` the people chosen for work not started yet.
``items.status`` is open, claimed, held, waiting, done or cancelled;
``items.kind`` task, gate, wait, notice or hold. A notice to a person who follows a record carries ``output.follows``
(its reference) and counts the changes it tells of in ``items.repeats``, one open notice for each follower and record. ``items.n`` is the item's number in order of creation: work on a
record shows its record's key, work on no record the organization's code and ``n`` (HFM-12).
``records.key`` is the record's key (ENG-12), kept in its data too (``meta.key``); a record of a type in another
store has none. ``records.workflow`` is the workflow a record follows, by id, given when it is made and kept in its data too
(``meta.workflow``); a record of a type that names none, or in another store, has none. ``records.assignee``
is the person who has the record (``nova/assignees.py``), kept in its data too (``meta.assignee``), and ``records.reporter`` who asked for it (``nova/reporters.py``,
``meta.reporter``). ``meta.agent`` is the agent asked to write a draft beside whoever has it (``nova/agent_drafts.py``). A record made
of an agent's kept words has ``meta.kept`` (``{by, at, outside}``): written by the core alone, carried by every version. So has one
an agent wrote into that nobody has read yet (``meta.unread``, ``nova/agent_writes.py``), until a person has.
``records.by_model`` is the model client that changed the record (or set going what did), until a person writes it or
tries its failed step again; a wait ending, a scheduled sweep or work a later write starts does not put such a record
into force (``nova/acting.py``).
``records.number`` is a numbered type's number (INV-2026-0012), the same as in its data, unique within its series'
types (``records.number_of``, the type that numbers them). ``outbox.status`` is queued,
sending, sent, delivered, failed, refused, withdrawn, held or dropped; ``outbox.names`` the records its words name or were read from besides
those its work says, ``outbox.held_for`` those it is held for, and ``outbox.again_at`` when it was sent after that; ``outbox.address`` is where a message to an outside party's
record went (its type's ``contact`` field, as it was when the message was queued; None otherwise), and
``outbox.files`` the files it carries, ``[{blob, name, contentType, size}]``.
``records.words`` is every word of the record's values, folded (a search matches the start of one, by index), but those of a
field its type says ``"search": false`` of;
``records.search_parts`` the same per data class, for a type with classed fields (the record without any of them as
``c = "_"``, then with only one class's), so a reader's search looks only where they may read; ``ix`` stamps what
they were built from (``Hub._search_stamp``).
``record_versions.refs`` is every "Type/id" string in that version's data: the access report finds what was ever
about a subject by it. ``record_versions.comment_links`` is where that version's comment names a record by its key
(``[{"at", "key"}]``, ``nova/keylinks.py``), kept only when the comment's words hold the key there.
``signin_failures`` is keyed by a member's id, and by the portal's own keys ("portal client <address>",
"portal id <hash>"). ``setup_codes.used_at`` is the time a code was used, or "superseded <time>".
Files (attachments) are in GridFS (``store.put_file``; the collections ``files.files`` and ``files.chunks``), named
by their SHA-256, with metadata size contentType data_class added_by at, and adders (everyone who added those bytes)
and records (every record that named it); ``Hub.add_file`` adds one, a record names one only for a writer who could
already get at it (``Hub._check_files_named``), and ``Hub.read_file`` reads one through a record that names it.
"""

from __future__ import annotations

import os

from . import lockout
from .store import Store, utcnow  # noqa: F401  (utcnow is imported from here across the hub)

# collection: (how its _id is built, its fields)
SHAPES = {
    "settings": ("the key", "value"),
    "counters": ("the sequence's name", "n holder"),
    # the counter of each collection the process keeps (store.py): raised in the transaction of each write to it
    # (and, while everyone is locked out for an upgrade, the mark "upgrade" that says so: nova/lockout.py)
    "cache_gens": ("the collection's name", "gen tok token owner host pid state at until"),
    # the text of each version of a Frame a policy change or an agent's profile names (nova/frames.py), as it was read from the
    # organization's Frames registry: written once, never changed; what an agent is given is this copy
    "frame_copies": ("the sha256 of its text", "name version description text chars unseen fetched_at fetched_by"),
    # the organization's overlay as Nova keeps and runs it (nova/overlay_store.py): one document per distinct contents;
    # files: a list of {path, data}; source: the folder a reviewed candidate was read from
    "overlay_files": ("the files digest", "folder version kept_at kept_by source files"),
    # the modules in force as Nova keeps and runs them (nova/module_store.py): one document per distinct contents of each;
    # files: as above; package: of files that came in a signed package, {manifest, signature, sha256}
    "module_files": ('"module@files digest"', "module version kept_at kept_by files package"),
    "locks": ('"writer": the lease of the one writer (store.py); "seed-load": the mark of a seed load not finished',
              "owner until host pid token at"),
    # members, roles and what they may do
    # external_id: the Tapas name of the person (unique; ``Hub.member_by_tapas``). tapas_hash: the full sha256 of their
    # Tapas identity (iss, newline, sub), kept once an MCP call matched it to them (``Hub.member_by_tapas_hash``)
    # sign_in: {groups, gave, kept}: the groups they are in where they sign in, and which of theirs here came that way
    # (``nova/sign_in_groups.py``)
    "members": ("id", "id kind name title email sponsor status profile prefs created_at answers_from external_id "
                      "tapas_hash sign_in"),
    # Nova as a Tapas app (nova/tapas_people.py): who asked to be added, and the emails an admin invited ahead
    "access_requests": ("the Tapas name", "id username email display groups at seen_at"),
    "access_invites": ("the email, lower-cased", "email roles invited_by at"),
    # people_only: 1 when only a person may hold the role (an agent or service is refused it); agents_only: 1 when only an agent or
    # service may hold it (a person is refused it); made_by: the person who proposed
    # a role or data class made under Settings (approved by another): None for one a pack or module brought
    # changed_by: the person who proposed the organization's change to a role or data class its own pack brought (approved by
    # another); pack_text: what the pack said of it when that was first changed, which an upgrade of the pack is compared with
    "roles": ("id", "id name description module people_only agents_only chat_may_act made_by changed_by pack_text"),
    # copy_of: the scheme whose lists a record type's own one was copied from (to core contract 1.350); restricted: as the overlay says it;
    # in_step: the version of the standard permission specification kept with the lists (``nova/permission_lines.py``), on its own scheme only,
    # where ``usual`` is the one chosen for records in no space, ``written`` says that Standard has lists of its own, and ``has_fields`` that
    # some specification limits a field
    "data_classes": ("id", "id name description module made_by changed_by pack_text copy_of restricted in_step usual written has_fields"),
    # a change to the organization's access, settings and outside reach proposed under Settings, one document per version, approved
    # by a policy owner other than whoever proposed it: kind is data_class, role, setting, hosted, internet, frames or code; key says which
    # (the class or role id, the setting's key, "agent|model", "allow_domains", "everyone", the member's id); payload is what it would put in force.
    # rule: [a second person is asked, the owner may approve alone], as the workflow said when it was asked for (Hub.kept_rule)
    "policy_changes": ('"kind|key@version"', "kind key version status payload author note created_at approved_by approved_at rule with_version"),
    "tuples": ('"object#relation@subject"', "object relation subject"),
    "tokens": ("token_hash", "token_hash member label created_at revoked issued_by scope servers client"),
    # issued_by, approved_by: who gave the code it was set with, and the second policy owner who approved that code (nova/credentials.py)
    # own: the member has changed it themselves since (``Hub.way_held``)
    "passphrases": ("member", "member hash set_at set_by issued_by approved_by own"),
    # waits: the proposal (``policy_changes``) that has to be approved before the code does anything
    "setup_codes": ("code_hash", "code_hash member issued_by created_at expires_at used_at approved_by waits"),
    "sessions": ("session_hash", "session_hash member created_at expires_at revoked"),
    "signin_failures": ("member, or the portal's key", "member count first_at locked_until"),
    # definitions under change control: one document per version. was: on a version an overlay handed over to a module
    # (nova/handover.py), what it was before: its id and its text as approved, where it was renamed, and whose it was. together: on a version
    # proposed with others, of whatever kind, the id they all share (``Hub.propose_together``): approved, declined and withdrawn as one.
    # based_on: the version whose text it carries on. kept_at, begun_on, drafted_at: on a draft (``nova/definition_drafts.py``), when it was
    # last kept and the version in force then; and on one that was sent, when it was begun. rules: who approves it, as Setup's
    # workflow said when it was proposed (``Hub.second_person_asked``). theirs: the organization's own text, not one Nova keeps in step
    "workflow_versions": ('"workflow_id@version"', "workflow_id version status source author note created_at "
                                                   "approved_by approved_at module based_on replaced_by together was "
                                                   "kept_at begun_on drafted_at stage rules asks_records moves moves_after named_in takers"),
    "block_versions": ('"block_id@version"', "block_id version status source author note created_at approved_by "
                                             "approved_at module based_on replaced_by together was "
                                             "kept_at begun_on drafted_at stage rules"),
    "type_versions": ('"type_id@version"', "type_id version status source author note created_at approved_by "
                                           "approved_at module based_on replaced_by together was "
                                           "kept_at begun_on drafted_at stage rules unread_under"),
    "view_versions": ('"view_id@version"', "view_id version status source author note created_at approved_by "
                                           "approved_at module based_on replaced_by together was stage rules"),
    "screen_versions": ('"screen_id@version"', "screen_id version status source author note created_at approved_by "
                                               "approved_at module based_on replaced_by together was "
                                               "kept_at begun_on drafted_at stage rules pick"),
    "action_versions": ('"action_id@version"', "action_id version status source author note created_at approved_by "
                                               "approved_at module based_on replaced_by together was "
                                               "kept_at begun_on drafted_at stage rules"),
    "skill_versions": ('"skill_id@version"', "skill_id version status source author note created_at approved_by "
                                             "approved_at module based_on replaced_by together was "
                                             "kept_at begun_on drafted_at stage rules"),
    "gate_versions": ('"gate_id@version"', "gate_id version status source author note created_at approved_by "
                                           "approved_at module based_on replaced_by together was "
                                           "kept_at begun_on drafted_at stage rules"),
    "settings_versions": ('"settings_id@version"', "settings_id version status source author note created_at approved_by "
                                                   "approved_at module based_on replaced_by together was "
                                                   "kept_at begun_on drafted_at stage rules"),
    "setup_versions": ('"setup_id@version"', "setup_id version status source author note created_at approved_by "
                                             "approved_at module based_on replaced_by together was "
                                             "kept_at begun_on drafted_at stage rules theirs"),
    "agent_profile_versions": ('"agent_id@version"', "agent_id version status profile source author note created_at rule "
                                                     "approved_by approved_at based_on reduction"),
    # the models off the premises the organization listed for an agent itself: one policy owner's proposal of the agent's
    # profile and another's approval of it (Hub.organization_hosted), beside the pack's [[models.hosted]]
    # files: 1 when the approval also lets the agent be given files on that model (a change of settings, ``policy_changes``)
    "hosted_listings": ('"agent_id|spec"', "agent_id spec provider region version author approved_by approved_at files"),
    # custom agents on chosen documents (removed with Nova's own chat; what they left stays here, shown by nothing): one
    # document per version of an agent's instructions and sources. ``source_docs`` and ``source_passages`` are the index
    # of a workflow step's documents (nova/sources.py), rebuilt by content hash; a file agents are given only in part has a second
    # row, "...~agent", made of that part (nova/agent_reads.py)
    "agent_source_versions": ('"agent_id@version"', "agent_id version status name title instructions sources "
                                                    "talk_roles model sponsor source author note created_at "
                                                    "approved_by approved_at based_on"),
    "source_docs": ('"Type/id#field" or "Type/id#file:<sha16>"', "ref kind field blob name title hash extractor n words "
                                                                 "total pages cut note at"),
    "source_passages": ('"doc:n"', "doc ref n where text terms tf len"),
    # records
    # the records the parts in force ship (nova/shipped.py). module: whose files ("": the organization's own); text: its
    # fields as those files say them; took: the text the record last took; content: what it said right after; added: rows of
    # other parts, {part: {field: [...]}}; aside: why it was put aside with its module; before: {version, of, wrote}, what an
    # upgrade to version ``of`` wrote and the version before; waiting: why it could not be written yet
    "shipped_records": ('"Type/id"', "module version text took content added aside before waiting limited at"),
    "records": ('"Type/id"', "type id key kn workflow assignee reporter number number_of subject scope view_in data "
                             # limits: who may see and who may change it, {see|change: {people groups by at why opened}}; limit: the nearest limit on
                             # seeing at or above it; limit_above: of a limited one, those above it (nova/limits.py)
                             "limits limit limit_above "
                             "version updated_at words search_parts ix by_model links_kept"),   # links_kept: a deleted one's links made by hand
    "record_versions": ('"Type/id@version"', "type id version data refs actor run_id via at comment comment_links authors commented"),
    "links": ('"from_ref|rel|to_ref"', "from_ref rel to_ref hand"),
    "titles": ('"Type/id"', "type key"),                 # the title folded, for types with formatted text
    "mention_names": ('"Type/id|key"', "from_ref type key"),   # a title, key or identifier named by [[...]] in it
    "mentions": ("id", "id ref who member kind by anchor field file comment thread quote passage around at item run answered answered_at declined declined_at source deleted follow_up tool_calls read_docs writer edited step seen"),
    # a person's own choice about a record (nova/following.py): asked (they chose to follow), commented (following
    # came with their comment) or off (they stopped, which also stops a type's ``followers`` naming them); a person a
    # type's ``followers`` names and who never chose has no row
    "follows": ('"member|Type/id"', "member ref how at"),
    # a record that a space lists beside what it holds (nova/space_lists.py): its place in the list, never a part of the record
    "space_lists": ('"the space\'s Type/id|Type/id"', "space ref section needed_by rank by at"),
    # the lessons a person finished (nova/learn.py), "" when they put the offer of one away: theirs alone, told to nobody and
    # not on the track
    "lessons_done": ('"member|lesson"', "member lesson at"),
    # what each person has open in the left panel and pinned to its top (nova/panel.py), theirs alone
    "panels": ("the member's id", "open shut pins"),
    # what a person's chat asked that waits for one yes on a page (nova/chat_asks.py); no seed or export carries it
    "chat_asks": ("ask-<hex>", "kind target by client args about ref at mark"),
    "office_drafts": ("the file's id (signed, opaque)", "ref field origin base working name contentType modified "
                                                        "editors lock joined was refused updated_at saved_at opened_at open_edit open_read in_force past saves save_result conflict words coedit left writers spent"),
    # a comment written inside an office file that Nova has sent on (by what edits files here, ``EDITING``): one
    # row per comment text, so a saved file sends each new comment or reply once; ``key``, ``sent_key`` and ``thread``
    # (the first comment's ``key``) are the editor's names for them, ``sent_to`` the members it was sent to
    # an agent's answer to a comment in an office file, waiting for the file to be closed (``reply`` of ``EDITING``): it is
    # written into the file's own comment thread when the sitting ends (``applied``), or said not to fit (``why``); one sent live
    # through the agent's seat in the open file is ``live`` (and ``saved`` when it is the agent's version), ``seat`` the
    # words of why a reply was not sent live (and of why a live one was not saved)
    "office_replies": ("or-<id>", "ref field name parent author mention text at applied applied_at why live saved seat"),
    "file_comments": ('"Type/id|field|sent_key", or "Type/id|field|*" once the file was first seen', "ref field key sent_key thread by sent_to at baseline"),
    "live_sessions": ('"Type/id#field"', "ref field base_version base_text base_seq text seq members contributors "
                                         "pv started last_op checkpoints saved_at saved_reason outside_at ended"),
    "live_ops": ('"session@seq"', "session seq cid op by at outside"),
    "live_ended": ("the session's", "reason at text seq"),
    "live_comments": ("id", "id ref field file quote before after body by agent at mentions replies resolved "
                                "resolved_at resolved_by moves kept outside fetched model seq run deleted deleted_by deleted_at upgrade"),
    # Nova's own chat with an agent was removed (Tapas is the chat); what it kept stays here untouched, shown by nothing,
    # and copied by ``nova backup``: a conversation was its person's
    "chats": ("id", "id person agent title at updated_at busy n resources thinking thinking_level archived context"),
    "chat_messages": ("id", "id chat n role body tool args refs error at thinking parts notice"),
    # a change to the organization's set-up an agent drafted in that chat: the exact text that would have been
    # proposed, kept with the conversation
    "config_drafts": ("df-<12 hex>", "id chat person agent cause what target title summary own source base_sha "
                                     "base_version problems state diff untrusted at updated_at proposal version note"),
    # work. A run's ``at`` is the stop it keeps where its record's status has no value for it, ``came`` where it was
    # before it (a stop, else the record's status); its ``laps``, each time it went back round a loop to such a stop
    # (``Engine._go_round``): seq, at, to, steps, ctx, reset. ``space`` and ``of``: of a run started in a space (nova/space_starts.py), that
    # space and the type of record it is to make there; ``failed``: it ended without its record. ``n``: its number in the order runs were made, which breaks
    # a tie of ``created_at`` (whole seconds: a move's review and its notice to followers share one; store.RUNS_NEWEST)
    "runs": ("id", "id n workflow_id version title record subject status ctx steps started_by root_event item refs "
                   "waits_on resting jobs picks at came laps deadline_at deadline_missed_at created_at updated_at "
                   "space of failed"),
    "items": ("id", "id n run_id step_id kind title role assignee persons_only status claimed_by output note cause "
                    "created_at updated_at due_at escalated priority escalate_next escalates repeats "
                    "step_title history parent_id children wave step_started_at waiting waiting_steps resting internet_seen sources_seen parts_seen "
                    "asked_again agent_draft typed_aside hands given frames_given says marked read_as_workflow"),   # ``given``: the record this notice gave its person; ``says``: what it says (nova/notices.py); ``marked``: what was unread on the record as the step began (nova/agent_writes.py); ``read_as_workflow``: what an agent was given that it may not open itself (nova/context_actions.py)
    "events": ("seq", "seq at actor actor_kind action subject run_id cause data prev hash signature mac"),
    # an agent's scratchpad for one work item (nova/scratch.py): one document for each item, its sections written so far, each
    # with its parts (name, text, size, at, by, step, n) and counts; ``rev`` is the revision a write is made against, ``writes``
    # how many were made
    "scratch": ("the item's id", "item run_id sections count size writes rev"),
    # where an action stopped, for the next time its step runs on that record (nova/asks.py): ``value`` as JSON, ``given`` the records it had been given
    "action_kept": ('"action|workflow|step|record|who set it going|the model that acted for them"', "value given run_id at"),
    # what an agent's model thought before it answered a step, one attempt each (Engine.think): beside the track
    "thoughts": ('"item:attempt"', "item run_id step_id member attempt claim model text cut started_at at end tick"),
    # when what works an agent's inbox was last seen, where it runs and how often it looks (nova/agent_workers.py): this server's,
    # not the organization's, so no seed carries it
    "agent_workers": ("agent", "agent seen_at where interval"),
    "outbox": ("id", "id at channel recipient subject body run_id sent_by status classes purpose claimed_by "
                     "claimed_at done_at done_by note escalated address files names field_classes held_for again_at"),
    # the portal
    "portal_codes": ("a hash of the sign-in's token", "record code_hash identifier outbox attempts created_at "
                                                      "expires_at used_at"),
    "portal_sessions": ("a hash of the session's token", "record created_at expires_at revoked form"),
    "portal_counts": ('"key|seconds|window"', "key n expires_at"),
    "portal_submits": ("a hash of the person and the form's token", "done record what state result created_at "
                                                                    "expires_at"),
}


def fields(collection: str) -> frozenset:
    """The fields a document of ``collection`` may have (``_id`` among them)."""
    return frozenset(SHAPES[collection][1].split()) | {"_id"}


INDEXES = {
    "members": ["kind", "sponsor",
                {"fields": ["external_id"], "unique": True, "partial": {"external_id": {"$type": "string"}}},
                {"fields": ["tapas_hash"], "unique": True, "partial": {"tapas_hash": {"$type": "string"}}}],
    "tokens": ["member"],
    "tuples": ["subject", "object"],
    "records": [("type", "updated_at"), ("subject", "updated_at"), "updated_at", ("type", "ix"),
                ("type", "scope"),   # the places a type's records are in (nova/permissions.py, _kinds_there)
                ("scope", "updated_at"),   # what falls under a scope record (nova/reach.py): a list a member reaches
                {"fields": ["data.owned_by.reference"], "partial": {"data.owned_by.reference": {"$exists": True}}},   # what a place holds (nova/panel.py),
                {"fields": ["data.owned_by"], "partial": {"data.owned_by": {"$type": "string"}}},                     # kept as a reference or as its text
                {"fields": ["view_in"], "partial": {"view_in": {"$exists": True}}},   # a view's space, "-" for none (nova/view_records.py): only views have it
                ("limit", "updated_at"),   # the nearest limit on seeing at or above it (nova/limits.py): a list a member reaches
                *({"fields": [f"limits.{x}"], "partial": {f"limits.{x}": {"$exists": True}}}   # who is on one, and whether there is any
                  for x in ("see.people", "see.groups", "see.at", "change.at")),
                {"fields": ["limit_above"], "partial": {"limit_above": {"$exists": True}}},
                {"fields": ["data.meta.deleted.at"], "partial": {"data.meta.deleted.at": {"$exists": True}}},   # what was deleted
                ("type", "workflow"),   # the workflows a type's records follow (carried_workflows, give_workflow, list_states)
                "assignee",                # what a person has: Your work, and what is passed on when they leave (nova/assignees.py)
                "reporter",                # what a person asked for, and the records that say nobody yet (nova/reporters.py)
                "words",
                ("search_parts.c", "search_parts.w"),
                {"fields": ["data.meta.rank.in", "data.meta.rank.at"],   # the order under a parent (nova/ranks.py)
                 "partial": {"data.meta.rank.in": {"$exists": True}}},
                {"fields": ["key"], "unique": True, "partial": {"key": {"$type": "string"}}},
                {"fields": ["number", "number_of"], "unique": True, "partial": {"number_of": {"$type": "string"}}}],
    "office_drafts": [("ref", "field", "base"), ("ref", "working"), ("opened_at",)],
    "file_comments": [("ref", "field", "thread")],
    "office_replies": [("ref", "applied")],
    "workflow_versions": [("workflow_id", "status"), "status"],
    "block_versions": [("block_id", "status"), "status"],
    "type_versions": [("type_id", "status"), "status"],
    "view_versions": [("view_id", "status"), "status"],
    "screen_versions": [("screen_id", "status"), "status"],
    "skill_versions": [("skill_id", "status"), "status"],
    "action_versions": [("action_id", "status"), "status"],
    "gate_versions": [("gate_id", "status"), "status"],
    "settings_versions": [("settings_id", "status"), "status"],
    "setup_versions": [("setup_id", "status"), "status"],
    "agent_profile_versions": [("agent_id", "status")],
    "hosted_listings": ["agent_id"],
    "policy_changes": [("kind", "key", "status"), "status"],
    "agent_source_versions": [("agent_id", "status"), "status"],
    "source_docs": ["ref"],
    "source_passages": ["doc", "terms"],
    "record_versions": [("type", "id", "version"), "refs", ("type", "at")],  # at: a history chart's window
    "links": [("to_ref", "rel"), ("from_ref", "rel")],   # what points at a record, and where it points, by rel
    "titles": [("type", "key")],
    "mention_names": [("type", "key"), "from_ref", "key"],   # key alone: a record's key or identifier, any type
    "mentions": [("ref", "member")],
    "follows": ["ref", "member"],
    "space_lists": ["ref", ("space", "rank")],
    "lessons_done": ["member"],
    "live_sessions": ["ref"],
    "live_ops": [{"fields": ["session", "seq"], "unique": True}, {"fields": ["session", "cid"], "unique": True}],
    "live_comments": [("ref", "at")],
    "chats": [("person", "updated_at")],
    "chat_messages": [{"fields": ["chat", "n"], "unique": True}],
    "config_drafts": [("chat", "at")],
    "runs": ["status", "record", "workflow_id", "refs", "waits_on", "jobs"],
    "items": ["status", "run_id", ("assignee", "status"), "n"],
    "thoughts": [("run_id", "step_id")],
    "events": [{"fields": ["hash"], "unique": True}, "run_id", ("subject", "action"), ("action", "seq"), "actor",
               ("action", "data.refs"), ("data.refs_sha256", "actor"), ("data.subject", "actor"),
               ("action", "data.from_key")],   # the key a record had before it was converted or moved: find_key
    "outbox": ["status", "channel"],
    "sessions": ["member"],
    "setup_codes": ["member"],
    "portal_codes": ["expires_at"],
    "portal_sessions": ["expires_at"],
    "portal_counts": ["expires_at"],
    "portal_submits": ["done", "expires_at"],
}


def open_database(uri: str | None = None, database: str | None = None, *, read_only: bool = False) -> Store:
    """The hub's database: ``uri`` (else ``NOVA_DATABASE``, else a local replica set), with its indexes. ``read_only``:
    opened for reading alone, which makes no index and writes nothing (``nova backup`` runs as MongoDB's ``backup``
    role, which may only read; the server makes the indexes when it opens the database). ``store.Shut``: Nova is being
    upgraded, with everyone locked out."""
    store = Store(uri, database or os.environ.get("NOVA_DATABASE_NAME") or None)
    lockout.opened(store, read_only)
    if not read_only:
        store.ensure_indexes(INDEXES)
    return store


Database = Store  # the type the rest of the hub annotates with
