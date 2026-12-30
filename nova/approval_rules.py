"""Who approves what, and where that is said (#772): the one list of the rules about a second person, each with what it is about, the
rule in words, and which workflow says it, or that Nova's own code does. Setup shows it (``setup_contents``).

It tells of rules, never of who is in a group or what a record holds."""
from __future__ import annotations

NOVA = ""   # said by Nova's own code, by no workflow


def listed() -> list[tuple[str, str, str]]:
    """Each rule as ``(what it is about, the rule in words, the workflow that says it or NOVA)``."""
    two = "Approved by a policy owner other than the one who asked"
    alone = " The organization's owner may approve alone what they asked for, with a reason that is kept."
    return [
        ("A change of a definition", "Approved by a policy owner who isn't whoever proposed it, or by the organization's owner alone, "
         "with a reason that is kept. Setup's workflow may ask for more.", NOVA),
        ("Taking a definition out of use", two + "." + alone, NOVA),
        ("Adding an agent or a service", "Its sponsor is a person in Agent sponsors, who may be the one who adds it.", NOVA),
        ("What an agent may do", two + " it." + alone, NOVA),
        ("Giving someone a group that approves or manages", two + ", and who it isn't for." + alone, NOVA),
        ("Switching someone off", two + ", and who it isn't about." + alone, NOVA),
        ("Connecting to an outside service", two + "." + alone, NOVA),
        ("Access lists, settings, models and internet access", two + "." + alone, NOVA),
        ("Installing or upgrading a module, an overlay or a connector", "Reviewed by a policy owner other than the one who puts it "
         "into force." + " The organization's owner may do both, with a reason that is kept.", NOVA),
        ("Removing a module", two + "." + alone, NOVA),
    ]
