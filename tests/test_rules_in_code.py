"""Nova forces no rules: who may approve, whether it takes a second person, and whose own it may not be are said by workflows (#772).
What of that kind is still in Nova's code is listed here, each with why. A new one fails: say it in a workflow, or add it with its reason.

Found by reading the source: in each function of nova/ (not its pages or command line, which decide nothing), the calls of the functions
that hold a change to two people or let the owner stand in, and the sentences that refuse or ask for a second person."""
import ast
import re
from collections import Counter
from pathlib import Path

NOVA = Path(__file__).parent.parent / "nova"
SAID = re.compile(r"other than|another policy owner|second policy owner|second person|does not (also )?approve|do not approve|not approved by|"
                  r"nobody (approves|changes their own|asks to switch|is their own)|approves? (it )?alone|did not (write|review)|"
                  r"only the (person|one) who|someone else who", re.I)
CALLS = {"_owner_alone", "_alone_data", "_approval_alone", "_review_alone", "approval_refusal", "power_refusal",
         "no_second_person", "review_stands"}

FLOW = "a workflow says it: this does what its gates say, as they were kept"
WORDS = "words only: what a workflow says, told to a person or an agent"
RECORD = "stays: the record is true (whose act it was, and who wrote what it says)"
SELF = "stays: nobody decides about themselves"
ONE = "the one question for who is a second person, asked where a workflow asks for one"

KNOWN = {
    # the specifications brought in with a change are approved by who may approve the change: its sender is not a second person
    "files_in.py:approve": (2, SELF),
    # what a workflow decides
    "catalog.py:approve_retirement": (3, FLOW), "hub.py:upgrade_pack": (2, FLOW), "hub.py:install_connector": (1, FLOW),
    "hub.py:upgrade_connector": (1, FLOW), "hub.py:_require_code_review": (2, FLOW), "hub.py:_connector_unreviewed": (1, FLOW),
    "hub.py:approve_connector_settings": (1, FLOW), "hub.py:approve_module_removal": (1, FLOW), "upgrades.py:not_reviewed": (1, FLOW),
    "hub.py:approve_agent_profile": (3, FLOW), "mcp.py:approve_access": (3, FLOW), "hub.py:_approval_alone": (2, FLOW),
    "hub.py:_approvable": (1, FLOW), "policy.py:_second_person": (1, FLOW), "hub.py:_waiting_approvals": (8, FLOW),
    "setup_flow.py:_told_of": (1, FLOW), "hub.py:_review_alone": (4, FLOW),
    "hub.py:_people_waiting": (2, FLOW), "leaveout.py:leave_out_waiting": (1, FLOW),
    "hub.py:holder_approves_switch_off": (1, ONE), "hub.py:review_stands": (1, ONE),
    "hub.py:_ask_move": (1, FLOW), "moves.py:retires_now": (1, FLOW), "moves.py:retire_refusal": (2, FLOW),
    "moves.py:_ask_to_retire": (1, WORDS),
    # the owner's exception itself, which only the gate owner-alone or a row below reaches
    "hub.py:_owner_alone": (1, "stays: who the organization's owner is, asked in person"), "hub.py:_alone_data": (1, FLOW),
    "hub.py:may_approve_alone": (1, "stays: whether a page offers it"), "setup_flow.py:restore_setup_flow": (1,
        "stays: the way out where nobody can go Setup's workflow any more"),
    # what Nova's code still asks for by itself
    "hub.py:approval_refusal": (7, "a second person as the workflow kept it; their sponsor and whoever gave them a way in are that person "
                                   "(stays: the record is true), and a way in to one's own account (stays)"),
    "moves.py:power_refusal": (2, FLOW), "moves.py:approve_record": (3, FLOW), "moves.py:move_refusal": (1, FLOW),
    "specification_set.py:approve": (1, FLOW), "specification_set.py:judged": (2, FLOW),
    "moves.py:_signs_alone": (1, FLOW), "moves.py:_records_waiting": (1, FLOW),
    "hub.py:not_by_refusal": (2, "a gate of a workflow (not_by) says it"),
    "chat_asks.py:_groups_refusal": (1, SELF), "hub.py:set_roles": (1, SELF), "groups.py:_apply_group": (1, SELF), "hub.py:approve_roles": (5, SELF + ", but who holds the key"),
    "hub.py:request_switch_off": (1, SELF), "hub.py:approve_switch_off": (4, SELF), "hub.py:withdraw_switch_off": (1, SELF),
    "people.py:member_field_refusal": (2, SELF), "people.py:_check_member_write": (1, SELF),
    "hub.py:_check_writer": (1, "stays: an agent does not change what it may do itself"),
    "pull_back.py:take_back": (1, RECORD), "live.py:delete_refusal": (1, RECORD),
    "hub.py:_dependents_plan": (1, "stays: an agent's sponsor is another, switched-on person (#773)"),
    "hub.py:recover_policy_owner": (1, "stays: the server holder's way back is only for an organization that lost its second"),
    "hub.py:_keep_a_policy_owner": (1, WORDS), "setup_flow.py:setup_flow_problems": (1, WORDS),
    # words
    "actions.py:check_definition": (1, WORDS), "approval_rules.py:listed": (3, WORDS), "approval_rules.py:reviewed": (1, WORDS),
    "catalog.py:check_together": (1, WORDS), "catalog.py:retire": (1, WORDS), "hub.py:APPROVAL_SOURCE": (1, WORDS),
    "hub.py:approve_module_code": (2, FLOW), "hub.py:uninstall_module": (1, WORDS), "hub.py:member_admin_warning": (1, WORDS),
    "hub.py:_check_profile": (1, WORDS), "hub.py:propose_agent_profile": (1, WORDS), "leaveout.py:propose_leave_out": (1, WORDS),
    "mcp_setup.py:tools": (1, WORDS), "mcp_setup.py:_proposed": (2, WORDS), "mcp_setup.py:_propose_together": (2, WORDS),
    "models.py:backend": (1, WORDS), "setup_flow.py:second": (1, WORDS), "setup_flow.py:another": (1, WORDS),
    "setup_flow.py:_moves": (1, WORDS), "setup_flow.py:_always_kept": (1, WORDS), "setup_flow.py:gate_words": (1, WORDS), "setup_flow.py:changes": (3, WORDS), "setup_flow.py:who_approves_words": (1, WORDS),
    "setup_space.py:RULE": (1, WORDS), "definition_records.py:definition_record_refusal": (1, WORDS), "drawings.py:type_source": (1, WORDS),
    "engine.py:start": (1, WORDS), "gates.py:_may_what": (1, WORDS),
}


def found(source: str) -> Counter:
    """The function (or the module's name) of each call and each sentence, with how many."""
    tree, out = ast.parse(source), Counter()
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and isinstance(n.body[0] if n.body else None, ast.Expr)}

    def walk(node, where):
        for c in ast.iter_child_nodes(node):
            at = where
            if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)):
                at = c.name
            elif isinstance(c, ast.Assign) and not where and isinstance(c.targets[0], ast.Name):
                at = c.targets[0].id
            if isinstance(c, ast.Call) and getattr(c.func, "attr", getattr(c.func, "id", "")) in CALLS:
                out[at] += 1
            elif isinstance(c, ast.Constant) and isinstance(c.value, str) and id(c) not in docs and SAID.search(c.value):
                out[at] += 1
            walk(c, at)
    walk(tree, "")
    return out


def test_no_rule_about_a_second_person_is_in_the_code_without_its_reason():
    got = {f"{f.relative_to(NOVA).as_posix()}:{where}": n
           for f in sorted(NOVA.rglob("*.py")) if f.name not in ("cli.py", "contract.py") and f.parent.name != "web"
           for where, n in found(f.read_text(encoding="utf-8")).items()}
    assert got == {k: n for k, (n, _) in KNOWN.items()}


def test_a_new_one_is_found():
    assert found('def approve(a, b):\n    if a == b:\n        raise Denied("another policy owner approves it")\n') == {"approve": 1}
    assert found('def approve(self, a, row):\n    return self.approval_refusal(a, row)\n') == {"approve": 1}
    assert not found('def read(a):\n    """Approved by a second person."""\n    return a\n')
