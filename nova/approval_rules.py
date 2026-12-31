"""Who approves what, and where that is said (#772): the one list of the rules about a second person, each with what it is about, the
rule in words, and which workflow says it, or that Nova's own code does. Setup shows it (``setup_contents``).

It tells of rules, never of who is in a group or what a record holds."""
from __future__ import annotations

from .setup_flow import AGENTS, ALONE_WORDS, IN_FORCE, MODULES, OUTSIDE, PEOPLE, RULES, RETIRED, SECOND_WORDS, Flow, rule

NOVA = None   # said by Nova's own code, by no workflow


def listed(hub) -> list[tuple[str, str, Flow | None]]:
    """Each rule as ``(what it is about, the rule in words, the workflow that says it or NOVA)``, as each reads in force."""
    two = "Approved by a policy owner other than the one who asked"
    alone = " The organization's owner may approve alone what they asked for, with a reason that is kept."
    flow, people, agents, outside, rules, modules = hub.setup_flow(), *(hub.ask_flow(f) for f in (PEOPLE, AGENTS, OUTSIDE, RULES, MODULES))

    def asked(f, but: str = "", own: str = "") -> str:
        """Of a workflow of what is asked for. ``but``: who doesn't approve it besides; ``own``: what else the owner approves alone."""
        move = f.moves[0]
        second, may = rule(move)
        said = f"{two}{but}." if second else f"Approved by a policy owner, also the one who asked{but}."
        said += alone.replace(", with a reason", f"{own}, with a reason") if may else ""
        return said + (f" Whoever approves it is in {hub.role_name(move['groups'])}." if move["groups"] else "")

    def reviewed() -> str:
        """Of code that is reviewed and then put into force."""
        move = modules.moves[0]
        second, may = rule(move)
        said = ("Reviewed by a policy owner other than the one who puts it into force." if second else
                "Reviewed and put into force by a policy owner, who may be the same one.")
        said += " The organization's owner may do both, with a reason that is kept." if may else ""
        return said + (f" Whoever does either is in {hub.role_name(move['groups'])}." if move["groups"] else "")
    return [
        ("A change of a definition", "Approved and signed by a policy owner" + _who([rule(m) for m in flow.moves if m["to"] == IN_FORCE]), flow),
        ("Taking a definition out of use", "Approved by a policy owner" + _who([rule(m) for m in flow.moves if m["to"] == RETIRED]), flow),
        ("Adding an agent or a service", "Its sponsor is a person in Agent sponsors, who may be the one who adds it.", NOVA),
        ("What an agent may do", asked(agents), agents),
        ("Giving someone a group that approves or manages", asked(people, ", and who it isn't for"), people),
        ("Switching someone off", asked(people, ", and who it isn't about"), people),
        ("A way in for a member who owns policy or manages members", asked(people, ", and who it isn't for", ", or a way in of their own"), people),
        ("Connecting to an outside service", asked(outside), outside),
        ("Models off the premises and internet access", asked(outside), outside),
        ("Access lists and settings", asked(rules), rules),
        ("Permission specifications of a space", asked(rules), rules),
        ("Installing or upgrading a module, an overlay or a connector", reviewed(), modules),
        ("Removing a module", asked(modules), modules),
        ("Changing where a connector reaches", asked(modules), modules),
        ("A definition that an upgrade proposes beside a changed one",
         "Approved and signed by a policy owner" + _who([rule(m) for m in flow.moves if m["to"] == IN_FORCE]), flow),
        ("A specification, or the code of a drawing, into force",
         "Signed by a policy owner" + _who([rule(m) for m in flow.moves if m["to"] == IN_FORCE]), flow),
        ("What is about oneself", "A switch-off is not approved by the member it is about. A group for oneself is approved only by whoever "
         "holds the organization's key, and a way in to one's own account only by the organization's owner, each alone with a reason.", NOVA),
    ]


def _who(rules: list[tuple[bool, bool]]) -> str:
    """The end of the sentence about who approves a definition, from the moves of the workflow in force that do."""
    two = [alone for second, alone in rules if second]
    if not two:
        return ", also the one who asked for it."
    said = f", {SECOND_WORDS}" + (f", {ALONE_WORDS}" if all(two) else "") + "."
    return said if len(two) == len(rules) else f"{said[:-1]} (on some of its moves)."
