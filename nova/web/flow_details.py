"""What a click on a workflow's graph says: the details of each state, each way out and where a record enters.

The page of a workflow draws its states and edges (``assets.py``, the graph), and each box and arrow opens a panel
beside it. This file builds what the panel says, on the server, from the workflow as it is compiled
(``nova/states.py``): a state's work and who does it, an edge's automations in order, and how the workflow starts.
Everything is words a person reads (the page's own helpers say the times, schedules and conditions), with the raw id
of an action or a step small beside them, for whoever must find it in the text.

It puts nothing on the page a member may not already see there. Any signed-in member may open a workflow's page and
it already carries the workflow's whole text (the graph is drawn from it), so what is said of the text is no more.
What is said of the hub's agents (their name, model, thinking level, highest risk) is what the Team pages say to any
member. No record is read, and no member's data: only definitions.

``FlowDetails.flow_details(wf)`` returns ``{"start": panel, "states": {id: panel}, "edges": {id: panel}}``. A panel
is ``{"kind", "title", "sub", "chips": [str], "sections": [{"h", "items": [item]}]}`` and an item ``{"t", "k", "s",
"tag", "pick", "id", "more"}``: its words, a label for them, small words under them, a tag, the panel it opens when
clicked (``state:<id>``, ``edge:<id>``), the id of the work or automation it is (a click on that one in the graph
marks it) and a longer text folded under it. The page's script draws these with ``textContent`` only: nothing here is
ever markup.
"""

from __future__ import annotations

import json

import re

from .. import actions
from .. import person_paths
from .. import workflows as wfmod
from ..schema import a_an
from ..states import ON, moved_first, ways

PLACEHOLDER = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
EMPTY = ([], {}, "", None)


CONTENTS_SAID = {"open": "It can be changed", "locked": "Nobody changes it", "frozen": "It is frozen as it is",
                 "let_go": "It is let go: each follows its own way again"}
CONTENTS_GO_ON_SAID = "follows its own workflows meanwhile"
SIGNATURES_SAID = "Signatures given here"
# what an edge says beside its move, in words: the workflow's page and the editor's popup
OUT_OF_USE_SAID = "A record that takes this way is out of use"
ESCALATION_SAID = "The organization's escalation group may take it too"
WRITES_SAID = "Nova fills in fields as the move is made"
DROPS_SAID = "drops the revision: the record is {} again"


def _lower(text: str) -> str:
    """A label in the middle of a sentence: "Lead auditor" as "lead auditor", "PDF copy" as written."""
    two = (text or "").split()
    return text if not text or text[:2].isupper() or len(two) > 1 and two[1][:1].isupper() else text[:1].lower() + text[1:]


def _sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:] if text else text


def _list(items: list[str]) -> str:
    items = [str(i) for i in items if i]
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


class FlowDetails:
    """A mixin of the web app: ``self.hub`` and its helpers (``human``, ``_role_name``, ``member_name``)."""

    # ------------------------------------------------------------------------------------------ the whole workflow
    def flow_details(self, wf) -> dict:
        shape = getattr(wf, "shape", None) or {}
        if not shape:
            return {"start": None, "states": {}, "edges": {}}
        ctx = _Ctx(self, wf)
        into: dict = {}
        for e in [shape["start"], *ways(shape)]:
            for to in e.get("lands") or ([e["to"]] if e.get("to") else []):
                into.setdefault(to, []).append(e)
        out = {"start": self._start_panel(ctx, shape["start"]), "states": {}, "edges": {}}
        for st in shape["states"]:
            out["states"][st["id"]] = self._state_panel(ctx, st, into.get(st["id"], []))
        for e in ways(shape):
            out["edges"][e["id"]] = self._edge_panel(ctx, e)
        return out

    # ------------------------------------------------------------------------------------------ a state
    def _state_panel(self, ctx, st: dict, coming: list) -> dict:
        wf = ctx.wf
        works = [wf.step(w) for w in st["work"]]
        chips = [ctx.tone_words(st.get("tone"))] if st.get("tone") else []
        if st.get("within"):
            chips.append(f"in {ctx.state_name(st['within'])}")
        if st.get("phase"):
            chips.append(f"in {st['phase']}")
        if st.get("automated"):
            chips.append("automated")
        finished = st["id"] in self.hub.finished_in(wf)
        if finished:
            chips.append("the work is finished here")
        sections = [{"h": "What it is for", "items": [{"t": st.get("help") or self._state_purpose(ctx, st, works)}]}]
        if not works:
            sections.append({"h": "Who does the work", "items": [{"t": "No one: the work is finished here." if finished
                                                                   else "No one: the record waits here."}]})
        for w in works:
            sections.append(self._work_section(ctx, st, w))
        held = [{"k": "What is kept in it", "t": CONTENTS_SAID[st["contents"]] + (
            f", and {CONTENTS_GO_ON_SAID}" if st.get("contents_go_on") else "")}] if st.get("contents") else []
        if "signatures" in st:
            held.append({"k": SIGNATURES_SAID, "t": _list([f"“{m}”" for m in st["signatures"]]) or "None."})
        if held:
            sections.append({"h": "While it is here", "items": held})
        leads = [{"t": e["label"], "s": f"pulls it back to {ctx.state_name(e['to'])}", "pick": f"edge:{e['id']}", "tag": ""}
                 for e in wf.shape.get("pull_backs") or [] if e["from"] == st["id"]]
        leads += [{"t": e["label"], "s": f"to {ctx.state_name(e['to'])}: {ON[e['on']].lower() + ', ' if e.get('on') else ''}Nova makes this move", "pick": f"edge:{e['id']}", "tag": "auto"}
                  for e in wf.shape.get("automation_edges") or [] if e["from"] == st["id"]]
        leads += [{"t": e["label"], "s": DROPS_SAID.format(ctx.state_name(e["to"])), "tag": ""}
                  for e in wf.shape.get("drop_edges") or [] if e["from"] == st["id"]]
        for eid in st["out"]:
            e = ctx.edge(eid)
            leads.append({"t": e["label"], "s": f"to {ctx.state_name(e['to'])}" + self._edge_how(ctx, st, e),
                         "pick": f"edge:{eid}", "tag": "auto" if st.get("automated") else ""})
        if leads:
            sections.append({"h": "Ways out", "items": leads})
        else:
            sections.append({"h": "Ways out", "items": [{"t": "None."}]})
        sections.append({"h": "How it is reached", "items": [
            {"t": e["label"], "s": ("where a record enters" if e["id"] == "start" else f"from {ctx.state_name(e['from'])}"),
             "pick": "start" if e["id"] == "start" else f"edge:{e['id']}"} for e in coming]
            or [{"t": "No way leads here."}]})
        return {"kind": "state", "title": ctx.state_name(st["id"]), "sub": st["id"], "chips": chips, "sections": sections,
                "agents": {w.id: [a["name"] for a in ctx.agents(w)] for w in works if ctx.agents(w)}}

    def _state_purpose(self, ctx, st: dict, works: list) -> str:
        if st.get("automated"):
            return ("Nothing waits for a person here: the work is done automatically, and the record leaves by "
                    "the first way out whose condition holds.")
        if not works:
            return "The work on the record is finished here." if st["id"] in self.hub.finished_in(ctx.wf) else "The record waits here."
        if st.get("in_order"):
            return "The work below is done one piece after the other, in this order. The record leaves once the last is done."
        who = _list(sorted({self._role_name(w.role) for w in works if w.role}))
        return (f"The record waits here for {who} to do the work below." if who
                else "The record waits here for the work below to be done.")

    def _edge_how(self, ctx, st: dict, e: dict) -> str:
        if st.get("automated"):
            return "; taken automatically" + (f" when {self._cond(ctx, e['when'], None)[5:]}" if e.get("when") else
                                               ", otherwise")
        return ""

    # ------------------------------------------------------------------------------------------ the work in a state
    def _work_section(self, ctx, st: dict, w) -> dict:
        wf, hub = ctx.wf, self.hub
        from . import server as srv
        kind = {"task": "a task", "gate": "a decision that is signed", "automation": "done automatically",
                "wait": "a wait"}.get(w.kind, w.kind)
        items = [{"k": "Kind", "t": _sentence(kind)}]
        if w.kind in ("task", "gate"):
            items += self._who_items(ctx, w)
        elif w.kind == "automation":
            items.append({"k": "What it does", "t": self._do_sentence(ctx, _as_do(w)), "s": self._action_id(_as_do(w))})
        elif w.kind == "wait":
            if w.role:
                items.append({"k": "Told", "t": f"{self._role_name(w.role)} is told what it waits for"})
        if w.when:
            items.append({"k": "Only when", "t": self._cond(ctx, w.when, w)[5:]})
        if w.kind == "wait":
            items += self._wait_items(ctx, w)
        for q in self._time_items(ctx, w):
            items.append(q)
        if w.kind == "gate":
            items += self._gate_items(ctx, st, w)
        inputs = self._input_items(ctx, w)
        if inputs:
            items.append({"k": "Gets", "t": "; ".join(inputs)})
        if w.fields:
            items.append({"k": "Asks for", "t": _list([f"{f.get('label') or self.human(f['name'])}"
                                                         + (" (required)" if f.get("required") else "") for f in w.fields])})
        if w.screen:
            items.append({"k": "Fills in", "t": self._screen_said(ctx, w.screen)})
        for r in w.requires_links:
            items.append({"k": "Needs", "t": f"At least {r['min']} {r['rel']} link" + ("" if r["min"] == 1 else "s")
                                              + (f" from {r['from']}" if r.get("from") else "") + " before it is done"})
        save = (st.get("saves") or {}).get(w.id)
        if w.subtasks:
            items.append({"k": "Done as sub-tasks", "t": "One after the other, until nothing is left. The record stays in this state meanwhile.",
                          "s": f"listed by: {w.subtasks[9:]}"})
        if save:
            saved = self._automation_item(ctx, None, save, 1)
            items.append({**saved, "k": f"{'After each' if w.subtasks else 'Then'}: {saved['k'].split('. ', 1)[1]}"})
        if w.not_by:
            items.append({"k": "Not by", "t": _list([self._not_by(ctx, n) for n in w.not_by])})
        if w.internet:
            items.append({"k": "May read the web", "t": _list(w.internet), **(
                {"s": "While this server's internet access is off, an agent does it without the web, and says so."}
                if w.internet_optional else {})})
        if w.instructions:
            items.append({"t": "What it is told to do" if w.kind in ("task", "gate") else "About it",
                          "more": w.instructions.strip()})
        title = w.title or self.human(w.id)
        for a in ctx.agents(w):
            items += self._agent_items(ctx, w, a)
        if w.skill and not ctx.agents(w) and w.kind in ("task", "gate"):
            skill = ctx.skill_title(w.skill)
            items.append({"k": "Agent", "t": f"No agent can take it now. Its skill is {skill}; an active agent in the "
                                             f"group that has that skill and may take its risk ({w.risk}) would."})
        return {"h": f"{title}", "id": w.id, "items": items}

    def _who_items(self, ctx, w) -> list:
        hub = self.hub
        out = []
        role = self._role_name(w.role) if w.role else ""
        if w.persons_only or (w.kind == "gate" and w.signer == "person"):
            out.append({"k": "Done by", "t": (f"A person in {role}" if role else "A person")
                                              + (": an agent never does it" if w.persons_only or w.signer == "person" else "")})
        elif role:
            out.append({"k": "Done by", "t": f"A person or an agent that holds {role}"})
        else:
            out.append({"k": "Done by", "t": "A named person" + (", on its page or from their own chat" if w.from_their_chat else "")})
        if w.assign_to:
            who = ctx.say(w.assign_to)
            out.append({"k": "Offered first to", "t": _sentence(who) + (" (anyone with the group may take it if they cannot)"
                                                                       if role else "")})
        elif role:
            out.append({"k": "Given to", "t": "A person picked in the dialog that moves the record here; the group only "
                                              "limits who may be picked"})
        if w.people_role:
            out.append({"k": "If an agent gives it back", "t": f"It goes to {self._role_name(w.people_role)}"})
        if role:
            holders = [m["name"] for m in hub.active_holders(w.role)]
            if holders:
                out.append({"k": "People in the group", "t": _list(holders[:8]) + (f" and {len(holders) - 8} more" if len(holders) > 8 else "")})
        return out

    def _wait_items(self, ctx, w) -> list:
        out = []
        if w.until:
            out.append({"k": "Waits until", "t": self._cond(ctx, w.until, w)[5:]})
        if w.for_each:
            out.append({"k": "For each", "t": ctx.each_words(w.for_each)})
        return out

    def _time_items(self, ctx, w) -> list:
        from . import server as srv
        out = []
        if w.wait_for:
            out.append({"k": "Waits", "t": srv.duration_text(w.wait_for)})
        if w.at:
            out.append({"k": "Waits until", "t": wfmod.due_words(w.at, ctx.labels)})
        if w.timeout:
            out.append({"k": "Gives up after", "t": srv.duration_text(w.timeout)})
        if w.due:
            out.append({"k": "Due", "t": wfmod.due_words(w.due, ctx.labels)})
            who = w.escalate_to or self.hub.organization.get("escalation_role")
            if who:
                out.append({"k": "If it is late", "t": f"{self._role_name(who)} is told"})
        if getattr(w, "priority", None) == "urgent":
            out.append({"k": "Priority", "t": "Urgent: it goes to the top of every queue"})
        return out

    def _gate_items(self, ctx, st: dict, w) -> list:
        out = []
        outs = [ctx.edge(e) for e in st["out"]]
        if len(outs) > 1:
            out.append({"k": "Decides between", "t": _list([e["label"] for e in outs]),
                        "s": "each is a way out below"})
        out.append({"k": "Signed by", "t": "A person, with their passphrase"})  # a decision is never offered to an agent
        if w.meaning:
            out.append({"k": "Signing says", "t": w.meaning})
        for outcome, said in (w.meanings or {}).items():
            out.append({"k": f"Signing “{ctx.edge_label(outcome)}” says", "t": said})
        if getattr(w, "unsigned", None):  # declines: recorded with who and why, never signed
            out.append({"k": "Not signed", "t": _list([ctx.edge_label(o) for o in w.unsigned]),
                        "s": "kept in the history with who decided it and their comment"})
        return out

    def _not_by(self, ctx, name: str) -> str:
        if name == "run":
            return "whoever started the run"
        if name == "record.editors":
            return "whoever last wrote the record"
        if wfmod.not_by_people(name):
            return f"the people named in {ctx.field_words(name.removeprefix('record.').removesuffix('.editors'))}"
        try:
            return f"whoever did “{ctx.wf.step(name).title}”"
        except KeyError:
            return name

    def _input_items(self, ctx, w) -> list:
        out = []
        for c in w.context:
            if c.startswith("record:"):
                out.append(f"the {self._class_name(c[7:])} records of the subject"
                           + (" (this record only)" if w.own_record_only else ""))
            elif c == "input":
                out.append("what was entered when the work was started")
            elif c.startswith("input."):
                out.append(ctx.say("{{" + c + "}}"))
            elif c.startswith("action:"):
                out.append("what one of the organization's own actions works out for whoever does it")
            elif c.startswith("provider:"):
                out.append(f"{self.human(c[9:])}, which the organization computes")
            elif c.startswith("file:"):
                out.append(f"the file in {ctx.field_label(c[5:])}")
            else:
                out.append(ctx.say("{{" + c + "}}"))
        return out

    def _agent_items(self, ctx, w, a: dict) -> list:
        prof = a["profile"]
        small = (f"Skill: {ctx.skill_title(w.skill) if w.skill else 'none'} · Model: {prof.get('model') or 'none'} · "
                 f"Thinking: {prof.get('thinking') or 'the model default'} · Highest risk it may take: "
                 f"{prof.get('max_risk', 'low')}")
        items = [{"k": "Agent", "t": a["name"], "s": small, "tag": "AI"}]
        if a["draft"]:
            items.append({"t": f"{a['name']} reads outside words, so what it writes here is only a draft. A person "
                               f"decides on it before anything is saved, sent or started.", "tag": "draft only"})
        return items

    # ------------------------------------------------------------------------------------------ an edge
    def _edge_panel(self, ctx, e: dict) -> dict:
        wf = ctx.wf
        frm = next((s for s in wf.shape["states"] if s["id"] == e["from"]), None)
        back = e in (wf.shape.get("pull_backs") or [])
        auto = bool(frm and frm.get("automated")) and not back
        nova, on = bool(e.get("by_automation")), ON.get(e.get("on"))
        chips = ["pulls it back" if back else on.lower() if on else "Nova makes this move" if nova else "automatic" if auto else "a person's move"]
        if e.get("do"):
            n = len(e["do"])
            chips.append(f"{n} automation{'' if n == 1 else 's'}")
        sections = [{"h": "Where it goes", "items": [
            {"k": "From", "t": ctx.state_name(e["from"]), "pick": f"state:{e['from']}"},
            {"k": "To", "t": ctx.state_name(e["to"]), "pick": f"state:{e['to']}"},
            *([{"k": "Or to", "t": _list([ctx.state_name(x) for x in e["lands"] if x != e["to"]]),
                "s": "an automation may send the record there instead, or when it fails"}]
              if [x for x in e.get("lands") or [] if x != e["to"]] else [])]}]
        if e.get("help"):
            sections.insert(0, {"h": "What it is for", "items": [{"t": e["help"]}]})
        sections.append({"h": "Who takes it", "items": [{"k": "By hand", "t": "Whoever may move the record takes it up again, says why, and picks who "
                                                                              "has the work it goes back to"}] if back else
                         [{"k": "Nova", "t": f"{on}, Nova makes this move: no person or agent can"}] if on else
                         [{"k": "Nova", "t": "Nova makes this move: an automation takes it, and no person or agent can"}] if nova else
                         self._taken_items(ctx, e, frm, auto)})
        cond = []
        if e.get("when"):
            cond.append({"k": "Automatic only when" if auto else "Offered only when", "t": self._cond(ctx, e["when"], None)[5:]})
        elif auto and frm and frm["out"] and frm["out"][-1] == e["id"] and len(frm["out"]) > 1:
            cond.append({"k": "Otherwise", "t": "No other way out held, so the record leaves by this one"})
        cond += [{"k": "Gate", "t": said} for said in self.gates_on(wf, e)]
        cond += self._check_items(ctx, e)
        also = [*([{"k": "Out of use", "t": OUT_OF_USE_SAID}] if e.get("out_of_use") else []),
                *([{"k": "Escalation", "t": ESCALATION_SAID}] if e.get("escalation") else []),
                *([{"k": "Writes", "t": WRITES_SAID}] if e.get("writes") else [])]
        if also:
            sections.append({"h": "Besides", "items": also})
        if e.get("screen"):
            sections.append({"h": "What it asks", "items": [{"k": "Screen", "t": self._screen_said(ctx, e["screen"])}]})
        if cond:
            sections.append({"h": "Gates, conditions and checks" if e.get("gates") else "Conditions and checks", "items": cond})
        if not back and not nova:
            sections.append(self._automations_section(ctx, e, "On the way"))
        return {"kind": "edge", "title": e["label"], "sub": e["id"], "chips": chips, "sections": sections,
                "auto": auto, "n": len(e.get("do") or [])}

    def _screen_said(self, ctx, name: str | list) -> str:
        """A screen of the record, by its name there: its title and the fields it shows, as the workflow's own type has it. Of one chosen by
        a condition, each with when it is."""
        if isinstance(name, list):
            said = [(f"{self._cond(ctx, c['when'], None)}: " if c.get("when") else "otherwise: ") + self._screen_said(ctx, c["screen"]) for c in name]
            return "; ".join(x[:1].upper() + x[1:] for x in said)
        rt = self.hub.record_type(ctx.wf.record) if ctx.wf.record else None
        sc = self.hub.screen_for(rt, name) if rt is not None else None
        if sc is None:
            return f"The record's {name} screen"
        labels = [rt.field(n)["label"] for n in sc.fields]
        return f"The record's {name} screen" + (f", {sc.title}" if sc.title else "") + (f": {_list(labels)}" if labels else "")

    def _taken_items(self, ctx, e: dict, frm: dict | None, auto: bool) -> list:
        if auto:
            order = frm["out"].index(e["id"]) + 1
            return [{"k": "Automatic", "t": "No one clicks it. When the work in this state is done, the record leaves by "
                                            "the first way out whose condition holds."},
                    {"k": "Its place", "t": f"Number {order} of {len(frm['out'])} ways out, tried in that order"}]
        works = [ctx.wf.step(w) for w in frm["work"]] if frm else []
        who = _list(sorted({self._role_name(w.role) for w in works if w.role}))
        if len(frm["out"]) > 1:
            return [{"k": "A person's move", "t": (f"Whoever does the work in {ctx.state_name(frm['id'])}" +
                                                    (f" (a person in {who})" if who else "") + " picks it.")}]
        return [{"k": "When the work is done", "t": f"It is the one way out of {ctx.state_name(frm['id'])}: the record takes it "
                                                     f"once the work there is done." + (f" The work is for {who}." if who else "")}]

    def _check_items(self, ctx, e: dict) -> list:
        rt = ctx.rt
        out = []
        if rt is None or not rt.lifecycle:
            return out
        seen = set()
        for t in rt.lifecycle.get("transition") or []:
            if t.get("edge") != e["id"] and not (e["id"] == "start" and t.get("entry")):
                continue
            for name in t.get("requires") or []:
                if ("req", name) not in seen:
                    seen.add(("req", name))
                    out.append({"k": "Must be filled in", "t": ctx.field_label(name),
                                "s": "the move is refused until it is"})
            if t.get("sign") and ("sign", t["sign"]) not in seen:
                seen.add(("sign", t["sign"]))
                out.append({"k": "Signed", "t": f"A person signs: {t['sign']}"})
            for c in t.get("check") or []:
                words = c.get("message") or (self._cond(ctx, c["must"], None)[5:] if c.get("must") else "")
                if words and ("chk", words) not in seen:
                    seen.add(("chk", words))
                    out.append({"k": "Checked", "t": words, "s": "code" if c.get("code") else "a rule"})
        return out

    def _automations_section(self, ctx, e: dict, heading: str) -> dict:
        items = []
        dos = [a for a in e.get("do") or [] if isinstance(a, dict)]
        for i, a in enumerate(dos, 1):
            items.append(self._automation_item(ctx, e, a, i))
        if not items:
            items = [{"t": "None: taking it only moves the record." if e.get("to") and e["id"] != "start" else "None."}]
        elif e.get("to") and e["id"] not in moved_first(ctx.wf):
            items.append({"t": f"Then the record moves to {ctx.state_name(e['to'])}"
                               + (", unless an automation sent it elsewhere" if e.get("lands") and len(e["lands"]) > 1 else ""),
                          **({"s": "They run side by side: each waits only for the work and for an earlier one whose result "
                                   "it reads, and the record moves when all have run."} if len(items) > 1 else {})})
        return {"h": heading, "items": items}

    def _automation_item(self, ctx, e: dict, a: dict, n: int) -> dict:
        wf = ctx.wf
        title = a.get("title") or self.human(a.get("id", ""))
        parts = [self._do_sentence(ctx, a, e)]
        # a move by hand is made first; so is one of a version in force from before the record waited for every way's automations
        extra = []
        if e is not None:   # (a script on a piece of work is on no way)
            extra.append("After the record has moved" if e.get("hand") or e["id"] in moved_first(wf) else "Before the record moves")
        if a.get("when"):
            extra.append(f"Only {self._cond(ctx, a['when'], self._step_of(wf, a))}")
        if a.get("after"):
            extra.append("Waits for " + _list([f"“{self._title_of(wf, x)}”" for x in a["after"]]))
        if a.get("on_fail"):
            extra.append(f"If it fails, the record goes to {ctx.state_name(a['on_fail'])}")
        if a.get("reads"):
            extra.append(f"While it runs, it may ask Nova for {_list([self.hub.records_words(t) for t in a['reads']])}")
        if a.get("writes"):
            extra.append(f"It may change {_list([self.hub.records_words(t) for t in a['writes']])}")
        if a.get("as") == "workflow":
            extra.append("It reads and changes what it and this step name as the workflow, not only what the agent may read")
        if a.get("refuses"):
            extra.append("If it fails, the answer is refused in its words, and the work stays open")
        item = {"k": f"{n}. {title}", "t": " ".join(parts), "id": a.get("id"), "s": self._action_id(a)}
        if a.get("for_each"):
            item["tag"] = "for each"
        if a.get("unread"):
            item["tag"] = "unread"
        unread = ("This writes the agent's answer before anybody has read it, only into a draft, which says so until a person has."
                  if str(a.get("action") or "").startswith("own.") else
                  "This sends the agent's words as they are, with no person reading them first. It is allowed only on an action its module lists for it.")
        item["more"] = "\n".join(extra + ([unread] if a.get("unread") else []))
        if not item["more"]:
            del item["more"]
        else:
            item["extra"] = True  # shown, not folded: what it only does when, where it sends the record
        if tables := self._tables(ctx, a):
            item["tables"] = tables
        return item

    def _tables(self, ctx, a: dict) -> list[dict]:
        """Each parameter of the automation that is rows (core 1.313), as a table: its columns' labels and a row for each entry,
        what is read from the run said in words. One written some other way is one row that says it as it is written."""
        action, pack = a.get("action"), self.hub.pack
        specs = (pack.action_param_specs(action)[0] if action and pack else None) or []
        out = []
        for spec in specs:
            value = (a.get("params") or {}).get(spec["name"])
            if spec.get("type") != "rows" or value in (None, "", {}):
                continue
            cols = sorted(spec["columns"], key=lambda c: c["name"] != spec["key"])   # the key's column first

            def said(col, v):
                if isinstance(v, str):
                    return (col.get("labels") or {}).get(v) or ctx.say(v)
                return "" if v is None else json.dumps(v, ensure_ascii=False)
            if not isinstance(value, dict):
                head, rows = [spec.get("label") or spec["name"]], [[said({}, value)]]
            else:
                head = [c.get("label") or c["name"] for c in cols]
                rows = []
                for key, row in value.items():
                    if spec.get("value"):
                        rows.append([str(key), said(cols[1], row)])
                    elif isinstance(row, dict) and set(row) <= {c["name"] for c in cols[1:]}:
                        rows.append([str(key), *[said(c, row.get(c["name"])) for c in cols[1:]]])
                    else:
                        rows.append([str(key), json.dumps(row, ensure_ascii=False), *[""] * (len(cols) - 2)])
            out.append({"h": spec.get("label") or spec["name"], "head": head, "rows": rows})
        return out

    @staticmethod
    def _action_id(a: dict) -> str:
        return (a.get("action") and f"action: {a['action']}") or (a.get("block") and f"block: {a['block']}") or ""

    @staticmethod
    def _step_of(wf, a):
        try:
            return wf.step(a.get("id"))
        except KeyError:
            return None

    @staticmethod
    def _title_of(wf, sid) -> str:
        try:
            return wf.step(sid).title
        except KeyError:
            return str(sid)

    # ------------------------------------------------------------------------------------------ where it starts
    def _start_panel(self, ctx, e: dict) -> dict:
        wf, hub = ctx.wf, self.hub
        from . import server as srv
        starts = []
        starters = hub.start_groups(wf.id)
        if starters:
            starts.append({"k": "By hand", "t": f"A person in {_list([self._role_name(r) for r in starters])} may start it"})
        else:
            starts.append({"k": "By hand", "t": "No one starts it by hand"})
        if wf.event:
            starts.append({"k": "On an event", "t": ctx.event_words(wf.event), "s": wf.event})
            if wf.when:
                starts.append({"k": "Only when", "t": self._cond(ctx, wf.when, None)[5:]})
        for rt in hub.record_types().values():   # a type that runs a workflow of its own in place of another (``instead_of``)
            for old, new in rt.says_instead_of.items():
                if old == wf.id and hub.runs_instead(rt, old):
                    starts.append({"k": "Not for", "t": f"{rt.plural}: \u201c{ctx.workflow_title(new)}\u201d runs in its place"})
                elif new == wf.id:
                    starts.append({"k": "In place of", "t": f"\u201c{ctx.workflow_title(old)}\u201d, which does not start for "
                                                            f"{_lower(rt.plural)}"})
        if wf.schedule:
            starts.append({"k": "On a schedule", "t": srv.schedule_text(wf.schedule) + (", in each space that uses it" if wf.in_spaces else ""),
                           "s": wf.schedule})
            if wf.for_each:
                starts.append({"k": "For each", "t": f"{ctx.type_label(wf.for_each, plural=True)} the condition below holds for"
                                                     if wf.where else ctx.type_label(wf.for_each, plural=True)})
        if wf.where:
            starts.append({"k": "Offered, and started, only when", "t": self._cond(ctx, wf.where, None)[5:]})
        if wf.one_open_per:
            per = {"record": "record", "subject": "subject"}.get(wf.one_open_per, wf.one_open_per.replace("input.", "").replace("_", " "))
            starts.append({"k": "One at a time", "t": f"Only one run is open for each {per}"
                                                      + (f", while {self._cond(ctx, wf.one_open_while, None)[5:]}" if wf.one_open_while else "")})
        if wf.ends_when_not:
            starts.append({"k": "Withdrawn", "t": "A run no one has begun is withdrawn if its record stops meeting the start condition"})
        for k, named in (("Checked at the start by", wf.start_check), ("Note above the start's form by", wf.start_note_check)):
            if named:
                starts.append({"k": k, "t": f"the action \u201c{hub.action_title(named)}\u201d"})
        sections = [{"h": "How it starts", "items": starts}]
        if wf.deadline:
            who = wf.deadline_escalate_to or hub.organization.get("escalation_role")
            sections.append({"h": "Deadline", "items": [{"t": f"Every run is to be done within {srv.duration_text(wf.deadline)}"
                                                         + (f"; if not, {self._role_name(who)} is told" if who else "")}]})
        if e.get("to"):
            sections.append({"h": "Where it goes", "items": [{"k": "Enters", "t": ctx.state_name(e["to"]), "pick": f"state:{e['to']}"}]})
        sections.append(self._automations_section(ctx, e, "On the way in"))
        return {"kind": "start", "title": e.get("label") or "Where a record enters", "sub": "where it enters",
                "chips": ["on entry"] + ([f"{len(e['do'])} automation{'' if len(e['do']) == 1 else 's'}"] if e.get("do") else []),
                "sections": sections}

    # ------------------------------------------------------------------------------------------ words
    def _cond(self, ctx, src: str, step) -> str:
        from . import server as srv
        return srv.cond_words(ctx.wf, src, self.hub.record_type, step) or f"when {src}"

    def _do_sentence(self, ctx, a: dict, e: dict | None = None) -> str:
        """What one automation does, in a sentence: from its action and its parameters; the author's title is beside it."""
        hub = self.hub
        act, p = a.get("action"), a.get("params") or {}
        each = f" for {ctx.each_words(a['for_each'])}" if a.get("for_each") else ""
        keep = ""
        if a.get("where"):
            from . import server as srv
            keep = f", only where {srv.cond_words(ctx.wf, a['where'], hub.record_type, self._step_of(ctx.wf, a))[5:]}"
        if a.get("block"):
            return f"Runs the {ctx.block_title(a['block'])} block{each}{keep}."
        own = (hub.pack.action_said if hub.pack else {}).get(act)
        if own and (said := own(hub, p)):
            return f"{said}{each}{keep}."
        if act == "record.create":
            rt = hub.record_type(str(p.get("type") or ""))
            what = rt.label if rt else (str(p.get("type")) or "a record")
            return f"Makes {'one ' if a.get('for_each') else 'a new '}{what}{each}{keep}."
        if act == "record.child":
            rt = hub.record_type(str(p.get("type") or ""))
            return f"Makes {a_an(rt.label if rt else 'sub-record')} under {ctx.ref_words(p.get('parent') or p.get('ref'))}{each}{keep}."
        if act == "record.update":
            return self._update_sentence(ctx, p, each, keep)
        if act == "record.advance":
            return (f"Moves {ctx.ref_words(p.get('ref'))} on to {ctx.say(str(p.get('to', 'its next state')))} by its own workflow's "
                    f"way out, as that workflow's person would{each}{keep}.")
        if act == "record.assign":
            return f"Gives {ctx.ref_words(p.get('ref') if 'ref' in p else '{{run.record}}')} to {ctx.recipient(p.get('to'))}{each}{keep}."
        if act == "workflow.start":
            return (f"Starts the {ctx.workflow_title(p.get('workflow'))} workflow on "
                    f"{ctx.ref_words(p.get('record'))}{each}{keep}.")
        if act == "message.send" or (act or "").endswith(".notice-send"):   # a module's notice to the board reads the same
            to = ctx.recipient(p.get("to"))
            subject = str(p.get("subject") or "")
            about = ("" if not subject else f" about {ctx.say(subject)}" if PLACEHOLDER.fullmatch(subject.strip())
                     else f" about “{ctx.say(subject)}”")
            how = {"page": "a page", "internal": "a message inside Nova", "email": "an email", "sms": "a text message",
                   "portal": "a message in the portal"}.get(str(p.get("channel", "message")), "a message")
            return f"Sends {how} to {to}{about}{each}{keep}."
        if act == "notice.send":
            to = p.get("to")
            who = _list([ctx.recipient(t) for t in to]) if isinstance(to, list) else ctx.recipient(to)
            text = str(p.get("text") or "")
            return f"Tells {who} in the app" + (f": “{ctx.say(text)}”" if text else "") + f"{each}{keep}."
        if act == "screen.show":
            to, screen = p.get("to"), self._screen_said(ctx, str(p.get("screen") or ""))
            return (f"Shows {screen[:1].lower()}{screen[1:]}" + (f", of {ctx.ref_words(p['ref'])}" if p.get("ref") else "")
                    + ", to whoever set it off if they are there, else " + (f"to {ctx.recipient(to)}" if to else "to whoever has the record")
                    + f"{each}{keep}.")
        if act == "context.set":
            return f"Keeps {_list([self.human(k) for k in p])} for the steps after it."
        if act == "booking.book":
            return f"Books the slot chosen, for {ctx.ref_words(p.get('subject'))}{each}{keep}."
        if act:
            said = ctx.action_words(act)
            return (f"{said}{each}{keep}." if said else
                    f"Runs the organization's own “{ctx.own_title(act)}” step{each}{keep}.")
        if a.get("to"):
            return (f"Sends the record to {ctx.state_name(a['to'])}"
                    + (f" instead of {ctx.state_name(e['to'])}" if e and e.get("to") else " instead") + f"{keep}.")
        return f"{a.get('title') or 'It'} runs{each}{keep}."

    def _update_sentence(self, ctx, p: dict, each: str, keep: str) -> str:
        what = ctx.ref_words(p.get("ref") if "ref" in p else "{{run.record}}")
        bits = []
        for name, value in (p.get("set") or {}).items():
            label = ctx.field_label(name)
            bits.append(f"clears {label}" if value in EMPTY else f"sets {label} to {ctx.say(value)}")
        inc = p.get("increment") or []
        for name in inc:
            if isinstance(inc, list):
                bits.append(f"adds one to {ctx.field_label(name)}")
            elif inc[name] in (0, "0"):
                bits.append(f"numbers {ctx.field_label(name)} (0 when it has none yet)")
            else:
                bits.append(f"adds {ctx.say(inc[name])} to {ctx.field_label(name)}")
        for name, amount in (p.get("decrement") or {}).items():
            bits.append(f"takes {ctx.say(amount)} off {ctx.field_label(name)}")
        for name in (p.get("append") or {}):
            bits.append(f"adds an entry to {ctx.field_label(name)}")
        if p.get("by_signature"):
            bits.append("moves it by the signature already given")
        if not bits:
            bits.append("changes it")
        return f"Changes {what}: {_list(bits)}{each}{keep}."


def _as_do(w) -> dict:
    """A piece of automated work on a state, as the sentence of an automation reads it."""
    return {"id": w.id, "title": w.title, "action": w.action, "block": w.block, "params": w.params,
            "for_each": w.for_each, "where": w.where, "when": None}


class _Ctx:
    """What the sentences of one workflow read: its record's type, labels, and the words of a placeholder."""

    def __init__(self, app, wf):
        self.app, self.wf, self.hub = app, wf, app.hub
        self.rt = self.hub.record_type(wf.record) if wf.record else None
        self.labels = {f["name"]: f["label"] for f in self.rt.fields} if self.rt else {}
        self.fields = {f["name"]: f for f in self.rt.fields} if self.rt else {}
        self._agents: dict = {}
        self._blocks = self._workflows = self._skills = None
        shape = wf.shape
        self._states = {s["id"]: s for s in shape["states"]}
        self._edges = {e["id"]: e for e in ways(shape)}

    def edge(self, eid):
        return self._edges[eid]

    def state_name(self, sid) -> str:
        s = self._states.get(sid)
        return (s.get("label") if s else None) or self.app.human(sid or "") if sid else "no state"

    def edge_label(self, eid) -> str:
        e = self._edges.get(eid)
        return e["label"] if e else self.app.human(eid)

    def tone_words(self, tone) -> str:
        return {"waiting": "waiting", "active": "in progress", "attention": "needs attention", "done": "done",
                "ended": "ended"}.get(tone or "", tone or "")

    def skill_title(self, sid) -> str:
        if self._skills is None:
            self._skills = self.hub.skill_choices()
        title = self._skills.get(sid)
        return title or self.app.human(sid or "")

    def agents(self, w) -> list[dict]:
        """The agents that could take a step's work, with what the page says of each."""
        if w.id not in self._agents:
            out = []
            if w.kind in ("task", "gate"):
                for m in self.hub.engine.agents_that_could(w, self.wf):
                    out.append({"id": m["id"], "name": m["name"], "profile": m.get("profile") or {},
                                "draft": self.hub.is_web_agent(m)})
            self._agents[w.id] = out
        return self._agents[w.id]

    def action_words(self, act: str) -> str:
        """What a pack's action does, as its own first line says it: the first clause of its docstring, without the
        marks that name code; "" when it says nothing."""
        fn = self.hub.pack.actions.get(act) if self.hub.pack and not self.hub.action_is_written(act) else None
        doc = " ".join((fn.__doc__ or "").split()) if fn is not None else ""   # (an action that is a record has no function: None has words too)
        if not doc:
            return ""
        doc = doc.replace("``", "").replace("`", "")
        doc = re.sub(rf"^{re.escape(act)}:?\s*", "", doc)
        first = re.split(r"(?<=[.!?])\s|\s\(|; ", doc, maxsplit=1)[0].rstrip(".:,; ")
        first = _sentence(first)
        return first if len(first) <= 150 else first[:147].rsplit(" ", 1)[0] + "…"

    def own_title(self, act: str) -> str:
        """The title of an action that is a record, as its page says it; else its id in words."""
        said = self.hub.action_title(actions.id_of(act)) if self.hub.action_is_written(act) else ""
        return said if said and said != actions.id_of(act) else self.app.human(act.split(".")[-1])

    def block_title(self, bid) -> str:
        if self._blocks is None:
            self._blocks = {b["block"].id: b["block"].title for b in self.hub.blocks()}
        return self._blocks.get(bid) or self.app.human(str(bid))

    def workflow_title(self, wid) -> str:
        if self._workflows is None:
            self._workflows = {v["workflow"].id: v["workflow"].title for v in self.hub.workflows()}
        return self._workflows.get(wid) or self.app.human(str(wid))

    def field_label(self, name) -> str:
        name = str(name).removeprefix("record.").split(".")[0]
        return self.labels.get(name) or self.app.human(name)

    def field_words(self, name) -> str:
        return f"the {_lower(self.field_label(name))} field"

    def type_label(self, tid, plural=False) -> str:
        rt = self.hub.record_type(str(tid))
        return (rt.plural if plural else rt.label) if rt else str(tid)

    def event_words(self, ev: str) -> str:
        kind, _, rest = ev.partition(":")
        what = {"record.created": "{} is made", "record.transitioned": "{} moves to another state",
                "record.updated": "{} is changed"}.get(kind)
        if not what:
            return self.app.human(ev)
        named = a_an(_lower(self.type_label(rest))) if rest and self.hub.record_type(rest) else "a record"
        return _sentence(what.format(named)) + (f" ({rest})" if rest and named == "a record" else "")

    def each_words(self, src: str) -> str:
        m = re.fullmatch(r"\{\{\s*(.*?)\s*\}\}", src.strip())
        path = m.group(1) if m else src
        if path.startswith("linked."):
            _, tid, field = (path.split(".") + ["", ""])[:3]
            return f"each {_lower(self.type_label(tid))} that names this record in its {_lower(self.field_label(field))}"
        if path.startswith("record."):
            name = path[7:].split(".")[0].removesuffix("*").rstrip(".")
            f = self.fields.get(name)
            if f and f.get("type") == "table":
                return f"each row of {self.field_label(name)}"
            return f"each item of {self.field_label(name)}"
        if path.startswith("input."):
            return f"each of {self.say('{{' + path + '}}')}"
        return f"each item of {self.say('{{' + path + '}}')}"

    def ref_words(self, ref) -> str:
        if ref in (None, "", "{{run.record}}"):
            return "this record"
        if isinstance(ref, dict):
            ref = ref.get("reference") or ""
        return self.say(str(ref))

    def recipient(self, to) -> str:
        to = str(to or "")
        if to.startswith("role:"):
            return f"whoever holds {self.app._role_name(to[5:])}"
        if to.startswith("{{"):
            return self.say(to)
        return self.app.member_name(to) if to else "no one named"

    def say(self, value) -> str:
        """A parameter, a person's pick or a placeholder in words: ``{{draft.stories}}`` as "the stories from “Draft the
        stories”"; plain text stays as written."""
        if not isinstance(value, str):
            if isinstance(value, bool):
                return "yes" if value else "no"
            if isinstance(value, (int, float)):
                return str(value)
            if isinstance(value, list):
                return _list([self.say(v) for v in value]) or "nothing"
            if isinstance(value, dict):
                return self.say(value.get("reference")) if value.get("reference") else "a value it works out"
            return str(value)
        whole = PLACEHOLDER.fullmatch(value.strip())
        if whole:
            return self._ph(whole.group(1))
        return PLACEHOLDER.sub(lambda m: f"({self._ph(m.group(1))})", value)

    def _ph(self, path: str) -> str:
        wf = self.wf
        head, _, rest = path.partition(".")
        first = rest.split(".")[0] if rest else ""
        if head == "record":
            if not rest:
                return "this record"
            if self.rt and (who := person_paths.words(self.rt, rest, self.hub.record_type)):
                return who
            return f"the record's {_lower(self.field_label(first))}"
        today = re.fullmatch(r"run\.today(?:\s*([+-])\s*(\d+)([dwmy]))?", path.strip())
        if today:
            if not today.group(1):
                return "today's date"
            n, unit = int(today.group(2)), {"d": "day", "w": "week", "m": "month", "y": "year"}[today.group(3)]
            return f"{n} {unit}{'' if n == 1 else 's'} {'after' if today.group(1) == '+' else 'before'} today"
        if head == "run":
            return {"record": "this record", "subject": "the subject of the work", "started_by": "whoever started it",
                    "start_state": "the stage it began in"}.get(first, "the run")
        if head == "input":
            i = next((x for x in wf.inputs if x["name"] == first), None)
            return f"“{(i or {}).get('label') or self.app.human(first)}” (as entered)" if first else "what was entered"
        if head == "each":
            return f"that item's {self.app.human(first).lower()}" if first else "that item"
        if head == "each_record":
            return f"that record's {self.app.human(first).lower()}" if first else "that record"
        try:
            step = wf.step(head)
        except KeyError:
            return path
        if not first:
            return f"what “{step.title}” gave"
        if first == "by":
            return f"whoever did “{step.title}”"
        if first == "outcome":
            return f"the decision on “{step.title}”"
        label = next((f.get("label") for f in step.fields if f["name"] == first), None) or {"to": "recipient"}.get(first)
        return f"the {_lower(label or self.app.human(first))} from “{step.title}”"
