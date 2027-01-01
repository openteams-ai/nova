"""Several changes in one MCP call (#510): a plan a person agreed to once is saved whole, or not at all. Each change is one of
the tools the caller is shown (make, change, move, give to someone, list in a space, comment), run as it would be by itself: the same checks, the same access, a line of
its own on the track. All of them are one transaction, so one refused undoes the rest, and the answer says what was wrong
with every change that was refused, not only the first.

A record an earlier change of the call made or changed goes by ``$1``, ``$2`` (the change's number) wherever a record is asked
for, and one made or edited needs no version: nobody else can have changed it since. A deletion and a change of kind are never one of several:
each is a question of its own."""

from __future__ import annotations

from . import mcp_general, naming
from .hub import HubError, Invalid

NAME = "change_several"
BESIDE = ("assign", "add_to_space", "take_out_of_space", "comment")   # the core's own, about a record of any type: they go with a change of another
ONE_OF = ("create", "update", "move", "move_to_place", *BESIDE)  # what a change may be (``_call``)
MOST = 25  # they hold one transaction, and every other write waits for it


class NoneSaved(Invalid):
    """Changes refused: ``refused`` is ``[(number, tool, why)]``, ``why`` an exception or words."""

    def __init__(self, refused: list, of: int):
        super().__init__(f"nothing was saved: {len(refused)} of the {of} changes {'was' if len(refused) == 1 else 'were'} refused"
                         if of > 1 else "nothing was saved: the change was refused")
        more = {n: getattr(why, "more", None) or {} for n, _, why in refused}
        said = [{"change": n, "tool": name, "reason": str(why), "problems": list(getattr(why, "problems", None) or []),
                 **{k: v for k, v in more[n].items() if isinstance(v, str)}} for n, name, why in refused]
        self.problems = [f"change {s['change']} ({s['tool']}): " + ("; ".join(s["problems"]) or s["reason"]) for s in said]
        self.more = {"changes": said}
        for n in more:  # what each asks (which of two people, who does the next work), with the change it is about
            for k, rows in more[n].items():
                if isinstance(rows, list):
                    self.more.setdefault(k, []).extend({"change": n, **r} for r in rows)
        kinds = {getattr(why, "kind", None) for _, _, why in refused}
        self.kind = kinds.pop() if len(kinds) == 1 else None  # all of them ask which: so does the answer
        self.on_track = {"changes": [{k: s[k] for k in ("change", "tool", "reason")} for s in said]}


def tool(ts: list[dict], obj) -> dict | None:
    """The tool, for a caller shown ``ts``; None where none of them makes a change it could be one of several of."""
    each = [t for t in ts if t["_call"][0] in ONE_OF]
    if all(t["_call"][0] in BESIDE for t in each):  # (none, or the core's server alone)
        return None
    named = {t["_call"][0]: t.get("_tool", t["name"]) for t in each}
    return {"name": NAME, "title": "Make several changes at once",
            "description": f"Make up to {MOST} changes as one: all of them are saved, or none. Use it whenever a person asked for "
                           f"more than one, so they confirm once. Each change is a tool of this list that makes, changes or moves "
                           f"a record (create_*, update_*, move_record{''.join(f', {named[w]}' for w in BESIDE if w in named)}), "
                           f"with its arguments. They are made in order: a move that is the caller's own to make (starting their work, finishing it) comes before the "
                           f"change that gives the record to someone else. Where a "
                           f"record is asked for, $1 is the record change 1 made or changed, $2 that of change 2; a record "
                           f"made or changed before it in the same call needs no version. A deletion is asked for by itself.",
            "inputSchema": obj({"changes": {"type": "array", "minItems": 1, "maxItems": MOST, "description": "the changes, in order",
                                            "items": obj({"tool": {"type": "string", "maxLength": 128, "description": "the tool's name"},
                                                          "arguments": {"type": "object", "description": "its arguments"}},
                                                         ["tool", "arguments"])}}, ["changes"]),
            "annotations": {"readOnlyHint": False, "destructiveHint": any(t["annotations"]["destructiveHint"] for t in each),
                            "idempotentHint": False, "openWorldHint": False, "title": "Make several changes at once"},
            "_call": ("several", None)}


def run(hub, member: dict, changes: list[dict], ts: list[dict], one) -> dict:
    """Make the changes for ``member``. ``ts``: the tools the caller is shown. ``one(tool, arguments, batch)`` runs one of them and gives what
    it answers; ``batch`` is the :class:`Batch` it reads ``$1`` and the versions from."""
    mine = {t["name"]: t for t in ts if t["_call"][0] in ONE_OF or t["_call"] == ("general", "move")}
    results: list[dict] = []
    refused: list = []

    def work():
        results.clear()
        refused.clear()
        batch = Batch(hub, member)
        for n, change in enumerate(changes, 1):
            name, args = change["tool"], change["arguments"]
            try:
                t = mine.get(name)
                if t is None:
                    raise Invalid(f"{name} is not a tool that can be one of several changes")
                batch.at = n
                if t["_call"][0] == "general":   # the move of the type it is about
                    with hub.reading_as(member):
                        t, args = mcp_general.resolve(hub, member, t, args, ts, batch)
                with hub.db:  # one block: what a refused change began is undone before the next is tried
                    out = one(t, args, batch)
                out.pop("_text", None)
                batch.did(n, out["ref"], made=t["_call"][0] == "create")
                if t["_call"][0] == "assign" and (out.get("assignee") or {}).get("id") != f"member:{member['id']}":
                    batch.given[n] = {out["ref"], out["ref"].partition("/")[2], out.get("key"), f"${n}"}
                results.append({"change": n, "tool": name, **out})
            except HubError as exc:
                if gave := t and t["_call"][0] == "move" and batch.gave(args):   # it is no longer the caller's: what to ask for instead
                    exc.problems = [f"{'; '.join(getattr(exc, 'problems', None) or []) or exc} (change {gave} gave it to someone else: a move that is "
                                    f"yours to make goes before that change)"]
                refused.append((n, name, exc))
                batch.refused.add(n)
        if refused:
            raise NoneSaved(refused, len(changes))
    try:
        hub.db.atomic(work)
    except HubError:  # its own refusal, or that of the whole transaction (a model putting a record into force)
        if refused:
            raise NoneSaved(refused, len(changes)) from None
        raise
    said = ", ".join(r.get("key") or r["ref"] for r in results)
    return {"results": results, "_text": f"{len(results)} change{'' if len(results) == 1 else 's'} saved: {said}"}


class Batch:
    """What the changes so far have made: the records ``$1`` names, and those whose version is this call's own."""

    def __init__(self, hub, member):
        self.hub, self.member, self.at = hub, member, 0
        self.refs: dict[int, str] = {}
        self.read: dict[str, set[str]] = {}  # each record changed here: the versions its caller had read of it
        self.refused: set[int] = set()
        self.given: dict[int, set] = {}      # a change that gave a record to someone else: what that record may be called
        self.on_from: dict[str, tuple] = {}  # a record given to someone here, by an edit of its own field: the version before, and after

    def named(self, n: int) -> str:
        """The record of change ``n``, or Invalid, in words."""
        if n in self.refs:
            return self.refs[n]
        if n in self.refused:
            raise Invalid(f"not tried: it is about the record of change {n}, which was refused")
        raise Invalid(f"${n} is the record of an earlier change of this call, and change {self.at} has no change {n} before it")

    def gave(self, args: dict) -> int | None:
        """The change of this call that gave the record ``args`` are about to someone else, if one did."""
        about = {v for v in args.values() if isinstance(v, str)}
        about |= {r for k, r in self.refs.items() if f"${k}" in about}
        return next((n for n, names in self.given.items() if names & about), None)

    def did(self, n: int, ref: str, *, made: bool) -> None:
        self.refs[n] = ref
        if made:  # nobody else has it yet: whatever version it is at is this call's
            self.read[ref] = set()

    def moved_on(self, ref: str, before, now) -> None:
        """A change that takes no version wrote one (``assign_record``, on a type that says who has a record in a field): what its caller had
        read of the record is what it was before."""
        if before != now and ref not in self.read:
            self.on_from[ref] = (self.on_from.get(ref, (str(before),))[0], str(now))

    def version(self, ref: str, given: str | None) -> str | None:
        """The version a change to ``ref`` is made to: the one given or, for a record made or changed earlier in this call from
        that same version (or given none), the one it is at now."""
        if ref not in self.read:
            self.read[ref] = {given}
            before, now = self.on_from.get(ref, (None, None))
            return now if given is not None and given == before else given
        if given is None or given in self.read[ref] or not self.read[ref]:
            rec = naming.told(self.hub, self.member, ref)  # none for one they may not be told of, as for one there is not
            return str(((rec or {}).get("meta") or {}).get("versionId", ""))
        return given
