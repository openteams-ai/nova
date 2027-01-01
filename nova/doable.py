"""Every change a page can make, once (#790): what the chat does, and why not where it doesn't.

An :class:`Entry` says what the change is in words, what it is about, the pages' routes that make it, the Hub function that
does it, and how a chat has it:

- ``tool("create_{type}")``: a tool of its own (``{type}`` and the like stand for a type's or a workflow's id);
- ``DO`` / ``REMOVE``: through ``do_it`` or ``remove_it`` (``nova/mcp_do.py``). Such an entry also has ``needs``, ``may``
  (whether this person may do it to this now, asked of the Hub and never copied) and ``run``, which calls the Hub as the
  page does;
- ``later(step)``: not yet, and the step of #790 that brings it (2 building, 3 everyday work and files, 4 the organization);
- ``never(reason)``: always a person's own, on a page; the reason is one of :data:`REASONS`.

``tests/test_doable.py`` walks every route of the pages that changes something: one that is in no entry, and not in
:data:`NOT_LISTED`, fails. ``routes`` names them as ``handler`` or ``handler:verb``.

Where a page asks something before it does it, ``run`` returns ``{"question": words, "needs": [...]}`` and nothing is
changed. Who may is asked of the member as given: for a chat, as the model holds them (``nova/acting.py``)."""

from __future__ import annotations

from dataclasses import dataclass, field as dataclass_field

from . import acting, doable_more as more, schema, visibility
from .doable_more import Need
from .hub import HubError, Invalid

RECORD, SPACE, DEFINITION, WORK, ORGANIZATION = "record", "space", "definition", "work", "organization"

APPROVAL, SIGN_IN, SAID, SET_UP = "approval", "sign_in", "said_it", "first_set_up"
REASONS = {APPROVAL: "approving, signing, deciding, or putting something into force",
           SIGN_IN: "signing in, passphrases, keys, tokens and sign-in codes",
           SAID: "saying that one has read or understood something",
           SET_UP: "the first set-up of an organization"}

# routes that are no change a person makes on a page, and why
NOT_LISTED = {
    "api_me_alive": "a program says it is running",
    "page_screen_moved": "an older address that only sends you on",
    "api_item_thinking": "an agent's own report while it works on a step",
    "api_item_model": "an agent's own report while it works on a step",
    "api_item_internet": "an agent's own report while it works on a step",
    "api_item_sources": "an agent's own report while it works on a step",
    "api_item_scratch": "an agent's own notes while it works on a step",
    "api_item_parts": "an agent's own report while it works on a step",
    "api_item_drawn": "an agent's own report while it works on a step",
    "api_emit": "an event a program sends",
    "api_outbox_verb:claim": "the sender program's own", "api_outbox_verb:sent": "the sender program's own",
    "api_outbox_verb:failed": "the sender program's own",
    "api_mention_verb:reply": "an agent's answer to a mention (it has a tool: answer_mention)",
    "api_mention_verb:suggest": "an agent's answer to a mention",
    "api_mention_sources": "an agent's reading while it answers a mention",
    "api_action_check": "reads a text for faults and keeps nothing",
    "api_check_workflow": "reads a text for faults and keeps nothing",
    "api_check_block": "reads a text for faults and keeps nothing",
    "api_definition_check": "reads a text for faults and keeps nothing",
    "api_block_class": "works out how a text looks and keeps nothing",
    "post_limits_told": "says what a choice of a limit would change and keeps nothing",
    "api_view_draft": "draws what is being edited and keeps nothing",
    "api_screen_draft": "draws what is being edited and keeps nothing",
    "post_dashboard_from_text": "shows a text in the editor and keeps nothing",
    "post_view_file": "shows a file's text in the editor and keeps nothing",
    "post_action_from_file": "shows an action's files in the form and keeps nothing",
    "post_action_try": "tries the text of an action on a record and keeps nothing: it runs code nobody has approved, so a person presses it",
    "post_settings_build": "shows a form's text and keeps nothing",
    "api_live_join": "says who is looking at an open editor",
    "api_live_caret": "says where somebody's caret is",
    "api_live_leave": "says somebody left an open editor",
}


@dataclass(frozen=True)
class Entry:
    id: str
    title: str         # what the page's button says, where it has one
    words: str
    about: str
    routes: tuple
    how: tuple         # ("tool", name) | ("do",) | ("remove",) | ("later", step) | ("never", reason)
    does: str = ""     # "hub.x" as an attribute path of the Hub ("engine.cancel"), or "module:function"
    needs: tuple = ()
    may: object = dataclass_field(default=None, compare=False)    # (hub, member, thing) -> {need: choices} or None
    run: object = dataclass_field(default=None, compare=False)    # (hub, member, thing, with) -> dict


DO, REMOVE = ("do",), ("remove",)


def tool(name: str) -> tuple:
    return ("tool", name)


def later(step: int) -> tuple:
    return ("later", step)


def never(reason: str) -> tuple:
    return ("never", reason)


# ---------------------------------------------------------------------------------------------- the changes of do_it
# ``thing``: a record's Type/id, a run (a piece of work), or None (what is the member's own)

def _view_at(hub, ref: str):
    v = hub.view(ref.partition("/")[2]) if ref else None   # (a view's record goes by the view's id)
    return v if v is not None and v.ref == ref else None


def _copy_may(hub, member, ref):
    v = _view_at(hub, ref)
    if v is None or hub.view_out_of_sight(member, v) or hub.view_refusal(member, v):
        return None
    to = {f"{r['resourceType']}/{r['id']}": hub.short_title(r) for r in hub.spaces_to_edit(member)}
    to.pop(v.space, None)
    return {"space": to} if to else None


def _copy(hub, member, ref, given):
    v = _view_at(hub, ref)
    if v is None:
        raise Invalid("only a view is copied, to another space")
    out = hub.copy_view(member, v.id, given["space"])
    return {"ref": out["ref"], "said": f"{v.title} is copied"}


def _restore_may(hub, member, ref):
    rec = hub.read_record(member, ref, raw=True)   # (refused as opening it is)
    rt = hub.record_type((rec or {}).get("resourceType") or "")
    if rec is None or rt is None or not hub.is_gone(rec, rt) or not hub.may_restore(member) or hub.restore_refusal(member, ref):
        return None
    return {}


def _restore(hub, member, ref, given):
    hub.restore_record(member, ref, str(given.get("why") or ""))
    return {"ref": ref, "said": "restored"}


def _version_may(hub, member, ref):
    rtype, rid = ref.split("/", 1)
    rec = hub.records.read(rtype, rid)
    if rec is None or hub.is_gone(rec, hub.record_type(rtype)) or not hub.may(member, "edit", ref, reach=hub.reach(member)):
        return None
    now = str((rec.get("meta") or {}).get("versionId", ""))
    earlier = [str(v["version"]) for v in hub.record_history(member, ref) if str(v["version"]) != now]
    return {"version": {v: f"version {v}" for v in earlier}} if earlier else None


def _version_back(hub, member, ref, given):
    from .live import live_of
    try:
        version = int(str(given["version"]))
    except ValueError:
        raise Invalid("choose a version to restore") from None
    out = live_of(hub).restore(member, ref, version)
    return {"ref": ref, "version": str((out.get("meta") or {}).get("versionId", "")), "said": f"version {version} is put back"}


def _follow_may(on):
    def may(hub, member, ref):
        if member.get("kind") != "person" or not hub.following.may_read(member, ref):
            return None
        return {} if hub.following.is_following(member, ref) is not on else None
    return may


def _follow(hub, member, ref, given):
    hub.following.follow(member, ref)
    return {"ref": ref, "said": "you follow it"}


def _unfollow(hub, member, ref, given):
    hub.require_there(member, ref)   # as the page asks of every address that names a record
    hub.following.unfollow(member, ref)
    return {"ref": ref, "said": "you no longer follow it"}


def _ack_may(hub, member, thing):
    got = acting.notices_for_model(hub, member)["notices"]
    return {"notices": {n["id"]: f"{n['kind']}: {n['title']}" for n in got}} if got else None


def _ack(hub, member, thing, given):
    ids = given["notices"]
    if not isinstance(ids, list) or not ids:
        raise Invalid("name the notices to tick off, by id")
    ticked, refused = 0, None
    for nid in ids:   # as the page: one that is done already, or not theirs, leaves the others to go
        try:
            hub.engine.acknowledge(member, str(nid))
            ticked += 1
        except HubError as exc:
            refused = exc
    if not ticked:
        raise refused
    return {"ticked": ticked, "said": f"{ticked} ticked off"}


def failed_steps(hub, member, run) -> dict:
    """The steps of a run that failed and are run again by hand, by id, as the member may be told of them."""
    wf = hub.workflow_of(run)[0]
    viewer = visibility.Viewer(hub, member)
    return {sid: next((s.title for s in wf.steps if s.id == sid), "") or sid for sid, st in run["steps"].items()
            if st.get("state") == "failed" and not st.get("failed_over") and viewer.step_visible(wf, sid)[0]}


def _retry_may(hub, member, run):
    if run["status"] != "running" or not hub.is_policy_owner(member):
        return None
    steps = failed_steps(hub, member, run)
    return {"step": steps} if steps else None


def _missing(hub, run, step: str) -> list[dict]:
    return hub.engine.missing_for_move(run, step)


def _retry(hub, member, run, given):
    sid, values = str(given["step"]), given.get("values") or {}
    if not isinstance(values, dict):
        raise Invalid("values is an object: field names and what to write")
    asks = hub.is_policy_owner(member) and sid in failed_steps(hub, member, run)   # only where the page shows the step's box
    if not values and asks and (lacks := _missing(hub, run, sid)):
        return {"question": "Fill in what the step needs, then it is tried again: " + ", ".join(f["label"] for f in lacks),
                "needs": [{"name": f["name"], "label": f["label"], "type": f["type"]} for f in lacks]}
    lacks = {f["name"]: f for f in _missing(hub, run, sid)} if values else {}
    values = {k: {"reference": v} if lacks.get(k, {}).get("type") == "reference" and isinstance(v, str) else v
              for k, v in values.items()}
    hub.engine.retry(member, run["id"], sid, str(given.get("reason") or ""), values)
    return {"said": "it is tried again"}


def _cancel_may(hub, member, run):
    return {} if run["status"] == "running" and hub.engine.cancel_refusal(member, run) is None else None


def _cancel(hub, member, run, given):
    hub.engine.cancel(member, run["id"], str(given.get("reason") or ""))
    return {"said": "the work is cancelled"}


# ---------------------------------------------------------------------------------------------- the list
def _e(eid, title, words, about, routes, how, does="", **more) -> Entry:
    return Entry(eid, title, words, about, tuple(routes.split()), how, does, **more)


_REASON = Need("reason", "text", "why (kept on the track)")

ENTRIES = (
    # records
    _e("record.create", "Create", "Make a new record.", RECORD,
       "post_record_create api_create_record post_add_here post_subject post_booking_new post_specification_copy", tool("create_{type}"), "create_record"),
    _e("record.update", "Edit", "Change a record's fields.", RECORD,
       "api_update_record post_field api_record_title post_record:edit api_live_ops api_live_done", tool("update_{type}"), "update_record"),
    _e("record.move", "Move", "Take a record to another state of its lifecycle.", RECORD, "post_record:move", tool("move_{type}"), "move_record"),
    _e("record.sign", "Sign", "Sign a record.", RECORD, "post_record:sign api_sign", never(APPROVAL), "sign_record"),
    _e("record.delete", "Delete", "Put a record aside.", RECORD, "post_delete api_delete_record", tool("delete_{type}"), "delete_record"),
    _e("record.restore", "Restore", "Bring a deleted record back.", RECORD, "post_undelete api_restore_record", DO, "restore_record",
       needs=(Need("why", "text", "why it is brought back (kept on the track)", False),), may=_restore_may, run=_restore),
    _e("record.version_back", "Restore version", "Put back what an earlier version of a record said, as a new version.", RECORD,
       "post_restore", DO, "live.restore", needs=(Need("version", "version", "the version to put back"),), may=_version_may,
       run=_version_back),
    _e("record.follow", "Follow", "Be told when somebody else changes a record.", RECORD, "post_follow:follow", DO, "following.follow",
       may=_follow_may(True), run=_follow),
    _e("record.unfollow", "Unfollow", "Stop being told of a record.", RECORD, "post_follow:unfollow", DO, "following.unfollow",
       may=_follow_may(False), run=_unfollow),
    _e("record.place", "Move to another place", "Move a record to another space, folder or record, or put it in order.", RECORD,
       "post_place", tool("move_to_place"), "place"),
    _e("record.kind", "Change type", "Change a record to another kind of its family.", RECORD, "post_kind", tool("change_kind_{type}"), "change_kind"),
    _e("record.assign", "Assign", "Give a record to somebody.", RECORD, "post_assign", tool("assign_record"), "assign"),
    _e("record.agent", "Ask an agent", "Fill in the question for an agent to write a draft; you send it on the page.", RECORD,
       "post_draft_agent", DO, "prepare_agent_ask", needs=(more.AGENT, Need("ask", "text", "what it should write", False)),
       may=more.may_ask_agent, run=more.ask_agent),
    _e("record.agent_stop", "Take the agent off", "Stop an agent writing for a record.", RECORD, "", REMOVE, "drop_agent",
       may=more.may_stop_agent, run=more.stop_agent),
    _e("record.reporter", "Change reporter", "Say who asked for a record.", RECORD, "post_reporter", DO, "set_reporter",
       needs=(Need("to", "person", "who asked for it: a name, an id or me"),), may=more.may_reporter, run=more.reporter),
    _e("record.reschedule", "Move to another time", "Change a booking's time: its start and end.", RECORD, "post_reschedule",
       tool("update_{type}"), "update_record"),
    _e("record.link", "Link", "Link a record to another.", RECORD, "post_link:link api_link:link", DO, "link",
       needs=(Need("rel", "text", "the kind of link"), Need("to", "record", "the record to link to")), may=more.may_link, run=more.link),
    _e("record.unlink", "Unlink", "Take a link off.", RECORD, "post_link:unlink api_link:unlink", REMOVE, "unlink",
       needs=(Need("rel", "text", "the kind of link"), Need("to", "record", "the record it is linked to"), more.CONFIRM),
       may=more.may_unlink, run=more.unlink),
    _e("record.attach", "Attach", "Attach or replace a file.", RECORD, "post_attach api_add_file", tool("attach_file"), "attach"),
    _e("record.read_file", "Try again", "Have a file's words read again.", RECORD, "post_read_file", DO, "read_again",
       needs=(Need("file", "text", "the file"),), may=more.may_read_again, run=more.read_again),
    _e("record.fill_fields", "Fill in its fields", "Write values into the fields of a draft's Word, Excel or PowerPoint file.", RECORD,
       "", DO, "nova.hooks:fill_file_fields",
       needs=(Need("values", "text", "each field's words by its tag, as {tag: words}; read_page what fields lists them"), more.CONFIRM),
       may=more.may_fill, run=more.fill),
    _e("record.import", "Import", "Bring in a list of records.", RECORD, "post_import api_import", tool("import_records"),
       "nova.importer:run"),
    _e("record.repin", "Use the latest version", "Point a record at another's newest version.", RECORD, "post_repin", DO, "repin",
       needs=(Need("field", "text", "the field that pins it"), Need("target", "record", "which of them (left out: all in the field)", False)),
       may=more.may_repin, run=more.repin),
    _e("record.take_back", "Take back", "Take back what you sent on; you press the button on the page.", RECORD, "post_take_back", DO,
       "take_back", may=more.may_take_back, run=more.take_back),
    _e("record.drop_revision", "Discard the draft", "Throw away a revision not yet approved; you press the button on the page.", RECORD,
       "post_drop_revision", REMOVE, "drop_revision", may=more.may_drop_revision, run=more.drop_revision),
    _e("record.said_read", "Mark as read", "Say that you read what an agent wrote.", RECORD, "post_read", never(SAID), "mark_read"),
    _e("record.emergency", "Emergency access", "Open what is kept from you, in an emergency.", RECORD, "post_override", never(APPROVAL), "break_glass"),
    _e("record.limit", "Limit", "Say who may see or change a record. It waits for one yes on the record's page.", RECORD, "post_limits", DO,
       "set_limit", needs=(Need("kind", "choice", "see or change"), Need("people", "text", "who is on it: ids or names, a list", False),
                           Need("groups", "text", "the groups on it, a list", False), Need("why", "text", "why, for whoever says yes", False)),
       may=more.may_limit, run=more.limit),
    _e("record.lift_limit", "Lift the limit", "Lift a limit from a record. It waits for one yes on the record's page.", RECORD, "", DO,
       "lift_limit", needs=(Need("kind", "choice", "see or change"), Need("why", "text", "why, for whoever says yes", False)),
       may=more.may_lift, run=more.lift),
    # spaces and lists
    _e("space.add", "Add to space", "List a record in another space too.", SPACE, "post_add_to_space", tool("add_to_space"), "add_to_space"),
    _e("space.listing", "Take out", "Change or end a space's listing of a record.", SPACE, "post_space_listing",
       tool("take_out_of_space"), "take_out_of_space"),
    _e("space.permissions", "What holds in it", "Propose another space specification for a space. It waits for one yes on the space's page.",
       SPACE, "post_space_permissions post_closed_space", DO, "propose_space_permissions", needs=(Need("to", "record", "the space specification"),
       Need("records", "choice", "where records would follow another workflow", False), Need("why", "text", "why, for whoever says yes", False)),
       may=more.may_space_permissions, run=more.space_permissions),
    # views
    _e("view.copy", "Copy to another space", "Make a view again in another space.", RECORD, "post_space_view:copy", DO, "copy_view",
       needs=(Need("space", "space", "the space to copy it to"),), may=_copy_may, run=_copy),
    _e("view.order", "Move the tab", "Move a space's view among its tabs.", SPACE, "post_space_view:earlier post_space_view:later", later(2), "move_view"),
    _e("view.save", "Save as a view", "Keep a search, a picture or a design as a view.", DEFINITION,
       "post_view_from_search post_picture_tab post_dashboard_save", later(2), "save_view"),
    _e("view.version", "Take or drop a change", "Take, drop or go back to a text of a view.", DEFINITION,
       "post_view_version:back post_view_version:take post_view_version:drop", later(2), "take_view_change"),
    _e("filter.save", "Save the filter", "Keep a filter of a list as your own.", ORGANIZATION, "post_filter_save", DO, "save_filter",
       needs=(Need("name", "text", "what to call it"), Need("type", "text", "the record type"),
              Need("query", "text", "the filters and sort, as the list's address has them after the ?")), may=more.may_save_filter,
       run=more.save_filter),
    _e("filter.rename", "Rename a filter", "Rename one of your own filters.", ORGANIZATION, "post_filter_change:rename", DO, "rename_filter",
       needs=(Need("filter", "text", "the filter"), Need("name", "text", "what to call it")), may=more.may_filters, run=more.rename_filter),
    _e("filter.delete", "Delete a filter", "Delete one of your own filters.", ORGANIZATION, "post_filter_change:delete", REMOVE,
       "delete_filter", needs=(Need("filter", "text", "the filter"),), may=more.may_filters, run=more.delete_filter),
    # pictures
    _e("picture.draw", "Draw", "Draw or change a picture.", RECORD, "post_draw", tool("draw_picture"), "create_record"),
    # comments
    _e("comment.add", "Comment", "Comment on a record.", RECORD, "post_comment", tool("add_comment"), "live.comment"),
    _e("comment.reply", "Reply", "Reply to a comment.", RECORD, "post_comment_verb:reply", tool("add_comment"), "live.reply"),
    _e("comment.resolve", "Resolve", "Resolve a comment.", RECORD, "post_comment_verb:resolve", DO, "live.resolve",
       needs=(more.COMMENT,), may=more.may_resolve(True), run=more.resolve(True)),
    _e("comment.reopen", "Reopen", "Open a resolved comment again.", RECORD, "post_comment_verb:reopen", DO, "live.resolve",
       needs=(more.COMMENT,), may=more.may_resolve(False), run=more.resolve(False)),
    _e("comment.delete", "Delete a comment", "Delete a comment or reply of your own.", RECORD, "post_comment_verb:delete post_reply_delete",
       REMOVE, "live.delete", needs=(more.COMMENT, more.CONFIRM), may=more.may_delete_comment, run=more.delete_comment),
    _e("comment.accept", "Accept", "Take a suggested edit: the record is changed.", RECORD, "post_suggestion:accept", DO,
       "live.decide_suggestion", needs=(more.SUGGESTION,), may=more.may_suggestion(True), run=more.suggestion(True)),
    _e("comment.reject", "Reject", "Turn down a suggested edit.", RECORD, "post_suggestion:reject", DO,
       "live.decide_suggestion", needs=(more.SUGGESTION,), may=more.may_suggestion(False), run=more.suggestion(False)),
    # work
    _e("work.start", "Start", "Start a workflow.", WORK, "api_start post_start_any", tool("start_{workflow}"), "engine.start"),
    _e("work.cancel", "Cancel this work", "Stop a piece of work. It cannot be undone.", WORK, "post_cancel api_cancel", REMOVE,
       "engine.cancel", needs=(_REASON,), may=_cancel_may, run=_cancel),
    _e("work.retry", "Try it again", "Try a failed step again, with what it was missing.", WORK, "post_retry", DO, "engine.retry",
       needs=(Need("step", "step", "the failed step"), Need("reason", "text", "what was fixed (kept on the track)"),
              Need("values", "values", "what the record was missing, by field name", False)), may=_retry_may, run=_retry),
    _e("work.newer_version", "Move to the version in force", "Move old work to the workflow now in force.", WORK, "post_move_to_version", DO,
       "move_run_to_version_in_force", needs=(Need("why", "text", "why"),), may=more.may_newer_version, run=more.newer_version),
    _e("work.records_states", "Say where records go", "Say which state records take under a changed workflow.", DEFINITION,
       "post_version_records post_line_records", later(2), "update_record"),
    _e("item.claim", "Claim", "Take an item.", WORK, "api_item_verb:claim post_item:claim post_board_move", tool("claim_item"), "engine.claim"),
    _e("item.complete", "Complete", "Finish a task with its answer.", WORK, "api_item_verb:complete post_item:complete post_item:keep",
       tool("complete_item"), "engine.complete"),
    _e("item.release", "Give back", "Give an item back.", WORK, "api_item_verb:release post_item:release", tool("release_item"), "engine.release"),
    _e("item.ask_again", "Ask the agent again", "Send work an agent passed up back to the agents.", WORK,
       "api_item_verb:ask-again post_item:ask-again", tool("ask_agent_again"), "engine.ask_agent_again"),
    _e("item.take_over", "Take over", "Take an item from whoever has it, or give it to somebody.", WORK,
       "api_item_verb:take-over post_item:take-over", DO, "engine.take_over",
       needs=(Need("item", "text", "the item"), Need("note", "text", "why it is moved: whoever had it sees this"),
              Need("to", "person", "who gets it: a name, me, or queue (left out: you, where it is overdue)", False)),
       may=more.may_take_over, run=more.take_over),
    _e("item.decide", "Decide", "Decide an approval.", WORK, "api_item_verb:decide post_item:decide", never(APPROVAL), "engine.decide"),
    _e("notice.ack", "Dismiss notices", "Tick off notices.", ORGANIZATION, "post_notices_ack api_item_verb:ack post_item:ack", DO,
       "engine.acknowledge", needs=(Need("notices", "ids", "the notices to tick off"),), may=_ack_may, run=_ack),
    # definitions
    _e("definition.propose", "Propose", "Propose a new or changed definition.", DEFINITION,
       "post_definition_propose post_type_build post_structure post_make_screen post_screen post_skill_check post_propose api_propose "
       "post_import_bpmn", tool("propose_change"), "propose"),
    _e("definition.propose_code", "Propose code", "Propose an own action or a custom block.", DEFINITION,
       "post_action_propose post_block_propose api_propose_block", later(2), "propose"),
    _e("definition.skill_file", "From a file", "Propose a skill from a file.", DEFINITION, "post_skill_file", later(2), "propose"),
    _e("definition.approve", "Approve", "Approve a definition, or put an earlier one back into force.", DEFINITION,
       "post_definition_verb:approve post_definition_verb:rollback post_workflow_verb:approve post_block_verb:approve "
       "post_action_verb:approve post_action_verb:rollback post_together:approve api_approve api_approve_block "
       "post_definition_retire:approve-retire post_not_used:approve post_version_move post_specification_set:approve", never(APPROVAL), "approve"),
    _e("definition.draft", "Send or discard", "Send a draft for approval, discard it, or withdraw a proposal.", DEFINITION,
       "post_definition_verb:send post_definition_verb:drop post_definition_verb:withdraw post_workflow_verb:send "
       "post_workflow_verb:drop post_workflow_verb:withdraw post_block_verb:send post_block_verb:drop post_block_verb:withdraw "
       "post_action_verb:send post_action_verb:drop post_action_verb:withdraw post_together:withdraw post_specification_set:send", later(2), "withdraw"),
    _e("definition.together", "Approve together", "Join changes so that they are approved as one.", DEFINITION, "post_join", later(2), "join_together"),
    _e("definition.retire", "Retire", "Ask that a definition be retired or not used, or take that back.", DEFINITION,
       "post_definition_retire:retire post_definition_retire:withdraw-retire post_not_used:propose post_not_used:withdraw", later(2), "retire"),
    _e("definition.default", "Back to the default", "Propose the text as shipped, or take or keep what an upgrade offers.", DEFINITION,
       "post_default post_offered", later(2), "propose_default"),
    _e("definition.setup_flow", "Change how Setup approves", "Change or put back the workflow of Setup.", ORGANIZATION,
       "post_setup_flow_change post_setup_flow_restore", later(2), "ask_flow"),
    _e("permissions.edit", "Permission lines", "Write the lines of a permission specification.", DEFINITION,
       "post_permissions_new post_permission_line post_permission_field post_permission_earlier post_permission_copy", later(2), "update_record"),
    _e("access.propose", "Who may start", "Who may start a workflow by hand and take its ways out is proposed on its Access tab: the page.",
       ORGANIZATION, "post_workflow_access", DO, "propose_access", needs=(Need("workflow", "text", "the workflow"),),
       may=more.may_access, run=more.access),
    _e("pack.page", "Module page", "What a module's own page does is done on that page: its address.", ORGANIZATION, "post_pack_page", DO,
       "nova.hooks:routes", needs=(Need("page", "text", "the page"),), may=more.may_page, run=more.page),
    # the organization
    _e("organization.settings", "Organization settings", "Change a setting of the organization. It waits for one yes, or is proposed.",
       ORGANIZATION, "post_organization post_data_location post_declared", DO, "set_organization",
       needs=(Need("setting", "text", "the setting"), Need("value", "text", "what it is to be"), Need("note", "text", "why", False)),
       may=more.may_settings_of, run=more.organization_setting),
    _e("organization.pages", "Other settings", "The logo, sign-in groups and frames are set on their pages.", ORGANIZATION,
       "post_organization_logo post_frames:propose post_frames:look post_sign_in_groups", DO, "set_organization_logo",
       needs=(Need("page", "choice", "which"),), may=more.may_settings_pages, run=more.settings_page),
    _e("organization.export", "Export", "An export is made on its page.", ORGANIZATION, "post_organization_export", DO,
       "nova.export:value_words", may=more.may_export, run=more.export_page),
    _e("organization.limit", "Let a stuck limit open", "A limit nobody can open any more is opened on its page.", ORGANIZATION, "post_stuck_limit",
       DO, "open_limit", may=more.may_stuck, run=more.stuck_page),
    _e("policy.verb", "Approve a policy", "Approve a change of policy.", ORGANIZATION, "post_policy_verb:approve", never(APPROVAL), "approve_policy"),
    _e("policy.withdraw", "Withdraw a policy change", "Withdraw or decline a proposed change of policy.", ORGANIZATION, "post_policy_verb:withdraw",
       DO, "withdraw_policy", needs=(Need("change", "choice", "which change"), Need("why", "text", "why", False)), may=more.may_withdraw_policy,
       run=more.withdraw_policy),
    _e("group.new", "New group", "Propose a group.", ORGANIZATION, "post_group_new", DO, "propose_group",
       needs=(Need("name", "text", "its name"), Need("description", "text", "what it is", False), Need("people", "text", "its people, a list", False),
              Need("who_can", "choice", "who can be in it (left out: anyone)", False), Need("note", "text", "why", False)),
       may=more.may_group, run=more.new_group),
    _e("group.chat", "Chats and a group", "Propose whether a person's own chat may act with a group for people only. What the people in it may see "
       "and change, their own chats may then too. Signing, deciding and approving stay theirs.", ORGANIZATION, "post_group_chat", DO,
       "propose_group_chat", needs=(Need("group", "choice", "which group"), Need("chats", "choice", "may, or not"), Need("note", "text", "why", False)),
       may=more.may_group_chat, run=more.group_chat),
    _e("member.add", "Add a person or agent", "Add somebody. It waits for one yes on the team's page.", ORGANIZATION,
       "post_team_add api_member_add", DO, "add_member",
       needs=(Need("name", "text", "their name"), Need("kind", "choice", "person, agent or service"), Need("id", "text", "their id"),
              Need("groups", "text", "their groups, a list", False), Need("sponsor", "person", "an agent's or service's sponsor", False),
              Need("why", "text", "why, for whoever says yes", False)),
       may=more.may_add, run=more.add),
    _e("member.invite", "Invitations", "An invitation and the answer to somebody who asks to join are on the team's page.", ORGANIZATION,
       "post_invite post_invite_withdraw post_access_answer:admit post_access_answer:decline", DO, "add_member", may=more.may_add,
       run=more.invite_page),
    _e("member.groups", "Groups", "Change somebody's groups. It waits for one yes on their page.", ORGANIZATION, "post_member:roles api_member_change:roles",
       DO, "set_roles", needs=(Need("member", "person", "who"), Need("groups", "text", "all the groups they are to hold, a list: left out, none", False),
                               Need("why", "text", "why, for whoever says yes", False)), may=more.may_member, run=more.member_groups),
    _e("member.status", "Switch on or off", "Switch somebody on or off. It waits for one yes on their page.", ORGANIZATION,
       "post_member:enable post_member:disable api_member_status", DO, "set_status",
       needs=(Need("member", "person", "who"), Need("status", "choice", "active or disabled"), Need("why", "text", "why", False)),
       may=more.may_member_status, run=more.member_status),
    _e("member.sponsor", "Sponsor", "Change an agent's sponsor. It waits for one yes on its page.", ORGANIZATION,
       "post_member:sponsor api_member_change:sponsor", DO, "set_sponsor",
       needs=(Need("member", "person", "which agent or service"), Need("sponsor", "person", "who sponsors it"), Need("why", "text", "why", False)),
       may=more.may_member, run=more.member_sponsor),
    _e("member.page", "On their page", "A profile, asking to switch somebody off, taking a request back and ending a token are on their page.",
       ORGANIZATION, "post_member:profile post_member:ask-disable post_member:withdraw-disable post_member:withdraw-roles post_member:withdraw-profile "
       "post_member:revoke api_member_change:profile api_member_change:withdraw-roles api_member_change:withdraw-profile "
       "api_member_change:switch-off-request api_member_change:withdraw-switch-off api_member_change:revoke", DO, "request_switch_off",
       needs=(Need("member", "person", "who"),), may=more.may_member, run=more.member_page),
    _e("member.approve", "Approve a member change", "Approve a change to a member.", ORGANIZATION,
       "post_member:approve-roles post_member:approve-profile post_member:approve-disable api_member_change:approve-roles "
       "api_member_change:approve-profile api_member_change:approve-switch-off", never(APPROVAL), "approve_roles"),
    _e("member.tokens", "Tokens and codes", "Make a token or a sign-in code.", ORGANIZATION,
       "post_member:token post_member:setup-code api_member_token post_connection_token", never(SIGN_IN), "issue_token"),
    _e("sign_in", "Sign in", "Sign in, and set your passphrase.", ORGANIZATION, "post_login post_passphrase", never(SIGN_IN), "sign_in"),
    _e("first_set_up", "Set up", "Set up a new organization.", ORGANIZATION, "post_setup", never(SET_UP), "redeem_setup_code"),
    _e("key", "The organization's key", "Hand over or put away the organization's key.", ORGANIZATION,
       "post_key_handed_over post_key_put_away", never(SIGN_IN), "hand_over_key"),
    _e("own.settings", "Your settings", "Change your own preferences.", ORGANIZATION, "post_settings", DO, "set_preferences",
       needs=(Need("theme", "choice", "how it looks", False), Need("editor", "choice", "how text is written", False)),
       may=more.may_settings, run=more.settings),
    _e("panel.pin", "Pin", "Pin a space or a view to the top of your left panel.", ORGANIZATION, "api_panel_keep post_panel_pin", DO,
       "panel_pin", needs=(Need("what", "text", "a space's name or id, or space#view:name for a view"),), may=more.may_pin, run=more.pin),
    _e("panel.unpin", "Unpin", "Take a pin down from your left panel.", ORGANIZATION, "", DO, "panel_pin",
       needs=(Need("what", "text", "what is pinned"),), may=more.may_unpin, run=more.unpin),
    _e("lesson.later", "Not now", "Put off the lesson offered to you.", ORGANIZATION, "post_lesson_not_now", DO, "nova.learn:put_offer_away",
       may=more.may_put_off, run=more.put_off),
    _e("lesson.finished", "Finish a lesson", "Say a lesson is finished.", ORGANIZATION, "post_lesson_finished", never(SAID), "nova.learn:Lesson"),
    _e("connection.ask", "Who connects", "Who may connect to a server is asked on its page.", ORGANIZATION,
       "post_connection:ask post_connection:withdraw post_connection:off", DO, "nova.mcp:ask_access", may=more.may_connections,
       run=more.connections_page),
    _e("request.answer", "Yes or no", "Say yes or no to what a chat asked.", ORGANIZATION, "post_ask:yes post_ask:no", never(APPROVAL),
       "nova.chat_asks:answer"),
    _e("connection.approve", "Approve a connection", "Approve who may connect to a server.", ORGANIZATION, "post_connection:approve",
       never(APPROVAL), "nova.mcp:approve_access"),
    _e("outbox.delivered", "Mark delivered", "Note that you delivered a message yourself.", ORGANIZATION, "post_outbox_delivered", DO,
       "outbox_delivered_by_hand", needs=(more.MESSAGE, Need("note", "text", "how it was delivered: who was reached, and when")),
       may=more.may_delivered, run=more.delivered),
    _e("outbox.drop", "Drop", "Drop a held message: it is never sent.", ORGANIZATION, "post_outbox_held:drop", REMOVE, "outbox_drop",
       needs=(more.MESSAGE,), may=more.may_drop, run=more.drop),
    _e("outbox.send", "Send", "Release a held message to be sent.", ORGANIZATION, "post_outbox_held:send", never(APPROVAL), "outbox_delivered_by_hand"),
    _e("module.add", "Add or upgrade a module", "Install, upgrade, remove or configure a module: on its page, whose address this gives.",
       ORGANIZATION,
       "post_module post_module_package post_upgrade_waiting post_module_verb:upgrade post_module_verb:remove post_module_verb:drop "
       "post_module_verb:settings post_module_verb:give-role post_module_verb:withdraw-removal post_module_verb:withdraw-settings",
       DO, "uninstall_module", needs=(Need("module", "text", "the module's id"),), may=more.may_module, run=more.module),
    _e("module.approve", "Approve a module change", "Approve a module's code, removal or settings.", ORGANIZATION,
       "post_module_verb:review-code post_module_verb:approve-removal post_module_verb:approve-settings", never(APPROVAL), "approve_module_code"),
)

BY_ID = {e.id: e for e in ENTRIES}


def title(eid: str) -> str:
    """What a page's button says for an entry: the list's title."""
    return BY_ID[eid].title
