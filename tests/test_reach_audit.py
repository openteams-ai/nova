"""Rule 13 (the audit test of access scoped to a record's members): no path to a member can forget reach.

Two scans of the code in ``nova/`` and of the office editor's connector (``connectors/collabora/lib``: it serves files to
people and to Collabora, as the core's own pages do), by syntax, so a new call site fails the build until someone has said why it is
right:

* no module outside ``hub.py`` and ``restrictions.py`` calls ``restrictions.withholds_from`` directly: the one
  question to ask of a ref is ``Hub.kept_from`` (a subject's directive, and the scope the record is in);
* a function that reads a record raw (``records.read``, ``records.search``, ``db.records``) and does not itself go
  through ``redact``, ``kept_from``/``keeps_from``, ``Hub.reach`` or the hub's reading calls (``read_record``,
  ``search_records``) is on the allow-list below, with the reason it is right: it is the engine's own step, it makes
  a decision and shows no content, or the caller has already asked.

An entry that no longer matches code fails too, so the list stays the list of what is left."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "nova"

# What makes a function safe to read raw: it hands nothing to a member without one of these.
GUARDS = {"redact", "redact_all", "face_of", "kept_from", "keeps_from", "reach", "kept_by_reach", "search_records",
          "read_record", "_seen", "_require_reach", "require_reach", "reachable", "within_reach", "_reach_arg",
          "reach_filter", "reach_of", "_told_of"}  # _seen: a page's reading of a record for the member (redact); _told_of: may it be named

# Modules where every raw read is the module's own business, and why.
MODULES = {
    "nova/reach.py": "reach itself: it reads the scope records and the rows it filters by",
    "nova/limits.py": "a part of reach: it reads what records are kept under, to mark which limits hold for them. What it tells somebody of a record "
                      "goes past _limited_record (read_record), and of a limit above it past may_read_ref; stuck_limits gives the "
                      "organization's owner a type and a key, no title",
    "nova/limited_work.py": "a part of limits: it passes on, for nobody in particular, the work and the records of somebody a limit keeps out "
                            "(who has it, and which work changes a record). Who is told, and of what, is asked of Engine.may_be_given and "
                            "Following.may_read; what whoever sets the limit is shown before goes past keeps_from",
    "nova/hub.py": "the hub's choke points (read_record, search_records, redact, kept_from) and its own checks: "
                   "its read sites (linked, tree, children, parts, find_key) ask reach or redact in the same change",
    "nova/records.py": "the record store itself: what every reader is built on",
    "nova/restrictions.py": "a subject's directives are read here, as the hub itself",
    "nova/catalog.py": "checks of a proposed type against the records it would change, for a policy owner's proposal",
    "nova/engine.py": "the workflow engine acts as the hub's own automation: a step reads and writes records to run "
                      "the workflow, and the track records it. What it hands a member (Engine.context, "
                      "_file_context) goes through redact, and who may take work through kept_from",
    "nova/portal.py": "the portal shows a person their own records: a scoped type may not be a portal kind "
                      "(checked when a type is proposed)",
    "nova/moves.py": "a move is the engine's, checked against the mover (update_record: reach as the writer), and "
                     "its assignments are offered through Engine.assignable (only people in reach)",
    "nova/move_space.py": "a move to another space, as the hub makes it: it reads what goes along to give it its key, its workflow and its work. "
                          "Hub.place has asked whether the member may change the record and give it a place there; the question and a refusal "
                          "name a record under it only to who may open it (``Going.seen``: may and kept_from), by the title they are shown "
                          "(face_of), and whoever can't open one any more is told nothing of where it is",
    "nova/order.py": "the order under a parent: it reads ranks and where records are kept, to write a rank. Hub.place has asked who "
                     "may first, a neighbour named is asked of kept_from, what is returned goes through redact, and in_order only "
                     "sorts what its caller has read for the member",
    "nova/view_records.py": "the organization's views, kept as records and read as any definition is. Who sees one is asked of "
                            "Hub.view_refusal where it is shown, and every other way to its record of Reach.keeps_from (view_kept_from); "
                            "a space's are listed for whoever may open the space (_may_open_space: kept_from)",
    "nova/following.py": "who follows a record: existence and the fields that name followers; a follower out of "
                         "reach is dropped by Mentions.may_see before anyone is told",
    "nova/shipped.py": "the records a module ships: Nova itself reads one to write it anew, put it aside or put it back at an install, "
                       "an upgrade or a way back. What a person sees or takes of one's newer text is asked of read_record first",
    "nova/outbox.py": "a message's address is read for the message's own record; what is shown of a "
                      "message is asked of message_restricted (reach and directive)",
}

# (module, function) -> why that raw read is right.
FUNCTIONS = {
    ("nova/files_in.py", "_write"): "a specification its writer has just made, or opened for a change through the reading that asks whether they may edit it "
                                    "(``SpecificationKind._record``): read for its state, to send it by its own move",
    ("nova/web/files_in_pages.py", "brought_specifications"): "read only where ``_record_closed`` says the reader may open it",
    ("nova/web/used_pages.py", "_to_name_it"): "whether the specification whose page is being drawn, which the reader has opened, is named by none, and which "
                                               "record specification it is written for; each other one is named only where the reader may edit it (``_change_link``)",
    ("nova/web/permission_pages.py", "_record_choices"): "the ids of the record specifications, to find those never in force; only those the reader may open "
                                                         "come back (``_record_closed``)",
    ("nova/chat_asks.py", "_limit_state"): "the limits as they stand, for the mark of what a request was worked out from: only a hash of it is kept, and nothing "
                                          "of it is said to anybody",
    ("nova/workflow_naming.py", "of"): "how many records its type once gave a workflow still follow it: a count, told of a definition to whoever writes or approves "
                                       "it, as the approval's notes always have",
    ("nova/field_schemes.py", "_write"): "the upgrade that says a field's limit in the permission specifications: what a specification says is read to write it "
                                         "back with that line, by Nova itself; nothing comes back",
    ("nova/field_schemes.py", "_unborn"): "the same upgrade: which permission specifications were never in force, by reference, for Nova itself",
    ("nova/workflow_naming.py", "offer"): "the workflow specifications in force, to offer one for a line: only one the member may view and edit is named",
    ("nova/workflow_naming.py", "withdraw"): "the specification read to write it back to what is in force, by Nova itself: nothing comes back",
    ("nova/web/definitions_pages.py", "_named_line"): "what a specification's own page tells its approver, shown on the page of the change it is a part of, "
                                                      "only to whom the record is open (``_record_closed``)",
    ("nova/workflow_naming.py", "approve"): "the digest of the specification that the approval signs, after whoever approves was judged: nothing of it is said",
    ("nova/workflow_naming.py", "pending"): "whether a specification still has the line that waits with a workflow: yes or no, and which change it waits in",
    ("nova/written_for.py", "unborn"): "whether a specification was never in force: yes or no, to judge a draft that names it; nothing it says comes back",
    ("nova/written_for.py", "said"): "what a specification says, for writing and judging one that names it: asked by the checks of a write, and by pages that "
                                     "have asked whether the reader may open it",
    ("nova/specification_set.py", "_read"): "the parts of a set, for its own checks: a page or a write asks whether the reader may open each part before anything "
                                            "of one is shown, and a part they may not open is called by its kind alone (``_called``)",
    ("nova/web/specification_set_pages.py", "_set_parts"): "whether the space specification is there: nothing of it is told, and whether the reader may open it "
                                                           "and each part is asked in the same function",
    ("nova/web/specification_set_pages.py", "page_specification_set"): "drawn after ``_set_parts`` has asked whether the reader may open every part",
    ("nova/web/specification_set_pages.py", "_set_list"): "each part it draws is one ``_set_parts`` found the reader may open",
    ("nova/web/specification_set_pages.py", "_set_acts"): "the digest alone of each part ``_set_parts`` found the reader may open, to say what they sign",
    ("nova/doable_more.py", "may_fill"): "asked after hooks.file_fields_told, which opens the record and its file as the person: whether they may edit it now",
    ("nova/doable_more.py", "_was_framed"): "the record's mark of words from outside, to frame what the person was already given of its file",
    ("nova/mcp_reading.py", "_fields"): "the record's mark of words from outside, to frame what hooks.file_fields_told gave the person of its file",
    ("nova/doable_more.py", "_rec"): "the record's state and its type, to work out whether the chat's person may do one thing to it: the answer is that or nothing, "
                                     "and each asks the record's own rule for the person",
    ("nova/web/records_pages.py", "_withdraw_ask"): "the state alone, to tell the Retire move of the page that is open; nothing of the record is shown",
    ("nova/agent_writes.py", "restore_marks"): "the marks already on a record the caller has just written or made are read, so those it brings "
                                                "only add to them; nothing comes back",
    ("nova/agent_writes.py", "unread_in_force"): "asked of a record the caller has just written or made: the state alone is compared, and the "
                                                 "words are the same for every record",
    ("nova/importer.py", "_marked"): "the mark alone is read, of a record the importer's row has just made, or changed after the reach and the "
                                     "edit list were asked; a refusal names nothing of it",
    ("nova/asks.py", "_own_space"): "where the run's own record is kept, to narrow what an action is given; nothing is told",
    ("nova/space_starts.py", "spaces"): "which spaces use a workflow, for the clock and to be filtered: a reader is told of one only through ``may_see`` or ``used_in``",
    ("nova/space_starts.py", "used_by"): "whether one space uses a workflow, a yes or no; a start by hand says the same words of every space it refuses",
    ("nova/through.py", "about_to"): "the mark alone is read, to put it back where nothing is written; nothing is told",
    ("nova/screen_rows.py", "_without"): "Nova's own bookkeeping, as the hub: the lines it brought into screen specifications are taken out with the module "
                                         "whose screens they name, or when a type draws the screen no more; nothing comes back",
    ("nova/screen_rows.py", "add"): "the same, as they are brought: a specification is read to be written again with the lines it lacks; nothing comes back",
    ("nova/field_lines.py", "_gone_opened"): "whether any record still holds something in a field that its type no longer has, for whoever approves "
                                             "a change of who reads it: the field's name comes back, never a record or a value",
    ("nova/limited_values.py", "_of_input"): "compared with what a run was started with, to say which fields that came from; names of types and fields come back, never a value",
    ("nova/agent_writes.py", "held"): "for a package's page alone (``UnreadPages.unread_held``), which asks of each whether the reader may know of it, and names "
                                      "it, its step and its fields only as far as they may see them",
    ("nova/agent_writes.py", "carried"): "the mark alone is read, to say whether what an automation was given is unread; nothing is told",
    ("nova/agent_writes.py", "flows_kept"): "whether an agent sees a field of the record just written, a yes or no; the refusal names types and fields, never a value",
    ("nova/agent_writes.py", "_closed"): "which of the given fields a member may not read, asked of the record; names of types and fields come back, never a value",
    ("nova/agent_writes.py", "draft_only"): "the state of a record the action is about to write is checked; the refusal says its type and that it is no draft, nothing of its values",
    ("nova/agent_writes.py", "mark"): "the number of the write before is read from the mark, to count this one; nothing is told",
    ("nova/agent_writes.py", "read_refusal"): "asked by whoever opened the record (``read`` opens it first, a page draws it for them); what follows is asked of them by name",
    ("nova/agent_writes.py", "leads_into_force"): "the record's state alone is compared, a yes or no",
    ("nova/agent_writes.py", "as_work_starts"): "a number, a time, a run and a hash of the marked fields are kept on the work's item; nothing is told",
    ("nova/agent_writes.py", "signed"): "a person's decision on the record they were shown: whether they may open it and see the marked fields is asked before the mark goes; nothing is told",
    ("nova/context_actions.py", "_record"): "the run's record, for whether it holds what nobody has read, a yes or no; nothing is told",
    ("nova/agent_writes.py", "warning"): "told to whoever finishes work on the record: who wrote and at which step, nothing of the record's values",
    ("nova/agent_writes.py", "finished"): "compared for the person finishing the work, after asking whether they see what was written; nothing is told",
    ("nova/agent_writes.py", "steered"): "a yes or no: whether the run's record holds what nobody has read",
    ("nova/agent_writes.py", "_above"): "the references a record belongs to, to answer a yes or no (``related``); none of them is told",
    ("nova/agent_writes.py", "answer_closed"): "whether an agent may see what an answer was worked out from; the reason names a type, never a record",
    ("nova/gates.py", "try_gate"): "a gate's version tried: a policy owner names a record they may open (``replaced.record_of``), each gate is asked of "
                                   "it as a move would ask, with its words for them, and the version only where they may read every field it names",
    ("nova/gates.py", "_start_asked"): "the record a start's check is given: a person or an agent gets only one they reach (``reached_record``), and "
                                       "``_record_given`` redacts it for them; a start nobody makes reads the record the workflow is about, without "
                                       "its classed fields, and what the check says of it is told to nobody",
    ("nova/views_rows.py", "lines"): "it only reads ahead, together, the records that a table's rows name: nothing is taken from them here, and a "
                                     "cell's words for one are asked of may_open (``views.ref_words``)",
    ("nova/state_moves.py", "said"): "a workflow specification never in force, named by a change of a space specification, is read for its lines alone: "
                                     "what is shown of it is records the reader may open and the states they are in",
    ("nova/web/specification_changes.py", "_as_written"): "a specification never in force, named by a change of a space specification, is read for "
                                                          "what it says, once the reader was asked whether they may open it",
    ("nova/state_moves.py", "_rows"): "which records a change of a workflow finds, to move them and to count them: a page is told only how many of those "
                                      "its reader may open (``counts``) and that there are others",
    ("nova/state_moves.py", "_write"): "writes each record that the change coming into force moves; nothing read of one is told to anybody",
    ("nova/state_moves.py", "move"): "each record moved is read only to set going what follows from its new state (who may act on it, its work); "
                                     "nothing of it is told to who approved",
    ("nova/workflow_says.py", "signers_now"): "which workflows records of a type are on, never which records: whoever approves reads whose signers change",
    ("nova/workflow_says.py", "_told_changes"): "whether any record of a type is on the workflow that is being approved: what is said of it is about the type",
    ("nova/workflow_says.py", "_reached"): "which spaces there are, by id alone: whoever approves is told how many of those they may open follow another workflow "
                                            "now, and only that there are others",
    ("nova/asks.py", "change"): "the record is read as whoever set the action going first (``_read``), and it is refused as not there where they may not open "
                                "it; what is read raw after that is only compared and checked (``Hub.change_refusal``), and the code is told nothing of it",
    ("nova/asks.py", "changes_to_make"): "the same, asked again as the changes are made",
    ("nova/action_says.py", "moves"): "the record is opened as whoever set the action going first (``_record``), and one they may not open reads as not there; "
                                      "what is read raw is its state, and nothing of it is told",
    ("nova/action_says.py", "_people_read"): "the person fields of records the action was already given, to hold a name it answers with to them; "
                                             "none is told to anybody but that person, who is asked whether they may open the record (``_may_hear``)",
    ("nova/action_says.py", "_may_hear"): "asks whether the person may see the fields the action was given (``agent_writes._sees``), after whether "
                                          "they may open the record; nothing of it is told",
    ("nova/web/permission_pages.py", "_shut_group"): "whether a group has a page that its reader may not open: that alone is answered, and nothing of the group is told",
    ("nova/places_told.py", "_called"): "which records are called by a name that a picture's or a view's text says: only whether they are shut "
                                        "to somebody is asked of them (``views_access.rows_shut``), and nothing of them is told",
    ("nova/visibility.py", "_find_keys"): "which records the keys in an event's words name: only whether a limit keeps them from the reader is asked of them, "
                                          "and nothing of them is told",
    ("nova/web/server.py", "_has_own"): "whether there is any record at all that is not Nova's own: one id, and none of it is shown",
    ("nova/web/server.py", "next_steps"): "whether there is any space yet, asked for whoever sets the organization up: one id, and none of it is shown",
    ("nova/history.py", "ref_text"): "a reference is told only past ``may_read_ref`` (the type's scheme and ``keeps_from``): "
                                     "one the viewer may not read is \"a record you may not read\", never its title or ref",
    ("nova/history.py", "_files_to_open"): "reads the record only to ask whether a subject's directive masks its versions "
                                           "(``restrictions.mask``), as ``Hub._reads_file_in`` does; ``history_rows`` has already refused "
                                           "a viewer out of reach or without the type's scheme before any build, and only blob ids come back",
    ("nova/retype.py", "row_of"): "the row of a record by a name it had, for reach itself (``Reach.keeps_from``), which reads its scope and says yes or no",
    ("nova/deletion.py", "gone_among"): "which of the refs given are put aside: only refs the caller already had come back, for it to leave out",
    ("nova/deletion.py", "gone_ids"): "the ids of the records put aside, for a chart to leave them out of its query; nothing of one is shown",
    ("nova/deletion.py", "delete_refusal"): "why a record is not deleted now, for its own page: every caller has read it as the member first "
                                            "(``read_record``), and ``delete_record`` reads it so itself",
    ("nova/deletion.py", "restore_refusal"): "why a record is not restored now: asked by the Deleted list past ``kept_from``, and by the record's "
                                             "own page once it is read; ``restore_record`` reads it as the member itself",
    ("nova/deletion.py", "_keep_links"): "writes down the links made by hand of a record being deleted or restored; nothing is returned",
    ("nova/deletion.py", "_back_in_indexes"): "puts the links of a record being restored back in the index; nothing is returned",
    ("nova/deletion.py", "_deleted_follow_scope"): "writes the scope column of deleted records whose owner changed scope, so that reach goes on "
                                                   "holding for them; nothing is returned",
    ("nova/seed_owner.py", "_hand_records"): "part of a seed's load, by the installer, before anyone can sign in: puts the new owner where a "
                                             "switched-off person was named; only the refs of what it changed come back",
    ("nova/seed_owner.py", "_hand_limits"): "part of the same load: puts the new owner on each limit that named a switched-off person; only how many",
    ("nova/seed_owner.py", "_hand_assigned"): "part of the same load: the records of a switched-off person are the new owner's; only how many",
    ("nova/seed_owner.py", "_signed"): "part of the same load: which records a signature covers as they stand, for it to leave alone; only refs",
    ("nova/handover.py", "_rename_in_work"): "an overlay upgrade renames a workflow it hands over: it reads which workflow each "
                                             "record follows, to write the new name, and shows nothing to anyone",
    ("nova/handover.py", "_hand_over_refusals"): "whether there is a view already under the id one would take, before an overlay upgrade: only "
                                                 "that it is there is said, to the policy owner who upgrades",
    ("nova/type_handover.py", "_types_ready"): "whether there is any record under the scheme that takes over: a yes or no that refuses an "
                                               "upgrade, for the policy owner who puts it in force; nothing of a record is returned",
    ("nova/type_handover.py", "_hand_types_over"): "an approved module upgrade gives a type to another module: it reads only the ids of the "
                                                   "records that type has already, to remember them; nothing is returned to a member",
    ("nova/field_renames.py", "_views"): "an approved module upgrade renamed a field: every view that names it is rewritten, as written; "
                                         "the policy owner who upgrades is given a count, and a view that could not be is named only to who may open it",
    ("nova/retype.py", "retype_records"): "an approved module upgrade renames a type: it rewrites every record of "
                                          "the old type in place; nothing is returned to a member",
    ("nova/retype.py", "_retype_type"): "moves one type's records to the new type id in batches, for the upgrade; "
                                        "nothing of a record is returned to anyone",
    ("nova/web/dashboard_pages.py", "page_dashboard_edit"): "the title of the space a view is edited in, once view_space_asked or "
                                                            "_view_to_change found that the member may open that space",
    ("nova/live.py", "_framed"): "reads only the record's own kept mark to frame its words for an agent the "
                                 "caller already checked for reach; nothing of the record is returned",
    ("nova/mcp_setup.py", "consequences"): "the title of the space a new view is proposed for, which _space found by the member's own reach "
                                       "(Hub._may_open_space)",
    ("nova/mcp_setup.py", "checked"): "the view's own record, asked only for whether whom it is for may stay (Hub.view_roles_refusal), "
                                      "after Hub.view_change_refusal said the member may change views there; nothing of the record is returned",
    ("nova/mcp_setup.py", "_record"): "a specification, returned only when Hub.may says the member may view it, and then redacted (Hub.face_of)",
    ("nova/mcp_setup.py", "proposed"): "a specification's version and status only, asked for one the member was just shown",
    ("nova/mcp_setup.py", "tried"): "what the specification the member is writing would say, in a transaction that is undone",
    ("nova/mcp_setup.py", "propose"): "only the version of the specification the member has just written",
    ("nova/chat_asks.py", "_versions"): "the version and state of the specifications an ask was worked out from, kept as a digest and never shown",
    ("nova/web/ask_pages.py", "_new_or_copy"): "a specification as a tried and undone write of an ask's makes it, compared with those in force "
                                             "that the reader may open (_record_closed)",
    ("nova/owners.py", "_warm_owners"): "reads the owners of a list of records only to put them in the request's memo, so the walk up "
                                        "each chain that follows is served from it; nothing is returned",
    ("nova/defaults.py", "view"): "of which type the space is whose id a tab's id ends with; who may open that tab is asked of "
                                  "Hub.view_refusal, as of any view",
    ("nova/sources.py", "_warm"): "puts the records a step's sources name in the step's own memo, in one query; the reads that "
                                  "follow (``readable``) still check reach for each; nothing is returned",
    ("nova/owners.py", "owned_directly"): "lists the refs owned by a record to hand them over with it; the core's "
                                          "own bookkeeping, no content returned",
    ("nova/owners.py", "held_by_patterns"): "lists the refs a pattern holds, by the type and the owner of each, for a query to "
                                            "leave them out of what it finds; nothing of them is shown",
    ("nova/owners.py", "_owned_follow"): "hands owned records over to the owner's new workflow, all or none; the "
                                         "core's own write, no content shown",
    ("nova/owners.py", "too_deep"): "whether the last of a chain has an owner too, to refuse one that is longer; only the type is named in the refusal",
    ("nova/owners.py", "place_problems"): "whether where a record is kept is there and is not in a package; a removed folder's title is told only to who may know of it",
    ("nova/owners.py", "_check_owner_kept"): "reads the new owner's chain to refuse a loop; only refs are compared",
    ("nova/assignees.py", "assign_by_workflow"): "puts the record a workflow is on with a person who may open it, as the workflow says; only whether "
                                                 "they had it already comes back, and a refusal names no field of it",
    ("nova/assignees.py", "stays_with"): "a workflow's own step: writes on the track who a record stayed with and why; that sentence is all that comes "
                                         "back, and it is about a person",
    ("nova/assignees.py", "records_with"): "how many records are with a member, for whoever switches them off: a number, no ref",
    ("nova/assignees.py", "work_given"): "puts the record a step walks with who was given the step; whether they may read it is asked first "
                                         "(``following.may_read``), and nothing is returned",
    ("nova/assignees.py", "_records_passed_on"): "puts the records of someone switched off with whoever has the one above, of those who may read "
                                                 "it; only how many there were comes back",
    ("nova/assignees.py", "_assignees_ready"): "the core's own, when the hub opens: puts each record with who its field names; nothing is returned",
    ("nova/assignees.py", "_give_assignees"): "the core's own, when the hub opens: finds the records that are with nobody; only how many were given "
                                              "one comes back",
    ("nova/assignees.py", "_give_first"): "the core's own, for one of those: puts it with its field's person, its maker or whoever has the one above; "
                                          "nothing of it is returned",
    ("nova/mcp_assign.py", "give"): "whose the record was and at which version, compared with what Hub.assign answers, which refuses who may not give it; "
                                    "no field of it is said",
    ("nova/agent_drafts.py", "_to_draft"): "for ask_agent and drop_agent, past _check_reach_before and draft_refusal (which asks untold): they take from it "
                                           "who has it and which agent writes, and hand back no field of it",
    ("nova/given.py", "changed"): "who has a record now and whether its work is finished; the one person told of it may read it (Following.may_read, asked "
                                  "first), and only their id comes back",
    ("nova/notices.py", "_record"): "a record's name in a notice, after ``shut`` (reach and the View list) has said that its reader may open it; "
                                    "``Hub.short_title``, read as them, leaves out what a directive withholds",
    ("nova/shown.py", "_who"): "who has the record now, one of the people a screen may be asked of: each of them is asked first whether they may "
                               "edit the record (``why_not``, by reach and access); only a member comes back",
    ("nova/shown.py", "_ask"): "which screen of the record's type has the name and whom the record is about, to ask the one person ``_who`` found; "
                               "nothing of the record is said to anyone else",
    ("nova/under.py", "_in_pattern"): "whether the record whose page was opened (``read_record``) is in a package that is only a pattern; a yes or no, "
                                      "never shown",
    ("nova/under.py", "_standing"): "where the records under one are kept and how far each is, for ``under`` alone, which leaves out those closed to "
                                    "the member (``views_access.closed``: reach and the type's scheme) before one is counted, named or walked through, and "
                                    "counts none whose state a directive withholds",
    ("nova/web/under_pages.py", "under_section"): "whether the record the page was opened on (``read_record``) is put aside; a yes or no, never shown",
    ("nova/reporters.py", "_reporters_ready"): "the core's own, when the hub opens: says who asked for each older record that says nobody; only "
                                               "how many were given one comes back",
    ("nova/reporters.py", "_reporter_before"): "the core's own, for one of those that no person made: the id of whoever set it going or has the one "
                                               "above; nothing of the record is returned",
    ("nova/keep.py", "framed_history"): "reads only the record's own kept mark (meta.kept) to frame the versions "
                                        "Hub.record_history already gave the member, after its reach and redact",
    ("nova/views_history.py", "_reached"): "the query carries the member's own reach condition (Hub.reach_filter); "
                                           "only ids come back, to limit the versions read to the records they reach",
    ("nova/live.py", "_record"): "its callers check the data class and, through _field and _reached, the "
                                 "member's reach first (join, watch, poll, comment); the text is theirs to edit",
    ("nova/owners.py", "package_contents"): "lists the refs a package governs, for its hold, its manifest and its "
                                            "signature; reads each only for its own put-aside mark; refs, never "
                                            "content, and the core's own bookkeeping",
    ("nova/owners.py", "package_holder"): "the name of whoever holds a package (the assignee of its open work, else "
                                          "its keeper), as the package's own state says it; no record content",
    ("nova/owners.py", "package_writers"): "the names of those who wrote what a package governs, for the two-person "
                                           "rule (not_by); read as the core's own check, no record content shown",
    ("nova/web/record_work.py", "_ended_stop"): "the lozenge of a record's own ended work, for a page the route opened "
                                                "through read_record; what it reads is only worked out from, never shown",
    ("nova/web/server.py", "into"): "Home's folding walks the owner chain of a record the member leads or follows, "
                                    "to find a record they lead that it is part of: only owner refs are compared with "
                                    "refs already on their Home, and nothing of an owner is shown",
    ("nova/web/server.py", "_whole_path"): "finds the owner of a part to mark its line in the left panel: only that address comes back, and the "
                                           "panel asks whether the reader may open what it names before a line is marked",
    ("nova/panel.py", "_panel_held"): "the aggregation's first match is the reader's own (``_panel_where``: what a list shows them); only refs and what "
                                      "they are put in order by come back, and ``_panel_records`` redacts each before one is drawn",
    ("nova/panel.py", "_panel_holds"): "the aggregation's first match is the reader's own (``_panel_where``): whether something they may open is under "
                                       "a line, a yes or no",
    ("nova/specifications.py", "_say_the_panel"): "the core's own, when an organization opens: writes the usual structure into Nova's own first "
                                                  "specification where it says none; nothing is shown",
    ("nova/web/setup_lists.py", "beside_modules"): "which modules have a record at all, by id: those that came with this Nova and have none are listed "
                                                   "under the records, which the list reads as the member; nothing of a record is said",
    ("nova/web/server.py", "page_access"): "the privacy officer's access report: an auditor's page, under the "
                                           "admin prefixes (the plan leaves it unchanged)",
    ("nova/importer.py", "_existing"): "the row's match, which run() then asks of the importer's reach (keeps_from, "
                                       "refused as the write is) before anything is said of it or done with it",
    ("nova/views.py", "_mark_current"): "only for the sign-off rows signature_rows listed, which it made from records "
                                        "redacted for the reader and left out when out of reach",
    ("nova/views_query.py", "shut"): "which records rows of a table are about, of the records the member reaches (the pipeline's own first "
                                     "match): only those they can't open are kept, to leave their rows out by, and none is said",
    ("nova/views_query.py", "records_numbers"): "the aggregation is built by Pipeline, whose first match and each "
                                                "followed reference carry the reader's reach condition",
    ("nova/web/calendar_pages.py", "_run_bookings"): "only the refs of what a run booked and whether they hold a "
                                                    "time; booked_confirmation asks reach before it says any",
    ("nova/web/journey_pages.py", "_journey_html"): "reads the version of the record the page was opened on, after "
                                                    "the route's read_record (and the journey's own require_reach)",
    ("nova/web/records_pages.py", "_imports_into"): "only the record's type is asked, of a place the reader may open (the list's own, "
                                                    "opened by _listed_in, or one of a search of theirs); nothing of it is shown",
    ("nova/web/records_pages.py", "_move_page"): "the record was opened by read_record above; the raw copy is what its "
                                                 "signature covers (never shown)",
    ("nova/web/records_pages.py", "_sign_alone"): "a part of that page, for the organization's owner: the raw copy is what the signature "
                                                  "covers, and of a drawing its code, which is what they sign",
    ("nova/revisions.py", "drop_refusal"): "why a revision is not dropped, for the record's page and its dialog, which read it as the member first "
                                           "(``read_record``); ``drop_revision`` reads it so itself",
    ("nova/revisions.py", "_links_since"): "whether the other end of a link is still there, to put back what a dropped revision took off; "
                                           "nothing of it is shown",
    ("nova/web/revision_pages.py", "drop_offer"): "whether the record is a revision that may be dropped, for the page of it that ``read_record`` "
                                                  "opened; a button or why there is none, nothing of the record",
    ("nova/web/server.py", "_subject_words"): "the key alone of a record a power put in force, for the policy owners' list of what was approved alone",
    ("nova/agent_reads.py", "of"): "which rows of a file an agent is given, for a module to say from the record as it is stored: whoever hands out the "
                                   "file's words asked reach first (a source's readable, a mention's read_record, a step's own record, read_file), and "
                                   "the answer only takes from them",
    ("nova/agent_reads.py", "whole_again"): "which agents may open a file of the field today, for whoever approves: only their names are told, and may_read_file is asked for each agent and record",
    ("nova/mentions.py", "_given_in_part"): "whether the file an agent was mentioned in is one it is given only in part, asked once its reach is "
                                            "(``context``, ``read_tool``); the answer is one fixed sentence or none",
    ("nova/specifications.py", "read"): "the core's own list of what the specifications in force give each type, to choose a workflow or a screen and to "
                                        "check one; what is said of it to anybody is ``called``'s to answer for",
    ("nova/upgrades.py", "_in_one_step"): "how many records the types a change would touch have, to say that it needs everyone locked "
                                          "out: a number for whoever makes the upgrade, nothing of a record",
    ("nova/views.py", "walks"): "whether a piece of work is the one on where its record stands, of work the member may see already "
                                "(kept_by_reach, may_see_run); a yes or no that leaves rows out",
    ("nova/web/records_pages.py", "_screens_row"): "part of the page of a record that read_record opened, for a policy owner: which of its type's screens "
                                                   "it is shown on; nothing of the record",
    ("nova/web/records_pages.py", "_made_unseen"): "the number or key of the record its reader made a moment ago and may not open, "
                                                   "so that they can name it to somebody; nothing else of it is shown",
    ("nova/web/records_pages.py", "_view_add"): "whether a button to add a record is drawn, by what the space of the record the view is of offers; the "
                                                "page read that record as the member first",
    ("nova/sources.py", "_record"): "the hub's own reading of a source's record, used only to resolve what a "
                                    "workflow step's sources name: what comes of it reaches a person or a model "
                                    "only through readable (the type, kept_from reach and directive, the redacted "
                                    "field text, the file check)",
    ("nova/sources.py", "_refs"): "the hub's own list of the records a source names (one, a tree of them, or all of "
                                  "a type), whoever may read them: only refs, never shown; each is filtered by "
                                  "readable at answer time before a passage is ranked or read",
    ("connectors/collabora/lib/wopi.py", "edit_by_refusal"): "reads the record whole only to work out why the member may not "
                                                      "edit it (who a field names is not redacted); the answer is "
                                                      "a refusal, never a field of the record",
    ("connectors/collabora/lib/wopi.py", "comment_state"): "reads the record whole only to tell whether its state is one its lifecycle's "
                                                    "comment_by names (the status is not redacted away); the answer is a "
                                                    "yes or no, never a field of the record",
    ("connectors/collabora/lib/wopi.py", "may_comment"): "reads the record whole only to ask who holds its review work "
                                                  "(Hub.may_comment); the answer is a yes or no, never a field of it",
    ("nova/places.py", "get"): "the places reader's read memo: reaches() answers whether the member may see a place "
                               "(the refs their reach lists), and a place is shown only after that",
    ("nova/web/outline.py", "__init__"): "warms the read memo for the nodes of an outline Hub.outline already built "
                                         "for the member (reach and redact applied); nothing is shown from it",
    ("nova/web/outline.py", "aside"): "a row of an outline the member already sees: the raw copy is what its moves are "
                                      "judged on (as _record_moves), and the words are the row's own record's",
    ("nova/web/records_pages.py", "_back_adders"): "reads the record the page was opened on (through read_record) only "
                                                   "to know whether it takes new records; a yes or no, never shown",
    ("nova/web/records_pages.py", "record_link"): "reads the record only after _record_closed has asked may_read and reach "
                                                  "(the same check linked_words asks); one out of reach gets no title and no link",
    ("nova/web/records_pages.py", "read"): "the page's read memo (_page_reader): what comes of it is named by "
                                           "record_link, which asks may_read and reach first, or redacted",
    ("nova/web/specification_screens.py", "_type_screens"): "which screens a type is shown on: only references are kept of what it reads, and a "
                                                            "specification the reader may not open is left out (_record_closed)",
    ("nova/web/server.py", "post_retry"): "reads the record of the run only to read the stuck box's form values as "
                                          "the record's own form does; engine.retry then checks the member, and "
                                          "nothing of the record is shown",
    ("nova/web/records_pages.py", "_sits_below"): "which places a form leaves out, since they are under the record itself: "
                                                  "nothing of what it reads is said",
    ("nova/web/records_pages.py", "_record_moves"): "a card of a list or board already reached (search_records); the "
                                                   "raw copy is what the moves are worked out from, never shown",
    ("nova/setup_flow.py", "asked"): "what the gates of Setup's workflow are asked about: the record of a definition or a specification, for "
                                     "whoever may move it; only yes, or the gate's own words, come back",
    ("nova/setup_flow.py", "_setup_flow_leaves"): "how many specifications wait in a state that would go, which refuses the change; none comes back",
    ("nova/setup_flow.py", "_setup_flow_taken_up"): "Nova's own bookkeeping, as the hub: the specifications that wait in a state that is gone are put in "
                                                    "the first there is; none comes back",
    ("nova/approved.py", "put"): "whether the records that Nova itself brings are there already; only the references it was given come back",
    ("nova/approved.py", "put_again"): "what a record that Nova itself keeps in force says, written over with what it says now; nothing comes back",
    ("nova/permission_lines.py", "named"): "whether there is a standard permission specification: it says who may do what, so nobody's reach is asked",
    ("nova/permission_lines.py", "_write"): "a next version of Standard that is being written, rewritten by Nova as it was; only the lines in force come back",
    ("nova/permission_lines.py", "_noted"): "the version of Standard, which Nova notes; nothing comes back",
    ("nova/permission_lines.py", "_put_in_step"): "whether there is one yet, and its version: Nova keeps it in step with the access lists",
    ("nova/permission_lines.py", "name_record_specifications"): "Nova's own, at its start: which permission specifications name no record "
                                                                "specification yet; nothing comes back",
    ("nova/permission_lines.py", "_to_name"): "Nova's own, at its start: which record specification all spaces using one name; only that comes back, to Nova",
    ("nova/permission_lines.py", "_name"): "the same record, written by Nova with the one name added; whoever may read it read the rest",
    ("nova/permission_lines.py", "new_problems"): "Standard as stored, checked with the lines chosen for new types; only what is wrong with those is said",
    ("nova/permission_lines.py", "_newly_unlisted"): "the draft as it is stored, to tell a type its writer adds from one it had; only types the writer "
                                                     "names come back",
    ("nova/specification_pick.py", "_types"): "Nova's own, at its start: which types have records, to compare who may do what before and after",
    ("nova/specification_pick.py", "_plan"): "Nova's own, at its start: the names permission specifications have, so a new one has its own; nobody is shown them",
    ("nova/specification_pick.py", "_new"): "Nova's own, at its start: a permission specification made for spaces, which whoever may read the one it is made from reads",
    ("nova/specification_pick.py", "name_of"): "Nova's own, at its start: the name of a specification for the name of the one made from it",
    ("nova/specifications.py", "spaces_using"): "which spaces follow a specification, as references: whoever is told of them is told through ``spaces_told``, which counts those they may not open",
    ("nova/specifications.py", "_spaces_said"): "which space specifications there are, by id, to read what each in force says at once; nobody is told of one by it",
    ("nova/specifications.py", "_linked_spaces"): "what each space says it follows, read to work out who may do what there; nobody is told of a space by it",
    ("nova/space_choice.py", "followed_choice"): "which specification a space names, as a reference, for whoever was let read the space before it is asked",
    ("nova/closed_spaces.py", "why"): "whether nobody can open a space: which specification it names and whether that is in force; only the reason comes back, "
                                      "which names nothing, and only policy owners are shown it",
    ("nova/specification_link.py", "_write_for"): "Nova's own, at an upgrade: whether an id of a space specification is taken; nothing comes back to anybody",
    ("nova/specification_link.py", "cannot"): "Nova's own, at its start: which specifications are limited, so the upgrade is not tried; the history is all that is told of it",
    ("nova/specification_link.py", "_write"): "Nova's own, at its start: which ids of space specifications are taken; nothing comes back to anybody",
    ("nova/specification_link.py", "name_of"): "Nova's own, at its start: the name a space specification is given after what it names, none of them kept to some people",
    ("nova/plain.py", "_change_lines"): "Nova's own: the lines of Standard, which say a workflow for a type; put back with lines added or taken out",
    ("nova/plain.py", "_take_up"): "Nova's own, where a type gets a workflow: each record loses its state and nothing of it is told; the track names "
                                   "keys and states of those that stay, as the other upgrade entries do",
    ("nova/plain.py", "_move_as_edit"): "Nova's own, once at an upgrade: the lines of the permission specifications; nothing is shown",
    ("nova/specification_join.py", "cannot"): "Nova's own, at its start: which specifications are limited, so the upgrade is not tried; the history is "
                                              "told how many of which type, never which (``without_refs``)",
    ("nova/specification_join.py", "_spaces"): "Nova's own, at its start: every space, to compare what each follows before and after; nobody is shown one",
    ("nova/specification_join.py", "_apply"): "Nova's own, at its start: what the old specifications say, to put it into the record specifications",
    ("nova/specification_join.py", "_plan"): "whether an address is free for a record specification that is to be made; nothing of it is read",
    ("nova/specification_join.py", "_write"): "the record specification that takes the old ones in, written by Nova; whoever may read it read what it said",
    ("nova/specification_join.py", "_draft"): "a draft of an old specification goes into the one draft it belongs to, by Nova; its writers stay its authors",
    ("nova/specification_join.py", "_retire"): "the old specification is retired by Nova; nothing of it is told",
    ("nova/specifications.py", "to_come"): "whether Nova's own first specification is there yet, which every space may name; nothing comes back",
    ("nova/specifications.py", "read"): "the references of the specifications, as the hub: what those in force give a type decides how it works for "
                                        "everyone. One is named only to who may open it (``told``)",
    ("nova/upgrades.py", "state_from_field_words"): "every permission specification in force, to say to the policy owner who upgrades which groups gain "
                                                    "or lose a move: they may read and write them all",
    ("nova/upgrades.py", "_in_one_step"): "only how many records the types it would change have, told to the policy owner who upgrades, so that "
                                          "they know why everyone is to be locked out meanwhile; no record comes back",
    ("nova/specifications.py", "in_force_of"): "the specifications of a kind that were approved, by reference, for the form of a new space: one that "
                                               "says who may do what is offered to whoever makes a space, by its name alone (``offered``)",
    ("nova/space_choice.py", "permissions_followed"): "which permission specification a space follows: only that reference comes back, to a page or a "
                                                      "proposal that has asked who may open the space, and to an approval, which names no space",
    ("nova/space_choice.py", "_space_to_change"): "the space a proposal is about, for the proposal's own checks: whoever proposes has opened it "
                                                  "(``read_record``) or nobody can (``closed_spaces.why``), and whoever may not is told only that it is one (``_what``)",
    ("nova/specifications.py", "give"): "Nova's own bookkeeping, as the hub: each space that names no specification is given the first one; "
                                         "nothing is shown",
    ("nova/shown.py", "_who"): "whom the hub asks to fill a screen in: only the assignee is read of the record, and nobody is asked who may not "
                               "open and edit it (``why_not``)",
    ("nova/shown.py", "_ask"): "the same ask, as the hub: which screen the record has, for a piece of work of whoever may open the record",
    ("nova/finished.py", "__init__"): "whether the work on each is finished, by its reference: put on records that the reader is already shown, "
                                      "or into a query that their reach is in; no record comes back",
    ("nova/finished.py", "_asked_alone"): "the same, by the references of the ones in a state their workflow has no longer: no record is read, only which",
    ("nova/pull_back.py", "take_back_offer"): "asked by the record's own page and by its page to take it back, once either has read it as the "
                                              "member; nothing for anyone but who sent it on",
    ("nova/pictures.py", "_spaces_with_a_tab"): "reads the records of views for which pictures are on them, and says only a space one of whose such views "
                                                "the reader may open (views_open_to); nothing else of a record is told",
    ("nova/pictures.py", "_version"): "reads the picture only for what it is kept in, once the reader may read its type and it is not closed to them "
                                      "(``views_access.closed``); what comes back is a version they are told of (``_told_through``)",
    ("nova/people.py", "_keep_member_record"): "Nova's own bookkeeping, as the hub: reads the member's record only to put it in step with "
                                              "their account; nothing is shown",
    ("nova/people.py", "_free_kind_id"): "whether there is a record of a type by that name, before Nova gives one of its own the name: yes or no",
    ("nova/people.py", "_members_by_kind"): "Nova's own upgrade, as the hub: which records of Member there are, to make each one of its kind; "
                                            "nothing of them is given to anybody",
    ("nova/retype.py", "split_type"): "rewrites every record of a type under the types that take its place, for the upgrade; "
                                      "only counts leave it",
    ("nova/people.py", "sync_member_records"): "the same for every member, in one query: only ids come back",
    ("nova/groups.py", "sync_group_records"): "Nova's own bookkeeping, as the hub: reads the group records it keeps in step "
                                              "with the groups' definitions, only to write what differs; nothing is shown",
    ("nova/definition_records.py", "_free_definition_keys"): "only whether any record is keyed so, to choose the key of a type of Nova's own",
    ("nova/definition_records.py", "definition_ref"): "whether a definition has its record yet: only the reference comes back, and what opens it "
                                                      "asks for the member",
    ("nova/definition_records.py", "_definitions_behind"): "Nova's own bookkeeping, as the hub: reads the definitions' records only to put them in "
                                                           "step with their versions (or to say in ``verify`` which one is not); nothing is shown",
    ("nova/module_records.py", "module_ref"): "whether a module has its record: only the reference comes back, and what opens it asks for the member",
    ("nova/module_records.py", "_keep_records_of"): "Nova's own bookkeeping, as the hub: reads the modules' records only to put them in step with what "
                                                        "is installed; nothing is shown",
    ("nova/module_records.py", "module_record_problems"): "the same comparison, for ``verify``: only which one is out of step comes back",
    ("nova/back_to_default.py", "default_differs"): "whether one of Nova's own specifications says something else than Nova brought it with, for "
                                                    "whoever may write specifications; only yes or no comes back",
    ("nova/where_used.py", "_every_space"): "every space, to count a definition's reach whoever may open them; the pages name only those their reader may "
                                            "open (``UsedPages.spaces_told``) and count the others",
    ("nova/where_used.py", "_kept_where"): "how many records of a type follow which workflow in which space: numbers, told to policy owners alone "
                                           "(``UsedPages._counts_told``)",
    ("nova/setup_space.py", "_setup_space_ready"): "Nova's own bookkeeping, as the hub: reads the space Setup only to make it, or to put it right",
    ("nova/setup_space.py", "setup_space_problems"): "whether the space Setup says what Nova wrote; only that it doesn't is told",
    ("nova/setup_space.py", "_setup_tally"): "how many definitions are in each state, and how many people and groups there are, counted with the condition a list of them is read by for the "
                                            "member (``Hub._listed_where``, reach in it), of the kinds they may read; only numbers come back",
    ("nova/specifications.py", "_for_types"): "what the specification being written said before, to tell which of its types are new to it; a refusal "
                                               "names types only",
    ("nova/specifications.py", "takes_on"): "which spaces name no specification of a kind yet and would come to use the first one: references, told "
                                             "through ``spaces_told``, which counts those the reader may not open",
    ("nova/specifications.py", "take_on"): "the first specification of its kind written into those spaces as it is approved; nothing is shown",
    ("nova/space_choice.py", "_apply_space_permissions"): "whether the space still says what it said when the change was proposed: compared, never told",
    ("nova/specification_split.py", "cannot"): "Nova's own, at its start: which specifications are limited, so the upgrade is not tried",
    ("nova/specification_split.py", "_apply"): "Nova's own, at its start: what the record specifications say, to put it into the ones written for them",
    ("nova/specification_split.py", "_free"): "whether an address is free for a specification that is to be made; nothing of it is read",
    ("nova/specification_split.py", "_in_force"): "the specification that takes over what a record specification said, written by Nova",
    ("nova/specification_split.py", "_draft"): "a change that waits goes into the draft it belongs to, by Nova; its writers stay its authors",
    ("nova/specification_split.py", "_strip"): "the record specification without what is said elsewhere from now on, written by Nova",
    ("nova/flows.py", "lets"): "answers yes or no to the engine's own write check, and nothing of the record: only whether it is kept from somebody",
}


def _raw_reads(fn) -> list[int]:
    """The lines of ``fn`` (not of a function inside it: that one is looked at on its own) that read a record raw."""
    found = []

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) \
                    and child.func.attr in ("read", "search") and isinstance(child.func.value, ast.Attribute) \
                    and child.func.value.attr == "records":
                found.append(child.lineno)
            elif isinstance(child, ast.Attribute) and child.attr == "records" \
                    and isinstance(child.value, ast.Attribute) and child.value.attr == "db":
                found.append(child.lineno)
            visit(child)
    visit(fn)
    return found


def _names(fn) -> set[str]:
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.Name):
            out.add(n.id)
    return out


def _functions(tree):
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


EDITOR = [ROOT.parent / "connectors" / "collabora" / "lib" / f"{name}.py" for name in (
    "coedit", "collabora", "coolpass", "coolws", "doorkeeper", "editor", "office_pages", "pptx_blank", "wopi")]


def _modules():
    for path in [*sorted(ROOT.rglob("*.py")), *EDITOR]:
        yield path.relative_to(ROOT.parent).as_posix(), ast.parse(path.read_text())


def test_nothing_asks_a_directive_alone_whether_a_record_is_kept_from_a_member():
    """Rule 13 (the ref): ``restrictions.withholds_from`` is called only where ``Hub.kept_from`` is made, and in the
    restrictions themselves. Anything else would let a record out of a member's reach through a copy of it."""
    allowed = {"nova/hub.py", "nova/restrictions.py"}
    found = []
    for rel, tree in _modules():
        if rel in allowed:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Attribute) and n.attr == "withholds_from":
                found.append(f"{rel}:{n.lineno}")
    assert found == [], "ask Hub.kept_from(member, ref, reaching=...) instead:\n" + "\n".join(found)


def test_a_stored_record_is_shown_as_its_page_shows_it_and_not_only_redacted():
    """``redact`` takes any version of a record and says nothing of a draft: a record read from the store on the spot goes through
    ``face_of``, which gives who is not shown the draft of one being revised its version in force."""
    found = [f"{rel}:{n.lineno}" for rel, tree in _modules() for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "redact"
             and any(isinstance(x, ast.Attribute) and x.attr == "read" and isinstance(x.value, ast.Attribute) and x.value.attr == "records"
                     for a in n.args for x in ast.walk(a))]
    assert found == [], "ask Hub.face_of(member, rec):\n" + "\n".join(found)


def test_a_function_that_reads_a_record_raw_goes_through_redact_or_reach_or_says_why_not():
    """Rule 13 (the record): every function outside the allow-listed modules that reads ``records.read``,
    ``records.search`` or ``db.records`` also goes through ``redact`` or reach, or is on the list with its reason."""
    found, seen = [], set()
    for rel, tree in _modules():
        if rel in MODULES:
            continue
        for fn in _functions(tree):
            lines = _raw_reads(fn)
            if not lines or _names(fn) & GUARDS:
                continue
            seen.add((rel, fn.name))
            if (rel, fn.name) not in FUNCTIONS:
                found.append(f"{rel}:{lines[0]} {fn.name}")
    assert found == [], ("a raw record read with no redact or reach: use redact/kept_from, or add it to FUNCTIONS "
                         "with the reason it is right:\n" + "\n".join(found))
    stale = [k for k, why in FUNCTIONS.items() if k not in seen]
    assert stale == [], f"allow-listed, and no longer a raw read without a guard: {stale}"


def test_every_allow_listed_module_exists_and_says_why():
    for rel, why in MODULES.items():
        assert (ROOT.parent / rel).exists(), rel
        assert len(why) > 20, f"{rel}: say why its raw reads are right"
    for key, why in FUNCTIONS.items():
        assert (ROOT.parent / key[0]).exists(), key
        assert len(why) > 20, f"{key}: say why it is right"
