"""What each setting holds (the workflows, the record types, the people and so on), by name: the settings' second column.
Mixed into ``App``. A setting that is one page (Organization, Where data goes) holds no list and has no second column.

``settings_held`` is the one place that says what a setting holds and what of it a person may open."""

from __future__ import annotations

import html
from collections import Counter
from dataclasses import dataclass

from ..groups import GROUP_TYPE
from .. import remarks

e = html.escape


@dataclass(frozen=True)
class Held:
    """One thing a setting holds."""
    name: str
    href: str
    tip: str = ""        # its id, where its name does not say it
    group: str = ""      # the heading it is under, where the setting has several
    waits: int = 0       # how many changes of it wait for a policy owner's approval
    off: bool = False    # a member who is switched off


class SettingsPages:
    # the settings that hold a list, by the address of their page: what they hold, in words, and its kind of definition
    SETTINGS_HELD = {"/team": ("people and groups", None), "/modules": ("modules", None), "/workflows": ("workflows", "workflow"),
            "/define/types": ("record types", "type"), "/define/screens": ("screens", "screen"), "/define/views": ("views", "view"), "/blocks": ("blocks", "block"),
            "/actions": ("actions", "action"), "/define/skills": ("skills", "skill"), "/define/gates": ("gates", "gate")}

    # ------------------------------------------------------------------------------------------ what they hold
    def settings_held(self, me, setting: str) -> list[Held]:
        """What a setting holds and ``me`` may open, by name (in the order of its headings, where it has some): a list this
        does not give a person says neither its names nor how many there are."""
        _, kind = self.SETTINGS_HELD.get(setting, ("", None))
        if kind:   # every member reads the definitions the organization runs
            return self._held_definitions(kind, setting)
        return self._held_team(me) if setting == "/team" else self._held_modules(me) if setting == "/modules" else []

    def _held_definitions(self, kind: str, page: str) -> list[Held]:
        """A kind's definitions with a version in force or proposed, each named as its own page and the lists of them name it."""
        hub = self.hub
        table, col = hub.KINDS[kind]
        rows, waits = {}, Counter()
        for r in hub.db[table].find({"status": {"$in": ["active", "proposed"]}}, sort=[("version", 1)],
                                    fields=[col, "version", "status", "source"]):
            did = r[col]
            waits[did] += r["status"] == "proposed"
            if did not in rows or r["status"] == "active" or rows[did]["status"] == "proposed":
                rows[did] = r   # the one in force, else the newest proposed
        for r in hub.db.settings.find({"_id": {"$regex": f"^retire_request:{kind}:"}}, fields=["_id"]):
            waits[r["_id"].split(":", 2)[2]] += 1
        for r in hub.leave_out_requests():
            waits.update(d for k, d in {(r["kind"], r["id"]), *(tuple(x) for x in r.get("with") or [])} if k == kind)
        named = ({w["workflow"].id: w["workflow"].title for w in hub.workflows()} if kind == "workflow" else
                 {t.id: t.label for t in hub.record_types().values()} if kind == "type" else {})
        out = []
        for did, r in rows.items():
            if kind == "workflow" and r["status"] == "active" and did not in named:
                continue   # its text is not what was approved, or does not read: shown nowhere (``Hub.workflows``)
            name = named.get(did)
            if not name:
                said = remarks.meaning(r["source"])
                name = (said.get("title") or said.get("label")) if isinstance(said, dict) else None
            name = str(name or did)
            out.append(Held(name, f"{page}/{did}", did if did != name else "", waits=waits[did]))
        return self._by_name(out)

    def _held_modules(self, me) -> list[Held]:
        """The modules, for the policy owners, who alone open one."""
        hub = self.hub
        if not (me["kind"] == "person" and hub.is_policy_owner(me)):
            return []
        running = {m.id: m for m in (hub.pack.modules if hub.pack else [])}
        out = []
        for mid in hub.modules_here():
            m = running.get(mid)
            if m is None:
                try:
                    m = hub.module_read(mid)
                except Exception:  # noqa: BLE001 - one that does not read is still listed: its page says what is wrong
                    m = None
            name = str((m.organization.get("name") if m else "") or mid)
            waits = bool(hub.module_removal_request(mid)) + bool(hub.waiting_package(mid))
            out.append(Held(name, f"/modules/{mid}", mid if mid != name else "", waits=waits))
        return self._by_name(out)

    def _held_team(self, me) -> list[Held]:
        """Everyone who works here, by what they are, then the groups (their pages are records: whoever may not read them is
        not given them)."""
        hub = self.hub
        waits = Counter(r["agent_id"] for r in hub.db.agent_profile_versions.find({"status": "proposed"}, fields=["agent_id"]))
        for r in hub.db.settings.find({"_id": {"$regex": "^(role|off)_request:"}}, fields=["_id"]):
            waits[r["_id"].split(":", 1)[1]] += 1
        kinds = {"person": "People", "agent": "Agents", "service": "Services"}
        rows = hub.db.members.find({}, fields=["id", "name", "kind", "status"])
        out = []
        for kind, group in kinds.items():
            out += self._by_name([Held(m["name"], f"/team/{m['id']}", group=group, waits=waits[m["id"]], off=m["status"] != "active")
                                  for m in rows if m["kind"] == kind])
        if self._may_read(me, GROUP_TYPE):
            gone = hub.undefined_role_ids()
            out += self._by_name([Held(r["name"], f"/records/{GROUP_TYPE}/{r['id']}", group="Groups")
                                  for r in hub.db.roles.find({}, fields=["id", "name"]) if r["id"] not in gone])
        return out

    @staticmethod
    def _by_name(held: list[Held]) -> list[Held]:
        return sorted(held, key=lambda x: (x.name.casefold(), x.href))

    # ------------------------------------------------------------------------------------------ the second column
    def settings_column(self, req, me) -> tuple[str, str]:
        """The second column of a settings page, as the navigator is of a record's: what the open setting holds, with the
        open one lit and a box that filters them by name; and what the column is called. Empty for a setting that is one
        page, and for one that holds nothing the person may open."""
        path = (req.get("path") or "/").rstrip("/") or "/"
        setting = next((s for s in self.SETTINGS_HELD if path == s or path.startswith(s + "/")), None)
        held = self.settings_held(me, setting) if setting else []
        if not held:
            return "", ""
        noun = self.SETTINGS_HELD[setting][0]
        here = max((x.href for x in held if path == x.href or path.startswith(x.href + "/")), key=len, default=None)
        groups: dict[str, list[Held]] = {}
        for x in held:
            groups.setdefault(x.group, []).append(x)
        out = []
        for i, (group, xs) in enumerate(groups.items()):
            head = f'<div class="sec" id="held-{i}">{e(group)}</div>' if group else ""
            named = f' aria-labelledby="held-{i}"' if group else ""
            out.append(f'<div class="set-group">{head}<ul{named}>{"".join(self._held_link(x, x.href == here) for x in xs)}</ul></div>')
        return (f'<nav class="subnav set-nav" aria-label="{e(noun[0].upper() + noun[1:])}" data-list="{e(setting)}">'
                # the box is the script's: without it, the list is all there
                f'<div class="set-find" hidden><input type="search" placeholder="Filter by name" '
                f'aria-label="Filter the {e(noun)} by name" autocomplete="off" spellcheck="false"></div>{"".join(out)}'
                f'<p class="set-none muted" role="status" data-none="No {e(noun)} with that in the name"></p></nav>', noun)

    @staticmethod
    def _held_link(x: Held, on: bool) -> str:
        words = "" if not x.waits else "waiting" if x.waits == 1 else f"{x.waits} waiting"
        said = "A change waits for approval" if x.waits == 1 else f"{x.waits} changes wait for approval"
        mark = f' <span class="loz moved" title="{said}">{words}</span>' if words else ""
        off = ' <span class="muted small">switched off</span>' if x.off else ""
        about = (' aria-current="page"' if on else "") + (f' title="{e(x.tip)}"' if x.tip else "")
        return f'<li><a href="{e(x.href)}"{about}><span class="set-t">{e(x.name)}</span>{off}{mark}</a></li>'
