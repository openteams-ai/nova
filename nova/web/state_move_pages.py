"""On the page of a change of a workflow: the records that are there, state by state, and where they go (``nova/state_moves.py``).

Only records the reader may open are counted. Where there are others it says so, with no number."""
from __future__ import annotations

import html

from .. import approved, schema, state_moves, specifications

e = html.escape
NOTHING = "Say first what happens to the records that are there."


def _count(seen: int, others: bool) -> str:
    if not seen:
        return "Some you may not open" if others else "None"
    return f"{schema.counted(seen, 'record')}{', and some you may not open' if others else ''}"


class StateMovePages:
    """Mixed into the web App."""

    def records_there_routes(self, R) -> None:
        R("POST", r"/workflows/(?P<wid>[\w-]+)/(?P<ver>\d+)/records", self.post_version_records)
        R("POST", r"/records/(?P<tid>WorkflowSpecification|RecordSpecification|SpaceSpecification)/(?P<rid>[\w-]+)/records-there", self.post_line_records)

    # ------------------------------------------------------------------ a new version of a workflow
    def _version_groups(self, row: dict) -> list:
        return state_moves.of_version(self.hub, row["workflow_id"], self.hub.workflow_of(row)[0])

    def version_records(self, me: dict, row: dict) -> str:
        """Of a proposed workflow version: "" where no record is there."""
        said = row.get(state_moves.MOVES)
        try:
            groups = self._version_groups(row)
        except Exception:  # noqa: BLE001 - a proposal today's rules no longer pass says what is wrong with it elsewhere
            return ""
        if not groups:
            return ""
        mapping = (said or {}).get("map") or {}
        return self._records_there(me, groups, None if said is None else said["move"], mapping, lambda g: g.state, lambda g: g.state,
                                   f"/workflows/{e(row['workflow_id'])}/{row['version']}/records" if state_moves.may_say(self.hub, me, row) else "")

    def records_asked(self, kind: str, row: dict) -> tuple[str, str]:
        """For the form that approves ``row``, with what is approved together with it: why it cannot be approved yet ("" where
        it can), and what the form carries of what was read."""
        rows = self.hub.rows_together(row["together"]) if row.get("together") else [(kind, row)]
        flows = [r for k, r in rows if k == "workflow"]
        name = (lambda r: f"_records:{r['workflow_id']}") if row.get("together") else (lambda r: "_records")
        hidden = "".join(f'<input type="hidden" name="{e(name(r))}" value="{state_moves.seen_of(r)}">' for r in flows)
        return next((why for r in flows if (why := self._records_stop(r))), ""), hidden

    def moved_words(self, me: dict, ev: dict) -> str:
        """The event of a record moved as a workflow changed, in words for ``me``."""
        hub, data = self.hub, ev["data"]
        tid, change = str(ev.get("subject") or "").partition("/")[0], data.get("change") or {}

        def flow(wid):
            if self._shut_definition(me, "workflow", wid):
                return "a workflow you may not open"
            wf = hub._active_workflow(wid)
            return e(wf.title if wf is not None else wid)

        def at(wid, state):
            said = "a state of it" if self._shut_definition(me, "workflow", wid) else e(state_moves.state_words(hub, tid, wid, state))
            return f"{said}, in {flow(wid)}"
        ref = change.get("specification")
        of = flow(change.get("workflow")) if not ref else \
            specifications.called(hub, ref) if self._record_closed(me, ref) else self.record_link(ref)
        lines = [("Change", f"version {e(str(change.get('version')))} of {of}"),
                 ("From", at(data.get("from_workflow"), data.get("from_state"))),
                 ("To", at(data.get("to_workflow"), data.get("to_state"))), ("Approved by", self.who(data.get("approved_by")))]
        return f'<ul class="plain ev-lines">{"".join(f"<li><span class=muted>{k}:</span> {v}</li>" for k, v in lines)}</ul>'

    def _records_stop(self, row: dict) -> str:
        """Why the version cannot be approved yet for what it does not say of the records, or ""."""
        if not row.get("asks_records") or row.get(state_moves.MOVES) is not None:
            return ""
        try:
            return f'<p class="muted">{NOTHING}</p>' if self._version_groups(row) else ""
        except Exception:  # noqa: BLE001
            return ""

    def post_version_records(self, req, wid, ver):
        f = self.form(req)
        picked = {k[3:]: v for k, v in f.items() if k.startswith("to:") and v}
        state_moves.say_for_version(self.hub, req["me"], wid, int(ver), self._chosen(f), picked)
        raise self._redirect(f"/workflows/{wid}#records-there")

    @staticmethod
    def _chosen(f: dict) -> bool:
        from ..hub import Invalid
        if f.get("records") not in ("move", "leave"):
            raise Invalid("say whether to move the records or to leave them")
        return f["records"] == "move"

    # ------------------------------------------------------------------ a line of a specification
    def line_records(self, me: dict, ref: str, rec: dict) -> str:
        """Of a specification that says workflows, or names one that does, and is not in force as it stands: "" where no record is there."""
        groups = state_moves.of_specification(self.hub, ref, rec)
        if not groups:
            return ""
        said = state_moves.choice_of_rows(rec.get(state_moves.MOVES))
        editable = rec.get(approved.STATUS) == approved.DRAFT and self.hub.listed(me, "edit", rec)
        return self._records_there(me, groups, None if said is None else said["move"], (said or {}).get("map") or {},
                                   lambda g: (g.type, g.key), lambda g: f"{g.type}|{g.key}",
                                   f"/records/{e(ref)}/records-there" if editable else "")

    def post_line_records(self, req, tid, rid):
        hub, me, f, ref = self.hub, req["me"], self.form(req), f"{tid}/{rid}"
        move = self._chosen(f)
        rec = hub.read_record(me, ref)
        picked = {tuple(k[3:].split("|", 1)): v for k, v in f.items() if k.startswith("to:") and "|" in k and v}
        groups = state_moves.of_specification(hub, ref, rec)
        if move:
            state_moves.refuse_unmapped(hub, me, groups, picked, lambda g: (g.type, g.key))
        hub.update_record(me, ref, {state_moves.MOVES: state_moves.rows_of_choice(groups, move, picked)})
        raise self._redirect(f"/records/{ref}#records-there")

    # ------------------------------------------------------------------ the section
    def _records_there(self, me: dict, groups: list, move: bool | None, mapping: dict, key, name, post: str) -> str:
        """``move``: what is said (None: nothing yet). ``post``: where the reader says it, or "" for one who only reads it."""
        hub, rows = self.hub, {}
        for g in groups:
            rows.setdefault(key(g), []).append(g)
        out, comes, leaves = [], [0, False], [0, False]
        for k, same in rows.items():
            g, seen, others = same[0], 0, False
            to = mapping.get(k) if move else None
            for x in same:
                n, more = state_moves.counts(hub, me, x)
                seen, others = seen + n, others or more
                if to:
                    for total, does in zip((comes, leaves), state_moves.effects(x, to)):
                        if does:
                            total[0], total[1] = total[0] + n, total[1] or more
            kinds = ", ".join(dict.fromkeys(x.was.plural for x in same))
            wf, shut = hub._active_workflow(g.wid), self._shut_definition(me, "workflow", g.wid)
            was = "A state of it" if shut else g.was.state_label(g.state)
            of = "a workflow you may not open" if shut else wf.title if wf else g.wid
            then = dict.fromkeys(s for x in same for s in x.then.states())
            words = {s: next(x.then.state_label(s) for x in same if s in x.then.states()) for s in then}
            head = (f'<span class="mv-from"><b>{e(was)}</b><small>{e(kinds)}, {e(of)}</small></span>'
                    f'<span class="mv-n">{e(_count(seen, others))}</span>')
            if post:
                same_name = g.state if g.state in words else None
                order = ([same_name] if same_name else []) + [s for s in words if s != same_name]
                opts = '<option value="">Choose…</option>' + "".join(
                    f'<option value="{e(s)}"{" selected" if mapping.get(k) == s else ""}>{e(words[s])}{" (same name)" if s == same_name else ""}</option>'
                    for s in order)
                where = (f'<label class="mv-to"><span>Goes to<span class="visually-hidden">, from {e(was)}</span></span>'
                         f'<select name="to:{e(name(g))}">{opts}</select></label>')
            else:
                where = f'<span class="mv-to">{"Goes to <b>" + e(words.get(to, "a state it has not")) + "</b>" if to else "Stays as it is"}</span>'
            out.append(f'<li class="mv-row">{head}{where}</li>')
        rows_html = f'<ul class="mv-rows">{"".join(out)}</ul>'
        tail = ""
        if move:
            tail = ('<dl class="mv-effects">'
                    f'<dt>Come into force without an approval of their own</dt><dd>{e(_count(*comes))}</dd>'
                    f'<dt>Leave a locked state without an approval of their own</dt><dd>{e(_count(*leaves))}</dd></dl>')
        head = '<section class="section mv" id="records-there"><h3>Records that are there</h3>'
        if not post:
            said = NOTHING if move is None else "They are moved when this is approved." if move else "They are left on the workflow they follow."
            return f"{head}<p>{said}</p>{rows_html}{tail}</section>"
        radio = lambda v, on, words, more: (f'<label class="mv-choice"><input type="radio" name="records" value="{v}" required{" checked" if on else ""}>'  # noqa: E731
                                            f'<span><b>{words}</b><small>{more}</small></span></label>')
        return (f'{head}<p>Say what happens to them. It counts once this is approved.</p><form method="post" action="{post}">'
                f'{radio("move", move is True, "Move them", "Each goes where its state is mapped to, with an entry in its history.")}'
                f'{radio("leave", move is False, "Leave them as they are", "They stay on what they follow.")}'
                f'{rows_html}<button class="secondary">Save what happens to the records</button></form>{tail}</section>')
