"""Who holds a piece of work: one answer, said the same way on every page.

A piece of work is held by the member who took it (``claimed_by``), else by the member it was given to
(``assignee``); with neither, it waits for anyone in its role. Finished work is held by nobody: it was done by the
member who finished it. The item page, the board, Your work and the words of a refusal all ask here, so they never
disagree about whose it is.

A record is with a person without any work on it: its assignee (``nova/given.py``). Those still open are listed with the
person's work (:meth:`HolderWords.given_work`), each once.
"""
from __future__ import annotations

import re
from html import escape as e

from ..given import parts_words

OPEN = ("open", "claimed", "held", "waiting")

SPIN = '<span class="jr-spin" aria-hidden="true"></span> '  # turning while something is going on that no one here is doing
_STILL = ('<svg class="aw-still" viewBox="0 0 24 24" aria-hidden="true">', '</svg> ')
GOING = {"queued": "Queued", "running": "Working on it"}   # beside the name of who has it
STILL = {"done": '<path d="M5 12.5l4.5 4.5L19 7.5"/>', "passed": '<circle cx="12" cy="8" r="4"/><path d="M4.5 20c1-4 4-6 7.5-6s6.5 2 7.5 6"/>',
         "failed": '<path d="M12 4L3 20h18zM12 10v4.5M12 17v.5"/>', "no-worker": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5.5l3.5 2"/>'}


def names_an_agent(name: str) -> bool:
    """Whether a member's own name already says it is an agent (the word "agent" on its own, any case), so a line
    naming it need not add ", an agent,"."""
    return re.search(r"\bagent\b", name or "", re.I) is not None


def the_agent(name: str) -> str:
    """An agent in a sentence: "the Sales agent" for one whose name says what it is, else its name alone."""
    return f"the {name}" if names_an_agent(name) else name


def work_words(state: str, agent: str = "", why: str = "") -> str:
    """What is said of work an agent has, in the one way every page says it (``Hub.agent_work_state``). ``agent``: its name;
    ``why``: its own reason, for work it passed on or could not do, cut to a line; for ``no-worker``, that it is not for want of a
    worker that the work stands still."""
    who = the_agent(agent)
    first = who[:1].upper() + who[1:]
    why = " ".join((why or "").split())
    why = f"{why[:160].rstrip()}…" if len(why) > 160 else why.rstrip(".")
    said = {"queued": f"Queued for {who}" if who else "Queued", "running": f"{first} is working on it" if who else "Working on it",
            "done": f"Done by {who}" if who else "Done", "passed": "Passed to people",
            "failed": f"{first} could not do it" if who else "It could not be done",
            "no-worker": f"Waiting: {who} cannot work now" if why else "Waiting: no agent worker is running"}[state]
    return f"{said}: {why}" if why and state in ("passed", "failed") else said


def agent_work_mark(state: str, agent: str = "", *, why: str = "", words: str = "", compact: bool = False) -> str:
    """The one mark of work an agent or an automation has: an icon, then which state it is in, always in words
    (``work_words``, or ``words``: the page's own), so the icon is never the only sign of it. Only ``queued`` and ``running``
    turn, and not where the reader asked for less motion (the style sheet); done, passed to people, failed and no worker stand
    still. ``compact``, for a tile or a row that has no room: the words are the icon's tooltip and a screen reader's."""
    said = e(words or work_words(state, agent, why))
    icon = SPIN if state in ("queued", "running") else STILL[state].join(_STILL)
    if compact:
        return f'<span class="aw-mark aw-{state}" title="{said}">{icon.strip()}<span class="visually-hidden">{said}</span></span>'
    return f'<span class="aw-mark aw-{state}">{icon}{said}</span>'


def live_attrs(html: str, url: str) -> str:
    """What makes a part of a page (``html``) keep itself current, by the marks in it (the script's ``liveSections``): ``url``, where
    it alone is fetched from, while a mark in it turns (``data-busy``: asked for sooner) or says that work waits for a worker. Nothing
    when nothing in it will change by itself."""
    turns = 'class="jr-spin"' in html
    return f' data-live="{e(url)}"' + (" data-busy" if turns else "") if turns or 'aw-no-worker"' in html else ""


def holder(item: dict) -> dict:
    """``{"member": id | None, "how": "taken" | "given" | "done" | None, "role": role id | None}``.

    ``how`` is "taken" when the member took it, "given" when it was given to them and nobody took it yet, and "done"
    for finished work (``member`` is then who finished it). With no member, the work waits for its ``role``."""
    role = item.get("role") or None
    if item.get("status") in ("done", "cancelled"):
        who = item.get("done_by") or item.get("claimed_by")
        return {"member": who, "how": "done" if who else None, "role": role}
    if item.get("claimed_by"):
        return {"member": item["claimed_by"], "how": "taken", "role": role}
    if item.get("assignee"):
        return {"member": item["assignee"], "how": "given", "role": role}
    return {"member": None, "how": None, "role": role}


class HolderWords:
    """Mixed into the App: the holder in words, for pages (HTML) and for refusals (plain text)."""

    def _holder_role(self, role: str | None) -> str:
        if not role:
            return ""
        try:
            return self.hub.role(role).get("name") or role
        except Exception:  # noqa: BLE001 - a role since removed
            return role

    def _agent_holders(self, role: str | None) -> list[dict]:
        """The members of the role when only agents hold it (so work waiting for the role waits for an agent, not for a
        person), else an empty list."""
        if not role:
            return []
        try:
            holders = self.hub.role(role).get("holders") or []
        except Exception:  # noqa: BLE001 - a role since removed
            return []
        if not holders or any((m or {}).get("kind") != "agent" for m in holders):
            return []
        return holders

    def _agent_of_role(self, role: str | None) -> str:
        """"the review agent" when only agents hold the role (so the work waits for an agent, not for a person), else "":
        what a wait for the role reads as."""
        if not self._agent_holders(role):
            return ""
        name = self._holder_role(role)
        return f"the {name}" if name.lower().endswith(("agent", "agents")) else f"the {name} agent"

    def given_work(self, me: dict, inbox: list[dict]) -> list[dict]:
        """The open records ``me`` is the assignee of and that no work in ``inbox`` (theirs) is about,
        as ``Given.of`` gives them, each with ``work`` (its due time, in the shape of a piece of work), ``late`` and
        ``under_way`` (``RecordType.progress``: no longer to do). Your work and the sidebar's count both ask here, once a request."""
        kept = self._memo("given")
        if me["id"] not in kept:
            out = self.hub.given.of(me, inbox)
            for g in out:
                g["work"] = {"kind": "record", "status": "open", "due_at": g["due_at"]}
                g["late"] = self._overdue(g["work"])
                g["under_way"] = g["rt"].progress(g["state"]) != "todo"
            kept[me["id"]] = out
        return kept[me["id"]]

    def given_rows(self, me: dict, given) -> list[str]:
        """The rows of Your work for ``given`` (``given_work``), in the columns of its other work: the record is the work, and
        About says what kind of record it is. What they have in a package is said under its name, not listed."""
        if not given:
            return []
        made = {ev["subject"]: ev["at"] for ev in self.hub.db.events.find(
            {"subject": {"$in": [g["ref"] for g in given]}, "action": "record.created"}, fields=["subject", "at"])}
        return [f'<tr><td style="white-space:nowrap"><span class="key">{e(self.hub.key_shown(g["rec"]) or "")}</span></td>'
                f'<td><a href="{e(self.record_href(g["ref"]))}">{e(self.hub.title(g["rec"]))}</a>{self._urgency(g["work"])}'
                + (f'<div class="note">{e(parts_words([rt for _, rt in g["parts"]]))} in it</div>' if g["parts"] else "") + '</td>'
                f'<td>{e(g["rt"].label)}</td><td></td><td>{self.who(me["id"])}</td>'
                f'<td>{self._where_loz(me, g["ref"], g["rec"], g["rt"], g["state"])}</td>'
                f'<td class="muted" style="white-space:nowrap">{self._at(made.get(g["ref"]))}</td></tr>' for g in given]

    def holder_text(self, item: dict) -> str:
        """Plain words: "Noor Haddad", "Noor Haddad (given to them)", "anyone in Manager", or "nobody yet"."""
        h = holder(item)
        if h["member"]:
            name = self.member_name(h["member"]) or h["member"]
            return name + (" (given to them, not yet taken)" if h["how"] == "given" else "")
        if h["role"]:
            return self._agent_of_role(h["role"]) or f"anyone in {self._holder_role(h['role'])}"
        return "nobody yet"

    def holder_html(self, item: dict, *, avatar: bool = True, mark: bool = False) -> str:
        """For a details list or a table cell: the avatar and name, or what the work waits for. ``mark``: and the mark of what an
        agent has of it, in a part of a page that keeps itself current (``live_attrs``), for a step the reader may see."""
        h = holder(item)
        does = self.work_mark(item, compact=True) if mark and h["how"] != "done" else ""   # (finished: said beside the name)
        does = does and f" {does}"
        if h["member"]:
            how = {"given": ' <span class="muted">(has not taken it yet)</span>',
                   "done": ' <span class="muted">finished it</span>'}.get(h["how"], "")
            return (self.who(h["member"]) if avatar else e(self.member_name(h["member"]) or h["member"])) + how + does
        if h["role"]:
            return f'<span class="muted">Waiting for</span> {e(self._agent_of_role(h["role"]) or self._holder_role(h["role"]))}{does}'
        return '<span class="muted">Nobody yet</span>'

    def work_mark(self, item: dict, *, compact: bool = False, why: bool = True, only=None) -> str:
        """``agent_work_mark`` of a piece of work the reader may see, or "" when no agent has anything of it. ``why``: with the words
        an agent gave, where the page does not have them already; ``only``: the states to mark."""
        st = self.hub.agent_work_state({**item, "id": item.get("id") or item.get("_id")})
        if st is None or only and st["state"] not in only:
            return ""
        said = st["why"] if why or st["state"] == "no-worker" else ""
        return agent_work_mark(st["state"], self.member_name(st["agent"]) or st["agent"], why=said, compact=compact)

    def holder_refusal(self, me: dict, item: dict, why: str) -> str:
        """A refusal's words that name who holds the work, when it is someone else: "it is assigned to someone
        else" says nothing a person can act on; "it is held by Noor Haddad" does."""
        h = holder(item)
        if h["member"] and h["member"] != me.get("id") and h["how"] != "done":
            name = self.member_name(h["member"]) or h["member"]
            if name not in why:
                why = f"{why.rstrip('.')}: its assignee is {name}" + (" (given to them, not yet taken)"
                                                                     if h["how"] == "given" else "")
        return why

    def holder_avatar(self, item: dict) -> str:
        """A board tile's avatar: the holder's, or an empty one that says which role it waits for. Work that waits
        for a role held by a single agent shows that agent, by name, as work given to a person shows the person."""
        h = holder(item)
        if h["member"]:
            return self._av(h["member"])
        agents = self._agent_holders(h["role"])
        if len(agents) == 1:
            return self._av(agents[0])
        words = f"Waiting for {self._agent_of_role(h['role']) or self._holder_role(h['role'])}" if h["role"] else "Nobody has taken this yet"
        return f'<span class="av empty" role="img" title="{e(words)}" aria-label="{e(words)}">?</span>'
