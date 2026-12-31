"""What a person, or an agent, may do with a record in each of its states, as one table: for a test that compares an organization
before and after its record types stop listing states (#768)."""
from conftest import M
from nova import schema


def table(hub, refs, people) -> dict:
    """``{(ref, person): what}``: what the record's state is and means, and each way out of it that ``person`` is offered or told of."""
    out = {}
    for ref in refs:
        rec = hub.records.read(*ref.split("/", 1))
        rt = hub.type_for(hub.record_type(rec["resourceType"]), rec)
        st = rt.state_of(rec)
        said = (st, rt.state_label(st), rt.lifecycle["tones"].get(st), rt.is_terminal(st), rt.counts(st),
                tuple(m for m in ("in_force", "locked", "put_aside") if rt.is_marked(st, m)))
        gated = sorted((e["to"], e["label"], str(e.get("gates"))) for wf, _ in hub._walking(rt, ref)
                       for e in wf.shape["edges"] if e["from"] == st)
        for who in people:
            ways = [(x["t"]["to"], x["t"]["label"], x["t"]["by"], x["why"], tuple(x["t"].get("asks") or ()),
                     tuple(x["t"].get("requires") or ()), x["t"].get("sign"), x["t"].get("confirm"), bool(x["t"].get("comment")),
                     tuple(x["t"].get("stamp") or ()), str(x["t"].get("check")), str(x["t"].get("only_by")))
                    for x in hub.move_options(M(hub, who), rt, ref, rec)]
            out[ref, who] = (said, gated, sorted(ways, key=repr))
    return out


def stored_states(hub, refs) -> dict:
    return {ref: schema.first(hub.records.read(*ref.split("/", 1)), "status") for ref in refs}


def refused(hub, who, ref, states) -> set:
    """The states ``who`` may not write on the record by hand, tried against what decides it, writing nothing."""
    rec = hub.records.read(*ref.split("/", 1))
    rt = hub.type_for(hub.record_type(rec["resourceType"]), rec)
    return {to for to in states if to != rt.state_of(rec)
            and ((t := rt.transition(rt.state_of(rec), to)) is None
                 or hub.move_refusal(M(hub, who), rt, ref, schema.put(dict(rec), "status", to), t) is not None)}
