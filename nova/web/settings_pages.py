"""Settings: what holds for the whole organization and is no record (#755), as one short page that the menu under a person's name opens. Each line of
it is a page of its own: the organization itself, where data goes, the servers agents and tools connect to, and what a module or the overlay
declares. Whatever is a record is in Setup (``setup_make.py``).

Also what each kind in Setup holds, by name: the second column of a page there; and the search of Setup, which finds the settings too. Mixed
into ``App``. ``settings_held`` is the one place that says what a kind holds and what of it a person may open, and ``settings_on`` which single
settings (``settings_fields.py``) a page shows them. The search reads these two, the lines of Setup (``setup_sections``) and those of the settings
(``settings_links``), so what a person may not open is neither found nor counted, and it knows no setting's value."""

from __future__ import annotations

import html
import re
import unicodedata
import urllib.parse
from collections import Counter
from dataclasses import dataclass

from ..groups import GROUP_TYPE
from ..people import MEMBER_KINDS
from ..module_records import CONNECTOR_TYPE
from ..setup_space import SETUP_REF
from .. import definition_records, mcp, schema, specifications
from . import settings_fields, setup_flow_pages
from .settings_fields import Setting
from .setup_lists import SETUP_ALONE, STRUCTURE

e = html.escape

SUGGESTED = 8    # results under the box, as one types
FOUND = 100      # results on the page of them


@dataclass(frozen=True)
class Held:
    """One thing a setting holds."""
    name: str
    href: str
    tip: str = ""        # its id, where its name does not say it
    group: str = ""      # the heading it is under, where the setting has several
    waits: int = 0       # how many changes of it wait for a policy owner's approval
    off: bool = False    # a member who is switched off


@dataclass(frozen=True)
class Found:
    """One result of the search: a page, a single setting on it, or one thing of a kind."""
    name: str
    href: str
    where: str        # the setting it is of, or the heading a page is under
    about: str = ""


def plain(words: str) -> str:
    """Words as the search compares them: no capitals, accents or punctuation."""
    letters = "".join(c for c in unicodedata.normalize("NFD", words) if not unicodedata.combining(c)).casefold()
    return " ".join(re.sub(r"[^\w\s]+", " ", letters).split())


def rank(asked: list[str], name: str, more: str = "") -> int | None:
    """How well something called ``name`` answers the words asked for (0 the best), or None. Every word must be in its name or in
    ``more`` (what is said of it)."""
    n = plain(name)
    whole = " ".join(asked)
    if n == whole:
        return 0
    if n.startswith(whole):
        return 1
    if all(any(w.startswith(a) for w in n.split()) for a in asked):
        return 2
    if all(a in n for a in asked) or whole.replace(" ", "") in n.replace(" ", ""):   # "timezone" is the time zone
        return 3
    said = f"{n} {plain(more)}"
    return 4 if all(a in said for a in asked) else None


class SettingsPages:
    # ------------------------------------------------------------------------------------------ the settings
    def settings_links(self, me) -> list[tuple[str, str, str, str]]:
        """The settings, each with its address, its name, what it holds and an icon. Everybody here reads them; their pages say who changes one."""
        hub = self.hub
        return [("/settings/organization", "Organization", "its name, code, contact details and time zone, its logo and its export", "organization"),
                ("/settings/data-location", "Where data goes", "the law, models off the premises and internet access", "globe"),
                ("/settings/connections", "Connections (MCP)", "servers agents and tools connect to", "plug"),
                *([("/settings/frames", "Frames", "the context every agent is given, from the Frames registry", "skill")] if hub.frames_offered() else []),
                *([("/settings/sign-in-groups", "Groups from signing in", "what the groups people are in where they sign in give them here", "team")]
                  if self.signed_in_by else []),
                *[(f"/settings/declared/{g['key']}", g["label"], g["description"] or "this organization's own settings", "sliders")
                  for g in hub.declared_groups().values()]]

    def _settings_now(self, me) -> dict[str, str]:
        """How some of the settings stand, in a few words, by address: what their own pages tell whoever opens them, and nothing more."""
        hub, p = self.hub, self.hub.organization
        asked = [x for x in hub.internet_asked() if x["state"] == "asked"]
        on, domains, away = [s for s in mcp.servers(hub) if s["enabled"]], hub.internet_allowed()["now"], self._read_off_premises()
        return {"/settings/organization": ", ".join(str(x) for x in (p.get("name"), self._code(), p.get("timezone")) if x),
                "/settings/data-location": "; ".join([*([p["privacy_law"]] if p.get("privacy_law") else []),
                                                      f"some data goes to {'; '.join(away)}" if away else "no model off the premises",
                                                      f"{schema.counted(len(domains), 'internet address', 'internet addresses')} open to agents" if domains else "no internet access",
                                                      *([f"{schema.counted(len(asked), 'thing')} that modules ask to reach not approved"] if asked else [])]),
                "/settings/connections": f"{schema.counted(len(on), 'server')} switched on" if on else "no server is switched on",
                "/settings/frames": f"{schema.counted(len(hub.frames_for_all()), 'Frame')} for every agent",
                "/settings/sign-in-groups": f"{schema.counted(len(hub.organization.get('sign_in_groups') or {}), 'group')} of theirs listed",
                **{f"/settings/declared/{g['key']}": self._declared_now(g) for g in hub.declared_groups().values()}}

    def _declared_now(self, group: dict) -> str:
        """How much of a group of the organization's own settings says something."""
        now = self.hub.group_values(group["key"])
        said = sum(bool(self.hub._setting_text(now.get(f["name"]))) for f in group["fields"])
        return f"{said} of {len(group['fields'])} filled in" if said else "nothing filled in yet"

    def page_settings_all(self, req):
        """The settings: one short page, a line for each."""
        me, now = req["me"], self._settings_now(req["me"])
        up = lambda words: words[:1].upper() + words[1:]   # noqa: E731
        rows = "".join(f'<tr><td><a href="{e(href)}">{e(label)}</a><div class="muted small">{e(up(about))}</div></td>'
                       f'<td>{e(up(now.get(href, "")))}</td></tr>' for href, label, about, _ in self.settings_links(me))
        setup = f"/records/{SETUP_REF}" if self.hub.setup_type() is not None else SETUP_ALONE
        who = "" if self._owner(me) else "A policy owner changes them; you may read them. "
        return self.layout(req, "Settings", f'<p class="muted">What holds for the whole organization. {who}People, record types, workflows, modules and everything else '
                           f'that is a record are in <a href="{e(setup)}">Setup</a>, and what is only yours in <a href="/me/settings">your settings</a>.</p>'
                           '<div class="tablewrap"><table class="settings-all"><thead><tr><th scope="col">Setting</th><th scope="col">Now</th></tr></thead>'
                           f'<tbody>{rows}</tbody></table></div>', crumbs=[(None, "Settings")])

    # the kinds that hold a list, by the start of the address of their pages: what they hold, in words, and the kind of definition
    SETTINGS_HELD = {"/team": ("people and groups", None), "/modules": ("modules", None), "/workflows": ("workflows", "workflow"),
            "/define/types": ("record types", "type"), "/define/screens": ("screens", "screen"), "/define/views": ("views", "view"), "/blocks": ("blocks", "block"),
            "/actions": ("actions", "action"), "/define/skills": ("skills", "skill"), "/define/gates": ("gates", "gate"),
            "/define/settings": ("settings pages", "settings")}

    # ------------------------------------------------------------------------------------------ what each kind holds
    def settings_held(self, me, setting: str) -> list[Held]:
        """What a kind holds and ``me`` may open, by name (in the order of its headings, where it has some): a list this
        does not give a person says neither its names nor how many there are."""
        _, kind = self.SETTINGS_HELD.get(setting, ("", None))
        if kind == "action":   # and those that are Python in a package, for who may read the records of them
            own, shipped = self._held_definitions(me, kind, setting), self.python_actions() if self.may_read_actions(me) else {}
            have = {h.href for h in own}  # (a module's action the organization has a version of stands among its own)
            return own + self._by_name([Held(key, f"{setting}/{key}", group="From modules") for key in shipped
                                        if f"{setting}/{key}" not in have])
        if kind:   # every member reads the definitions the organization runs
            return self._held_definitions(me, kind, setting)
        return self._held_team(me) if setting == "/team" else self._held_modules(me) if setting == "/modules" else []

    def _held_specifications(self, me, rt) -> list[Held]:
        """The specifications of a kind that ``me`` may read."""
        return self._by_name([Held(self.hub.title(r), f"/records/{rt.id}/{r['id']}") for r in self.hub.search_records(me, rt.id, limit=None)
                              if r.get("status") != "retired"])

    def _held_definitions(self, me, kind: str, page: str) -> list[Held]:
        """A kind's definitions with a version in force or proposed, each named as its own page and the lists of them name it."""
        hub = self.hub
        if kind == "view":   # records (nova/view_records.py): the whole organization's, and those that waited when they became records
            waits = Counter(w["view_id"] for w in hub.waiting_view_changes())
            waits.update(r["id"] for r in hub.leave_out_requests() if r["kind"] == "view")
            return self._by_name([Held(v.title if v else vid, f"{page}/{vid}", waits=waits[vid])
                                  for vid in hub.view_ids_in_sight(me, dict.fromkeys([*hub._def_ids("view"), *waits])) for v in [hub.view(vid)]])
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
        out, novas = [], hub.fixed_types() if kind == "type" else ()   # (Nova's own types of these very records: nobody's to change)
        for did, r in rows.items():
            if did in novas:
                continue
            if kind == "workflow" and r["status"] == "active" and did not in named:
                continue   # its text is not what was approved, or does not read: shown nowhere (``Hub.workflows``)
            name = str(named.get(did) or definition_records.called(kind, did, r["source"])["name"])
            out.append(Held(name, f"{page}/{did}", did if did != name else "", waits=waits[did]))
        return self._by_name(out)

    def _held_modules(self, me, tid: str | None = None) -> list[Held]:
        """The modules, each by its record; and, for the policy owners, who alone may open one that has none, those nobody has put in yet."""
        hub, rt = self.hub, self.hub.module_record_type(tid)
        recs = hub.search_records(me, rt.id, limit=None) if rt is not None and self._may_read(me, rt.id) else []
        out = [Held(hub.title(r), f"/records/{rt.id}/{r['id']}", r["id"], waits=n) for r, n in zip(recs, self._changes_waiting(me, rt.id, recs) if recs else [], strict=True)]
        if not self._owner(me):
            return self._by_name(out)
        kept = {x.tip for x in out}
        for mid in hub.modules_here():
            if mid not in kept and hub.part_kind(mid) == ("connector" if tid == CONNECTOR_TYPE else "module"):
                try:
                    name = str(hub.module_read(mid).organization.get("name") or mid)
                except Exception:  # noqa: BLE001 - one that does not read is still listed: its page says what is wrong
                    name = mid
                out.append(Held(name, f"/modules/{mid}", mid))
        return self._by_name(out)

    def _held_team(self, me) -> list[Held]:
        """Everyone who works here, by what they are, then the groups (their pages are records: whoever may not read them is
        not given them)."""
        hub, waits = self.hub, self.changes_of_members()
        rows = hub.db.members.find({}, fields=["id", "name", "kind", "status"])
        out = []
        for kind, group in MEMBER_KINDS.items():
            out += self._by_name([Held(m["name"], self.member_href(m), group=group, waits=waits[m["id"]], off=m["status"] != "active")
                                  for m in rows if m["kind"] == kind])
        if self._may_read(me, GROUP_TYPE):
            gone = hub.undefined_role_ids()
            out += self._by_name([Held(r["name"], f"/records/{GROUP_TYPE}/{r['id']}", group="Groups")
                                  for r in hub.db.roles.find({}, fields=["id", "name"]) if r["id"] not in gone])
        return out

    def changes_of_members(self) -> Counter:
        """How many changes of each member wait for approval: of what an agent may do, of somebody's groups, and to switch them off."""
        waits = Counter(r["agent_id"] for r in self.hub.db.agent_profile_versions.find({"status": "proposed"}, fields=["agent_id"]))
        for r in self.hub.db.settings.find({"_id": {"$regex": "^(role|off)_request:"}}, fields=["_id"]):
            waits[r["_id"].split(":", 1)[1]] += 1
        return waits

    @staticmethod
    def _by_name(held: list[Held]) -> list[Held]:
        return sorted(held, key=lambda x: (x.name.casefold(), x.href))

    # ------------------------------------------------------------------------------------------ the second column
    def settings_column(self, path: str, me) -> tuple[str, str]:
        """The second column of the page of a definition, or of the team, at ``path``: the others of its kind, with the open one lit and a box
        that filters them by name; and what the column is called. Empty for any other page, and where there is nothing the person may open."""
        path = path.rstrip("/") or "/"
        setting = next((s for s in self.SETTINGS_HELD if path == s or path.startswith(s + "/")), None)
        held = self.settings_held(me, setting) if setting else []
        return self.column_of(held, setting, self.SETTINGS_HELD[setting][0], path) if held else ("", "")

    def column_of(self, held: list[Held], key: str, noun: str, path: str, more: str = "") -> tuple[str, str]:
        """``held`` as a second column, with the one at ``path`` lit, and what the column is called (``noun``). ``key``: which list it is, for the
        browser to keep its place by; ``more``: what is said at its end."""
        here = max((x.href for x in held if path == x.href or path.startswith(x.href + "/")), key=len, default=None)
        groups: dict[str, list[Held]] = {}
        for x in held:
            groups.setdefault(x.group, []).append(x)
        out = []
        for i, (group, xs) in enumerate(groups.items()):
            head = f'<div class="sec" id="held-{i}">{e(group)}</div>' if group else ""
            named = f' aria-labelledby="held-{i}"' if group else ""
            out.append(f'<div class="set-group">{head}<ul{named}>{"".join(self._held_link(x, x.href == here) for x in xs)}</ul></div>')
        return (f'<nav class="subnav set-nav" aria-label="{e(noun[0].upper() + noun[1:])}" data-list="{e(key)}">'
                # the box is the script's: without it, the list is all there
                f'<div class="set-find" hidden><input type="search" placeholder="Filter by name" '
                f'aria-label="Filter the {e(noun)} by name" autocomplete="off" spellcheck="false"></div>{"".join(out)}{more}'
                f'<p class="set-none muted" role="status" data-none="No {e(noun)} with that in the name"></p></nav>', noun)

    @staticmethod
    def _held_link(x: Held, on: bool) -> str:
        words = "" if not x.waits else "waiting" if x.waits == 1 else f"{x.waits} waiting"
        said = "A change waits for approval" if x.waits == 1 else f"{x.waits} changes wait for approval"
        mark = f' <span class="loz moved" title="{said}">{words}</span>' if words else ""
        off = ' <span class="muted small">switched off</span>' if x.off else ""
        about = (' aria-current="page"' if on else "") + (f' title="{e(x.tip)}"' if x.tip else "")
        return f'<li><a href="{e(x.href)}"{about}><span class="set-t">{e(x.name)}</span>{off}{mark}</a></li>'

    # ------------------------------------------------------------------------------------------ the search
    def settings_on(self, me, page: str) -> list[Setting]:
        """The single settings the page of a setting shows ``me``: each is on it, at its id (its input, or its row for whoever
        only reads it)."""
        hub, owner = self.hub, me["kind"] == "person" and self.hub.is_policy_owner(me)
        if page == "/settings/organization":
            return list(self._organization_settings(me).values())
        if page == "/settings/data-location":
            has = settings_fields.by_key(settings_fields.DATA_LOCATION)
            agents = owner and hub.db.members.exists({"kind": "agent", "status": "active"})
            reads = owner and bool((getattr(hub.pack, "internet", None) or {}).get("agents"))
            gone = set() if agents else {"model_agent", "model_spec", "model_files", "internet_tools", "internet_comments"}
            gone |= set() if reads else {"internet_add", "internet_drop"}
            if reads and not hub.internet_allowed()["now"]:
                gone.add("internet_drop")
            if not owner:   # a web search and a tool server are added by a policy owner alone
                gone |= {k for k in has if k.startswith(("search_", "server_"))}
            return [s for k, s in has.items() if k not in gone]
        if page == "/settings/sign-in-groups":
            return list(settings_fields.SIGN_IN_GROUPS) if owner and self.signed_in_by else []
        if page == "/settings/connections":
            mine = self._connectable(me)
            token = any(s["enabled"] and any(mcp.may_connect(s["policy"], m) for m in mine) for s in mcp.servers(hub))
            return [s for s in settings_fields.CONNECTIONS if (token if s.key.startswith("token_") else owner)]
        if page == "/settings/frames":
            listed = {f["name"]: f.get("description") or "" for f in (hub.frames_seen().get("frames") or [] if owner else [])}
            return [settings_fields.frame(n, listed.get(n, "")) for n in dict.fromkeys(
                [*(r["name"] for r in hub.frames_for_all()), *listed])]
        if page.startswith("/settings/declared/"):
            group = hub.declared_groups().get(page.rsplit("/", 1)[1])
            return [settings_fields.declared(group, f) for f in group["fields"]] if group else []
        return []

    def search_places(self, me) -> list[tuple[str, str, str, str, list[Held]]]:
        """Every page the search finds by its name, with the heading it is under, and what a kind holds: ``(address, name, about, heading, held)``."""
        hub, out = self.hub, []
        held_at = {self.list_type(kind): at for at, (_, kind) in self.SETTINGS_HELD.items() if kind}
        for heading, lines in self.setup_sections(me):
            for x in lines:
                rt = hub.record_type(x.type) if x.type else None
                held = self.settings_held(me, held_at[x.type]) if x.type in held_at else self._held_modules(me, x.type) if rt is not None and x.type in hub.module_record_types() else \
                    self._held_specifications(me, rt) if x.type in specifications.KINDS else []
                out.append((x.href, x.label, x.about, heading, held))
        out += [("/team", "Team", "who works here, the groups they are in and their owners", "People", self._held_team(me)),
                (STRUCTURE, "Record structure", "what is part of what, and the links between records", "How work is done", []),
                (setup_flow_pages.PAGE, "Setup's workflow", "how a definition goes from a draft into force", "How work is done", [])]
        return out + [(href, label, about, "Settings", []) for href, label, about, _ in self.settings_links(me)]

    def settings_search(self, me, q: str) -> list[Found]:
        """What ``me`` may open that the words ask for, the best first: the pages of Setup and of the settings, by name and by what they say they
        hold; the single settings on them, by label and by what is said of them, each opening at that field; and what each kind holds, by name."""
        asked = plain(q).split()
        if not asked:
            return []
        got: list[tuple[tuple, Found]] = []

        def add(kind: int, found: Found, more: str, also: tuple[str, ...] = ()) -> None:
            """``also``: other names it goes by."""
            ranks = [r for r in (rank(asked, name, more) for name in (found.name, *also)) if r is not None]
            if ranks:
                got.append(((min(ranks), kind, plain(found.name), found.href), found))
        for href, label, about, heading, held in self.search_places(me):
            add(0, Found(label, href, heading, about), about)
            for s in self.settings_on(me, href):
                where = f"{label}, {s.part}" if s.part else label
                add(1, Found(s.label, f"{href}#{s.id}", where, s.help), f"{s.help} {where}", s.also)
            for x in held:
                # (the name of its kind narrows a name, it does not find everything of the kind)
                if any(a in plain(x.name) or a in plain(x.tip) for a in asked):
                    add(2, Found(x.name, x.href, x.group or label), f"{x.tip} {label} {x.group}")
        return [f for _, f in sorted(got, key=lambda x: x[0])]

    def settings_search_box(self) -> str:
        """The box on Setup's page. As words are typed the script puts the first results under it; without the script it is a plain form."""
        return ('<form class="set-search" action="/settings/search" method="get" role="search" aria-label="Setup">'
                '<input type="search" name="q" placeholder="Search Setup and the settings" aria-label="Search Setup and the settings" '
                'autocomplete="off" spellcheck="false"><div class="set-found" hidden></div></form>')

    @staticmethod
    def _count_words(n: int) -> str:
        return "Nothing found" if not n else "1 result" if n == 1 else f"{n} results"

    def page_settings_search(self, req):
        me, q = req["me"], str(req["query"].get("q") or "").strip()[:200]
        found = self.settings_search(me, q)
        if req["query"].get("part"):   # under the box on Setup's page, as words are typed (``SETTINGS_JS``)
            links = "".join(f'<li><a href="{e(f.href)}"><span class="set-t">{e(f.name)}</span>'
                            f'<span class="muted small">{e(f.where)}</span></a></li>' for f in found[:SUGGESTED])
            more = (f'<a class="all" href="/settings/search?{e(urllib.parse.urlencode({"q": q}))}">All {len(found)} results</a>'
                    if len(found) > SUGGESTED else "")
            return f'<p class="sec" role="status">{self._count_words(len(found))}</p><ul>{links}</ul>{more}'
        box = ('<form class="filters set-page-search" action="/settings/search" method="get" role="search" aria-label="All results">'
               f'<input type="search" name="q" value="{e(q)}" aria-label="Search Setup and the settings" placeholder="A setting, a workflow, a '
               f'person…" autocomplete="off"{"" if q else " autofocus"}><button class="primary">Search</button></form>')
        if not q:
            body = box + ('<p class="muted">Finds the settings by name, and the workflows, record types, screens, views, blocks, '
                          'actions, gates, skills, modules, groups and people here.</p>')
        elif not found:
            body = box + (f'<div class="empty-state"><p>Nothing in Setup or the settings that you may open matches &ldquo;{e(q)}&rdquo;.</p>'
                          f'<p><a href="/search?{e(urllib.parse.urlencode({"q": q}))}">Search people, records and work</a></p></div>')
        else:
            rows = "".join(f'<li><a href="{e(f.href)}">{e(f.name)}</a> <span class="muted">{e(f.where)}</span>'
                           + (f'<div class="muted small">{e(f.about)}</div>' if f.about else "") + "</li>" for f in found[:FOUND])
            only = f'<p class="muted">The first {FOUND} are shown.</p>' if len(found) > FOUND else ""
            body = box + f'<p class="muted" role="status">{self._count_words(len(found))}</p><ul class="plain set-results">{rows}</ul>{only}'
        return self.layout(req, "Search Setup", body, crumbs=[("/settings", "Settings"), (None, "Search")])
