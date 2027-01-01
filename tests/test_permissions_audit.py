"""Nothing decides about a record by its type alone (#682). ``Hub.may(member, action, record)`` answers for a record; asked of a type
it only says that there is somewhere the member may do it, which is what a page asks before it offers New, never the answer about a
record that is there. Scanned by syntax, over ``nova/`` and every module's code, so a new call site fails the build until it asks
about the record, or someone has said here why a type is what it is about:

* a question about changing, moving, deleting or making records, asked of a type, is on the list below with its reason;
* a question about reading, asked of a type, is on the list too, unless the function goes on to ask about the records themselves
  (reach, redaction, the hub's own reading calls: ``GUARDS``).

An entry that no longer matches code fails too, so the list stays the list of what is left. A module whose tests are its own has its
entries in a file of its own, ``tests/test_<module>_permissions_audit.py``, held to the same."""
import ast
import importlib
from pathlib import Path

from test_reach_audit import GUARDS as REACH_GUARDS
from test_reach_audit import ROOT, _names

GUARDS = REACH_GUARDS | {"may", "those", "reached_record", "count_records", "group_records", "may_open", "records_numbers"}
OF_A_TYPE = {"may_read": "view", "_may_read": "view", "may_write": "edit", "_may_write": "edit", "may_create": "create",
             "_may_create": "create", "may_move": "move", "may_delete": "delete", "may_name_type": "view"}
ASKED_OF = {"may": 2, "listed": 2, "require_listed": 2, "require_writer": 1}   # which argument says what it is asked of
TYPE_NAMES = {"rtype", "rt", "t", "tid", "kt", "st"}

# why -> (module, function): what is asked is about the type itself
AT_LARGE: dict[str, list[tuple[str, str]]] = {
    "whether a record specification's page offers to write a specification for it: there is no such record yet": [
        ("nova/web/specification_lines.py", "written_for_it"), ("nova/web/specification_new_pages.py", "_writes"),
        ("nova/web/used_pages.py", "_to_name_it"), ("nova/web/used_pages.py", "_to_reach_it")],
    "which lines of a specification a search looks in: one about a type the searcher may read nowhere is left out, and no record is named": [
        ("nova/specifications.py", "without_unread")],
    "which types come with a specification, by name, for who may open the specification that lists them: no record is named": [
        ("nova/web/space_setup_pages.py", "_chain"), ("nova/web/space_setup_pages.py", "_types_with"), ("nova/web/space_setup_pages.py", "_no_line_yet"), ("nova/web/space_setup_pages.py", "_steps_between")],
    "which types no space holds have a line on Standard's page of screens, by name, for who may open the page: no record is named": [
        ("nova/web/specification_screens.py", "_screen_lines")],
    "which type a list is brought in as, for who reads the type somewhere: the import asks, of each row, whether they may make or change that record": [
        ("nova/mcp_files.py", "import_list")],
    "whoever approves a workflow is told, per type and field, what an action reads that an agent may not and writes where it may: no record is there "
    "yet (each record it was given and wrote is asked about again as it runs)": [("nova/agent_writes.py", "_may")],
    "whether whoever is shown a step, or an agent that would take it, is on the View list of a type its action asks for at all, to say which list "
    "they are missing from: no record is read or named": [("nova/context_actions.py", "_missing"), ("nova/hub.py", "_no_agent")],
    "whether an old list of a field lets in exactly who its groups hold, before the upgrade moves the field into the specifications: the list is "
    "asked about, and no record is": [("nova/field_schemes.py", "_same_people")],
    "which types someone can search, list, filter or name: their records are found by the hub's own search, which asks about each": [
        ("nova/query.py", "find_type"), ("nova/query.py", "types_of_any"), ("nova/query.py", "_followed"), ("nova/state_keys.py", "__init__"), ("nova/state_keys.py", "word_problems"),
        ("nova/query.py", "_of_person"), ("nova/query.py", "offered_columns"), ("nova/drawing_agent.py", "offer"), ("nova/web/screen_kind.py", "lists"),
        ("nova/query_help.py", "readable"), ("nova/query_help.py", "_holders"), ("nova/mcp_names.py", "record"),
        ("nova/sources.py", "own_types"), ("nova/setup_space.py", "setup_counts"), ("nova/setup_space.py", "who_works_here"), ("nova/listing.py", "links"), ("nova/listing.py", "save"), ("nova/hub.py", "_readable_kin"),
        ("nova/hub.py", "readable_family"), ("nova/hub.py", "_counted"), ("nova/hub.py", "_tree_host"), ("nova/owners.py", "outline"),
        ("nova/views_access.py", "seen_by"), ("nova/view_records.py", "spaces_to_edit"),
        ("nova/views_access.py", "kind"), ("nova/views_access.py", "reads"), ("nova/web/records_pages.py", "page_saved_filters"),
        ("nova/web/records_pages.py", "shortcuts"), ("nova/panel.py", "_panel_fill"), ("nova/panel.py", "panel_pinned"), ("nova/panel.py", "spaces_first"), ("nova/panel.py", "topmost_readable"), ("nova/web/records_pages.py", "_place_options"), ("nova/web/records_pages.py", "_made_unseen"),
        ("nova/web/search_pages.py", "_query_help"), ("nova/web/source_words.py", "offered"), ("nova/web/setup_make.py", "setup_sections"), ("nova/web/setup_make.py", "setup_records"),
         ("nova/web/setup_lists.py", "page_of_kind"), ("nova/web/setup_lists.py", "page_modules")],
    "which types someone can name while they write an action, a workflow or a group: definitions, and no record of them": [
        ("nova/web/action_pages.py", "_action_new_form"), ("nova/web/action_pages.py", "_type_for"),
        ("nova/web/action_pages.py", "_types_to_ask"), ("nova/web/action_pages.py", "_asked_fields"),
        ("nova/web/server.py", "_workflow_types"), ("nova/web/server.py", "_places"), ("nova/web/settings_pages.py", "_held_team"),
        ("nova/web/block_editor.py", "_asked_types"), ("nova/web/block_editor.py", "_asked_type"),
        ("nova/hub.py", "may_name_type"), ("nova/hub.py", "fields_not_named"), ("nova/web/block_editor.py", "_offered_to")],
    "the scheme of a field, of a message or of what a step was given, which is no record's: the record is asked about beside it": [
        ("nova/visibility.py", "sees"), ("nova/visibility.py", "hidden_fields"), ("nova/visibility.py", "may_field"),
        ("nova/web/action_pages.py", "_readable_fields")],
    "who keeps the privacy records, and what a directive withholds from someone: asked of the types it names": [
        ("nova/restrictions.py", "_records_them"), ("nova/restrictions.py", "reaches_withheld")],
    "the access report, and what a hand-over of types holds before and after: what someone may do, type by type": [
        ("nova/access_edit.py", "access_of_member"), ("nova/type_handover.py", "_who_may_now")],
    "an offer to make a record of a type, before anyone has said where it is kept: the write asks": [
        ("nova/web/records_pages.py", "_back_adders"), ("nova/web/records_pages.py", "owner_sections"),
        ("nova/web/records_pages.py", "_start_types"), ("nova/web/records_pages.py", "like_link"),
        ("nova/web/records_pages.py", "_outline_page"), ("nova/web/records_pages.py", "_tree_page"),
        ("nova/web/records_pages.py", "_view_add"),
        ("nova/web/records_pages.py", "page_records"), ("nova/web/records_pages.py", "page_record_new"),
        ("nova/web/records_pages.py", "may_import"), ("nova/web/server.py", "_register_form"), ("nova/web/server.py", "page_subjects"), ("nova/web/server.py", "next_steps"), ("nova/web/setup_make.py", "setup_makes"),
        ("nova/web/empty_tree.py", "_one"), ("nova/web/empty_tree.py", "_who_may"), ("nova/mcp.py", "_tools"),
        ("nova/portal.py", "asks"), ("nova/web/add_here.py", "post_add_here"), ("nova/web/panel.py", "panel_html"),
        ("nova/web/permission_pages.py", "post_permissions_new")],
    "whether someone makes records of a type anywhere, before what is given says where this one is kept: the same write asks about the place next": [
        ("nova/hub.py", "create_record")],
    "which lessons are listed first: those about what someone may make somewhere, and nothing in a lesson is real": [("nova/learn.py", "may")],
    "whether there is any space whose views someone may see, or make: each space is asked about itself (``_may_open_space``)": [
        ("nova/view_records.py", "_spaces_unread"), ("nova/view_records.py", "_may_edit_spaces")],
    "whether a specification may be written at all, for what its page offers: the change that is proposed asks about it": [
        ("nova/web/definitions_pages.py", "default_section")],
    "a file for a record, or an import of some, before anything says which: the write that names it asks": [
        ("nova/hub.py", "add_file"), ("nova/importer.py", "run"),
        ("nova/assignees.py", "_first_assignee")],
    "whether a list or a board shows its handles or its drafts at all: what one row offers is asked of its record": [
        ("nova/web/records_pages.py", "_may_write"), ("nova/web/records_pages.py", "_board_moves"),
        ("nova/web/records_pages.py", "_ranked_list"), ("nova/web/records_pages.py", "view_widget"),
        ("nova/web/records_pages.py", "_filter_pick"), ("nova/query_help.py", "choices_of"),
        ("nova/hub.py", "revising_refs"), ("nova/web/space_list_pages.py", "also_in_row"), ("nova/web/panel.py", "__init__")],
    "the exit of a workflow with no list of its own goes by the Move list of the type the workflow is about": [
        ("nova/hub.py", "may_take_exit")],
    "one of two questions: the record itself is asked about beside it (its reach, its link, the copy its reader is given)": [
        ("nova/history.py", "readable_type"), ("nova/web/server.py", "_item_home"),
        ("nova/web/calendar_pages.py", "upcoming_section")],
    "words about a record whose page is open (a version's number), or the way up from it": [
        ("nova/hub.py", "version_words"),
        ("nova/web/server.py", "_whole_path"), ("nova/web/setup_make.py", "of_setup")],
    "whether a person is shown by their record, or a gate says whom it means through one: asked of members at large, before any one": [
        ("nova/web/people_pages.py", "_shows_member_record"), ("nova/gates.py", "nobody"), ("nova/gates.py", "_named_in")],
    "the page's own name for the hub's question, which its callers are asked about": [
        ("nova/web/server.py", "_may_read")],
    "whether a field's label is said: it reads the type's definition and no record": [
        ("nova/web/server.py", "_kept_note")],
    "a type nobody may read is refused before the search and the read, and each record is then asked about": [
        ("nova/asks.py", "_reads")],
}

OF_MODULES = {f.stem[5:-len("_permissions_audit")]: importlib.import_module(f.stem).AT_LARGE
              for f in sorted(Path(__file__).parent.glob("test_*_permissions_audit.py"))}   # module -> its own entries
for _own in OF_MODULES.values():
    for _why, _keys in _own.items():
        AT_LARGE[_why] = [*AT_LARGE.get(_why, []), *_keys]


def _is_a_type(node) -> bool:
    """Whether an argument is a type and no record: by how it is written (``rtype``, ``rt.id``, ``rec["resourceType"]``,
    ``ref.split("/", 1)[0]``, a type's name)."""
    if isinstance(node, ast.Name):
        return node.id in TYPE_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr == "id"
    if isinstance(node, ast.Constant):
        return "/" not in str(node.value)
    if isinstance(node, ast.Subscript):
        key = node.slice.value if isinstance(node.slice, ast.Constant) else None
        return key == "resourceType" or key == 0
    return False


def _asks(call: ast.Call) -> str | None:
    """The action a call asks a type about, or None: it asks nothing of a type."""
    if not isinstance(call.func, ast.Attribute):
        return None
    name, args = call.func.attr, call.args
    if isinstance(call.func.value, ast.Attribute) and call.func.value.attr in ("following", "live"):
        return None   # who follows, and a comment's moves: both of a record, by its reference
    if name in OF_A_TYPE and len(args) == 2 and not any(k.arg == "at" for k in call.keywords):
        return OF_A_TYPE[name]
    if name in ASKED_OF and len(args) > ASKED_OF[name] and not any(k.arg == "at" for k in call.keywords):
        what = args[1].value if name != "require_writer" and isinstance(args[1], ast.Constant) else "edit"
        return what if _is_a_type(args[ASKED_OF[name]]) else None
    if name in ("allowed", "require_allowed") and len(args) > 2 and isinstance(args[2], ast.Tuple) \
            and args[2].elts and isinstance(args[2].elts[0], ast.Constant) and args[2].elts[0].value in ("type", "scheme"):
        return args[1].value if isinstance(args[1], ast.Constant) else "edit"
    return None


def _outermost(tree):
    """The functions of a module and the methods of its classes, each with what is written inside it."""
    for node in ast.iter_child_nodes(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node
        elif isinstance(node, (ast.ClassDef, ast.If, ast.Try)):
            yield from _outermost(node)


def _found() -> dict[tuple[str, str], tuple[int, str]]:
    out = {}
    for path in [*sorted(ROOT.rglob("*.py")), *sorted((ROOT.parent / "modules").rglob("*.py"))]:
        rel = path.relative_to(ROOT.parent).as_posix()
        if rel in ("nova/permissions.py", "nova/following.py"):   # the answer itself; and who follows a record, by its reference
            continue
        for fn in _outermost(ast.parse(path.read_text())):
            asked = [(n.lineno, a) for n in ast.walk(fn) if isinstance(n, ast.Call) for a in [_asks(n)] if a]
            writes = [x for x in asked if x[1] not in ("view", "comment")]
            if writes or asked and not _names(fn) & GUARDS:
                out[(rel, fn.name)] = (writes or asked)[0]
    return out


def test_nothing_decides_about_a_record_by_its_type_alone():
    listed = {key for keys in AT_LARGE.values() for key in keys}
    left = {key: at for key, at in _found().items() if key not in listed}
    assert left == {}, "ask Hub.may(member, action, record), or say in AT_LARGE why it is about the type:\n" + "\n".join(
        f"{mod}:{line} {fn} ({action})" for (mod, fn), (line, action) in sorted(left.items()))


def test_every_entry_still_matches_code_and_says_why():
    found = _found()
    assert [key for keys in AT_LARGE.values() for key in keys if key not in found] == [], "no longer asks a type"
    assert all(len(why) > 30 for why in AT_LARGE)
    keys = [key for keys in AT_LARGE.values() for key in keys]
    assert len(keys) == len(set(keys)), "listed twice"
    of_others = [key for mod, own in OF_MODULES.items() for keys in own.values() for key in keys if not key[0].startswith(f"modules/{mod}/")]
    assert of_others == [], "a module's own file speaks of its own code only"


def test_nothing_goes_by_the_scheme_a_type_names():
    """Which lists hold for a type is said by a permission specification (``Hub.lists_for``, ``Hub.lists_or_none``), so the scheme in its
    text is asked for nothing: ``("scheme", rt.data_class)`` where an action on it is asked about."""
    found = [f"{p.relative_to(ROOT.parent).as_posix()}:{n.lineno}" for p in [*sorted(ROOT.rglob("*.py")), *sorted((ROOT.parent / "modules").rglob("*.py"))]
             if p.name != "access_pages.py" for n in ast.walk(ast.parse(p.read_text()))   # (the Access tab, which changes that scheme's lists)
             if isinstance(n, ast.Tuple) and len(n.elts) == 2 and isinstance(n.elts[0], ast.Constant) and n.elts[0].value == "scheme"
             and isinstance(n.elts[1], ast.Attribute) and n.elts[1].attr == "data_class"]
    assert found == [], "ask of the type, (\"type\", rt.id), or Hub.may about the record:\n" + "\n".join(found)


# who asks the organization's key (nova/org_key.py), beside that file: where the lists' own answer is no, and nowhere else. (module, function): why there
KEYED = {
    ("nova/hub.py", "can"): "each question a list answers ends there",
    ("nova/hub.py", "key_takes"): "the groups that take a step's work, which a step may name itself",
    ("nova/hub.py", "takes_exit"): "the groups that take one way out of it",
    ("nova/gates.py", "_in_group"): "a gate that names groups",
    ("nova/setup_flow.py", "setup_move_refusal"): "a move of Setup's workflow that names groups",
    ("nova/setup_flow.py", "ask_refusal"): "the move that approves what is asked for, which may name groups",
    ("nova/moves.py", "move_refusal"): "a move that a group signs",
    ("nova/hub.py", "sign_record"): "a signature that a group gives",
    ("nova/web/records_pages.py", "_signs_now"): "and where a page offers it",
    ("nova/web/live_pages.py", "_read_and_sign"): "and beside a document",
    ("nova/hub.py", "kind_change_refusal"): "a kind that a group changes",
    ("nova/hub.py", "change_by_refusal"): "a record that a group changes",
    ("nova/hub.py", "_one_of"): "who edits, or comments in the file, in a state: the groups its rule names",
    ("nova/engine.py", "may_reassign"): "work that a group gives to somebody else",
    ("nova/engine.py", "cancel_refusal"): "work that only the group which took it up may stop",
    ("nova/hub.py", "_owner_alone"): "approving alone, as the owner may",
    ("nova/hub.py", "set_roles"): "their own groups", ("nova/hub.py", "approve_roles"): "their own groups", ("nova/groups.py", "_apply_group"): "their own groups",
    ("nova/hub.py", "_waiting_approvals"): "what waits for them, their own groups too",
    ("nova/web/server.py", "_member_admin_forms"): "the form for their own groups",
    ("nova/web/org_key_pages.py", "org_key_reminder"): "the line that says they may put it away"}


def test_the_organization_s_key_is_asked_only_where_a_list_said_no():
    """A new rule that names groups asks ``Hub.can``, or ``Hub.key_for`` and is listed here with why; what an agent, a limit, a private space or a
    record's own people decide asks neither. And nothing asks the lists but ``Hub.is_listed``, which is what goes before the key."""
    asked, lists = {}, set()
    for p in [*sorted(ROOT.rglob("*.py")), *sorted((ROOT.parent / "modules").rglob("*.py"))]:
        mod = p.relative_to(ROOT.parent).as_posix()
        for fn in _outermost(ast.parse(p.read_text())):
            for n in ast.walk(fn):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                    if n.func.attr in ("with_key", "key_opens", "key_for", "holds_key") and mod not in ("nova/org_key.py", "nova/track.py"):
                        asked[(mod, fn.name)] = n.lineno
                    if n.func.attr == "check" and ast.unparse(n.func.value).endswith("authz"):
                        lists.add((mod, fn.name))
    assert asked.keys() == KEYED.keys(), (sorted(asked.keys() - KEYED.keys()), sorted(KEYED.keys() - asked.keys()))
    assert lists == {("nova/hub.py", "is_listed")}
