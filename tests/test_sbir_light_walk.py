"""Outside a request the types are walked without their moves and lists (``_types_by_name``): what a workflow says of a type, and what
a field says of its records, is the same there as in a request (#783)."""
from test_sbir import collabora, firm, pytestmark  # noqa: F401

SAID = ("workflow", "made_by", "instead_of", "says_instead_of", "change_kind_by", "pattern_field", "assignee", "due", "abstract", "subject")


def said(rt, k):
    got = getattr(rt, k)
    return got and {x: got.get(x) for x in ("id", "when", "again")} if k == "workflow" else got


def test_both_walks_of_the_types_say_the_same_of_every_type(firm):
    firm.sync_modules()
    light = firm._types_by_name()
    assert getattr(firm.__dict__.get("_once"), "rows", None) is None   # (no request: the light walk)
    with firm.definitions_read_once():
        full, kept = firm.record_types(), firm.kept_in_spaces()
    apart = {f"{t}.{k}": (said(light[t], k), said(full[t], k)) for t in full for k in SAID
             if said(light[t], k) != said(full[t], k)}
    assert (sorted(light), apart) == (sorted(full), {})
    firm._defs_reset()
    assert firm.kept_in_spaces() == kept and "SbirPackage" not in kept
