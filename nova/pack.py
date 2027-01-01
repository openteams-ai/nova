"""An organization and its parts: what makes a hub a general practice, a dental office, a law firm or any other organization.

An organization is a **custom overlay** (``<overlay>/pack.json``, with ``base = "base"``): one client's organization, standing on
the base organization (``base/``) and on the modules it ``requires``. It is a directory:

    pack.json          the organization's settings, roles, data classes and grants, events, calendar, members, portal,
                       ``requires = [...]`` (the modules it builds on) and ``base = "base"``; any ``[organization]`` key
                       or top-level key it sets replaces the base's (a ``[organization]`` key at a time, any other key whole)
    types/*.json       its own record types (``nova/schema.py``), and ``[types.<TypeId>]`` words for a module's types
    settings/*.json    a page of settings the organization holds (``nova/settings_forms.py``)
    screens/*.json     what a form shows, in what tabs and order, for several record types to share (``nova/screens.py``)
    workflows/*.json   the starting workflows (an organization changes them through change control)
    skills/*.md        what agents know how to do: instructions and the shape of their answer (``nova/text_files.py``; or ``.json``)
    blocks/*.json      reusable, parameterised steps: python code, injected prompts, external engine calls
    views/*.json       lists, boards and dashboards (``nova/views.py``)
    prompts/*.json     ready-made prompts a person's MCP client offers (``nova/prompts.py``)
    records/<Type>/*.json  records it ships, made when it is installed (``nova/shipped.py``)
    scripts/*.py       its own code (``nova/overlay_scripts.py``): actions, providers, stand-ins, guards, checks, ticks,
                       ``UPGRADES``, ``OUTSIDE`` and ``UNREAD`` (literal tables); ids start with
                       the overlay's name. It has no pack.py or lib/

It gets the base organization's roles, views and skills and each required module's definitions, and replaces what it
has itself: a type, screen, workflow, skill, block, view or prompt by its id. An overlay builds on the base organization only, never
on another overlay. Two organizations on the same module can choose different modules.

An overlay may also say a module's type's ``key``, ``label``, ``plural`` and ``summary`` (``[types.<TypeId>]``) without
replacing the type (``_apply_type_words``): the organization chooses its own record keys and words for what a module brings.

A **module** (``modules/<id>/module.json``: document control, quality, product lifecycle...) has the same layout with
``[module]`` in place of ``[organization]``, and a ``pack.py`` (with ``lib/``) of its own: deterministic actions, context
providers, stand-in answers, summaries, ``UPGRADES``, ``TICKS``, ``OUTSIDE`` and ``UNREAD`` (``nova/web_access.py``).
A ``facts``, ``summarize`` or stand-in that takes an ``is_a`` argument is given the hub's ``is_a(type, base)``, so it
treats a record by its type's family rather than by its exact type. Each ``lib/<name>.py`` runs first, in name order,
as a module of its own that sees ``pack`` (pack.py's module) and ``lib``; pack.py then runs. One hash covers pack.py
and every lib file, and only the bytes that were hashed run (``code_sha256``). It adds roles, data classes, grants, events, types, workflows, blocks, skills
views and prompts to whatever organization it is installed in; its workflow, block, view, prompt and screen ids start with ``<module id>-``.

A **connector** (``connectors/<id>/connector.json``, ``nova/connectors.py``) comes from outside Nova (a code host, mail,
chat) and attaches to the overlay (``connectors = ["<id>"]``, settings under ``[connectors.<id>]``) rather than sitting
in the module stack: it has the same layout and hook tables as a module, ``needs`` modules the overlay requires, and
adds only to those modules' definitions.

Everything here is a first version: once installed, the organization owns it and changes it through change control.
``nova overlay status`` shows how a newer overlay differs from what the organization runs, and ``overlay upgrade`` turns the
differences into proposals for a policy owner to approve.

The core knows no trade: what an organization does is in its modules and overlay.
"""

from __future__ import annotations

import ast
import copy
import difflib
import hashlib
import importlib.util
import inspect
import io
import json
import os
import re
import textwrap
import types
from dataclasses import dataclass, field
from pathlib import Path

from . import actions as actions_ids
from . import field_lines
from . import definitions, hooks, prompts, remarks
from . import overlay_scripts
from .fields import check_spec, normalize
from .sign_in_groups import check_map

# Overlays (an organization's own choices on the base organization) are normally in the client's own tree, found through
# NOVA_OVERLAYS (a path list, os.pathsep) or passed by path. The directory beside the source holds the examples.
OVERLAYS_DIRS: list[Path] = ([Path(d) for d in os.environ["NOVA_OVERLAYS"].split(os.pathsep) if d]
                             if os.environ.get("NOVA_OVERLAYS")
                             else [Path(__file__).resolve().parent.parent / "overlays"])
OVERLAYS_DIR = OVERLAYS_DIRS[0]
MODULES_DIR = Path(os.environ.get("NOVA_MODULES") or Path(__file__).resolve().parent.parent / "modules")
# The base organization (``base/``, beside ``modules/``): shipped with Nova, an overlay's ``base = "base"``. It has no
# types, code or subjects and is never installed alone, and it is not a module (it is not found by a ``requires``);
# a unit of its own, whose file is ``base.json`` with a ``[base]`` table. See :func:`find_base`, :func:`load_base`.
BASE_ID = "base"
BASE_DIR = Path(os.environ.get("NOVA_BASE") or Path(__file__).resolve().parent.parent / "base")


def _own_first(action: str) -> str:
    """What a refusal of a missing action says to do first, where it is one of the organization's own, which may simply not be approved yet."""
    return ": one of your organization's own is approved before the workflow that names it" if str(action).startswith("own.") else ""


@dataclass
class Skill:
    id: str
    title: str
    instructions: str
    output: list[dict]
    source: str = ""
    reading: dict | None = None  # how a picture its step carries is read first (``[reading]``, :func:`parse_reading`)
    organization_rules: bool = True  # False: the organization's ``agent_rules`` are not said to this skill's agent
    check: str | None = None   # the action that checks an agent's answer (``nova/gates.py``)


def taken(fn, **offered) -> dict:
    """Of ``offered``, the arguments ``fn`` (a pack's code) takes, by name and given a value: the core offers its code
    more as it grows (``today``, ``is_a``), and code written before takes what it always took."""
    import inspect
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return {}
    return {k: v for k, v in offered.items() if v is not None and k in params}


def _every_type_problems(wf) -> list[str]:
    """What keeps a workflow from being about every record type (``"record": "Record"``): it holds states and ways taken by hand, and
    nothing that needs to know a record's fields."""
    from . import schema
    if wf.record != schema.ROOT:
        return []
    shape = wf.shape or {}
    ways = [*(shape.get("edges") or []), *([shape["start"]] if shape.get("start") else [])]
    # (a way taken by hand is steps of Nova's own: automations with no action)
    more = {"work or automations": any(s.kind != "automation" or s.action or s.block or s.skill for s in wf.steps) or wf.on_cancel,
            "a trigger": wf.event or wf.schedule or wf.when or wf.where or wf.start_guard or wf.start_check or wf.start_note
            or wf.start_note_check,
            "a way with a condition or that writes a field": any(e.get(k) for e in ways for k in ("when", "writes", "stamp", "today")),
            "a gate that names a field": any(set(x) & {"field", "fields", "must"} for e in ways for x in e.get("gates") or []),
            "a record it makes or stands in for": wf.new_record or wf.only_makes or wf.stands_in}
    return [f"record: a workflow about every type holds only states and ways taken by hand, for what reads a field, does work or starts "
            f"by itself cannot be said of records whose fields it does not know: this one has {name}" for name, has in more.items() if has]



@dataclass
class Pack:
    id: str
    dir: Path
    organization: dict
    roles: list[dict]
    data_classes: list[dict]            # the schemes it declares (``schemes``)
    members: list[dict]
    calendar: dict
    skills: dict[str, Skill]
    workflow_sources: dict[str, str]
    record_labels: dict[str, str]
    module: object | None = None
    scripts: object | None = None    # a custom overlay's scripts/, run (``nova/overlay_scripts.py``): a namespace by script name
    subjects: list = field(default_factory=list)   # [[subjects]]: who and what its work is about; the first is the main one
    actions: dict = field(default_factory=dict)
    providers: dict = field(default_factory=dict)
    standins: dict = field(default_factory=dict)
    guards: dict = field(default_factory=dict)
    provider_words: dict = field(default_factory=dict)  # PROVIDER_WORDS: provider id -> what it shows, in a few words (core 1.313)
    # PROVIDER_GIVES: provider id -> {"gives", "of": [types], "asks": bool}, what whoever approves a workflow naming it reads (nova/context_actions.py)
    provider_gives: dict = field(default_factory=dict)
    # what a proposed step would be refused for when it runs, per action: fn(hub, member, params) -> [(parameter, words)]
    action_checks: dict = field(default_factory=dict)
    # ACTION_SAID: what a step of an action does, in words, from its parameters (core 1.345): fn(hub, params) -> str, "" for the usual words
    action_said: dict = field(default_factory=dict)
    offers: dict = field(default_factory=dict)  # OFFERS: which records a parameter offers, and a record's fields (core 1.313)
    checks: dict = field(default_factory=dict)     # id -> fn(record, ...): a move's check that is code (problems)
    gates: dict = field(default_factory=dict)      # GATES: id -> fn(asked): what a gate that is code asks (``nova/gates.py``)
    writes: dict = field(default_factory=dict)    # id -> fn(record, ...): what a move writes, as code (a dict of fields)
    ticks: dict = field(default_factory=dict)      # "<module>.<verb>" -> {"every": seconds, "run": fn(hub, now), "name": optional words}: clock work
    upgrades: dict = field(default_factory=dict)   # id -> fn(hub, actor): None until it can run, then what it did
    outside: dict = field(default_factory=dict)    # OUTSIDE: provider id -> words: the providers whose text strangers wrote
    unread: dict = field(default_factory=dict)     # UNREAD: action id -> {params, words}: actions that may send an agent's words unread
    moved: dict = field(default_factory=dict)      # MOVED: "/pages/<module>/<name>" -> "/views/...": where a page that was there leads now
    dropped: list = field(default_factory=list)    # of a part in force: the tables it declares that Nova no longer reads (:func:`pass_over`)
    gone_pages: list = field(default_factory=list)  # and the addresses of the pages it had that lead nowhere
    routes: dict = field(default_factory=dict)     # ROUTES: "<module>.<name>" -> {"kind": "own" | "pass" | "record", ...}: an address the module answers (nova/hooks.py)
    viewers: dict = field(default_factory=dict)    # VIEWERS: "<module>.<name>" -> {"extensions", "embed", ...}: how the module shows a kind of file in a record's page
    editing: dict = field(default_factory=dict)    # EDITING: "<module>.<name>" -> {"host", "edit", ...}: the one entry that edits office files here
    agent_reads: dict = field(default_factory=dict)  # AGENT_READS: "<module>.<name>" -> fn(hub, record, file, data): a file agents are given only in part (nova/agent_reads.py)
    file_fields: dict = field(default_factory=dict)  # FILE_FIELDS: "<module>.<name>" -> fn(data, extension): a file's fields to fill in
    file_answers: dict = field(default_factory=dict)  # FILE_ANSWERS: "<module>.<name>" -> fn(hub, ref, keys): who answers them
    file_changes: dict = field(default_factory=dict)  # FILE_CHANGES: "<module>.<name>" -> fn(hub, blob, extension): the open changes' authors
    file_fill: dict = field(default_factory=dict)  # FILE_FILL: "<module>.<name>" -> {"fields", "fill"}: a record's file fields through a chat
    selfchecks: dict = field(default_factory=dict)  # SELFCHECKS: check name -> fn(ctx): a check the module adds to ``nova selfcheck``
    env: dict = field(default_factory=dict)        # ENV: "NOVA_..." -> words: an environment variable the module reads, listed in ``nova --help``
    # the same two tables as pack.py DECLARES them, read from the bytes that are hashed without running them: for the
    # checks on workflows and what owners are shown, never to dispatch (nova/web_access.py); ``built``: those a part's
    # code builds, which cannot be read while it is not run ("<part>: UNREAD")
    outside_read: dict = field(default_factory=dict)
    unread_read: dict = field(default_factory=dict)
    built: list = field(default_factory=list)
    action_params: dict = field(default_factory=dict)  # ACTION_PARAMS: action id -> its parameters (field specs), read from the pack.py's bytes
    action_outputs: dict = field(default_factory=dict)  # ACTION_OUTPUT: action id -> what it gives back (field specs), read the same way
    block_sources: dict = field(default_factory=dict)
    action_sources: dict = field(default_factory=dict)   # actions/<name>.json with its Python in <name>.py: id -> the two as one text (``_action_sources``)
    type_sources: dict = field(default_factory=dict)
    screen_sources: dict = field(default_factory=dict)
    settings_sources: dict = field(default_factory=dict)   # forms of settings, ``settings/<id>.json`` (nova/settings_forms.py)
    view_sources: dict = field(default_factory=dict)
    prompts: dict = field(default_factory=dict)      # prompts/*.json: id -> the prompt as read (``nova/prompts.py``)
    gate_sources: dict = field(default_factory=dict)
    record_sources: dict = field(default_factory=dict)    # records/<Type>/<id>.json: "Type/id" -> its fields (``nova/shipped.py``)
    record_limits: dict = field(default_factory=dict)     # "Type/id" -> the groups a shipped space is limited to (``LIMITED_TO`` in its file)
    record_additions: dict = field(default_factory=dict)  # extends/records/<Type>/<id>.json: "Type/id" -> {a list's field: rows added to it}
    events: list = field(default_factory=list)
    version: str = "0"
    kind: str = "organization"           # or "module", or "connector" (``nova/connectors.py``)
    modules: list = field(default_factory=list)   # overlay Packs (kind = "module") installed with this one
    module_sha256: str = ""          # of the code (a module's pack.py and lib/, an overlay's scripts/): written to the track at install and upgrade
    digest: str = ""                 # of every file in the module (a definition by what it says, other files by their bytes): what a second policy owner reviews
    byte_digest: str = ""            # the digest as it was taken before definitions were JSON: every file by its bytes
    actions_fn: object = None        # set by the hub: the actions in force that are records, as a step names them (``own.<id>``, or a module's ``<module>.<name>``)
    own_params_fn: object = None     # set by the hub: the parameters such an action declares (None: it is not in force)
    skills_fn: object = None         # set by the hub: the skills the organization runs now (under change control)
    types_fn: object = None          # set by the hub: the record types the organization has now
    takers_fn: object = None         # set by the hub: ``(workflow, step)``, the groups that may take a step of a workflow being checked
    requires: list = field(default_factory=list)  # modules this one builds on (a type of its points at a Document)
    requires_version: dict = field(default_factory=dict)  # the least version of each it needs ("dms>=24"): id → "24"
    extensions: dict = field(default_factory=dict)  # (kind, id) -> TOML that adds to another part's type or view
    portal: dict = field(default_factory=dict)      # [portal]: the online booking portal (``nova/portal.py``)
    models: dict = field(default_factory=dict)      # [[models.hosted]]: models off the premises, and who may use them
    internet: dict = field(default_factory=dict)    # [internet]: the agents with internet access, and what they may reach
    base: str = ""                   # an organization's (an overlay's) ``base``: the base organization; "" for a module or connector
    named_modules: dict = field(default_factory=dict)  # each module the overlay's ``modules`` list names: "overlay" (``module_reasons``)
    reaches: list = field(default_factory=list)  # a connector's: the hosts it reaches, or {"setting": name} (``nova/connectors.py``)
    asked_settings: list = field(default_factory=list)  # a connector's: the settings it declares, asked in the browser
    connectors: list = field(default_factory=list)  # Packs (kind = "connector") the overlay attaches: from outside, not in the module stack
    connector_settings: dict = field(default_factory=dict)  # the overlay's ``[connectors.<id>]`` tables: id -> settings
    requires_by: dict = field(default_factory=dict)    # module id -> the overlay whose own ``requires`` names it
    on_base: bool = False                              # an overlay standing on the base organization
    type_words: dict = field(default_factory=dict)     # the overlay's [types.<TypeId>]: key, label, plural, summary it sets on a module's type
    type_numbers: dict = field(default_factory=dict)   # the overlay's [types.<TypeId>] number: the pattern of the type's number series, by type id
    access: dict = field(default_factory=dict)         # the overlay's ``access``: lists of groups for schemes, workflows (start, exits) and the organization (``check_access``)
    replaces_types: dict = field(default_factory=dict)  # a module's or connector's [module] replaces_types: new type id -> the id it had
    hand_over: list = field(default_factory=list)      # the overlay's ``hand_over``: definitions it had that a module it requires has now (``_hand_over``)
    gives: list = field(default_factory=list)          # a module's [module] hand_over: record types it had that a module it requires has now (``_gives``)
    starts_with: dict = field(default_factory=dict)   # a module's [module] starts_with: the lists an organization with none of its own gets with it (``_starts_with``)
    asks: dict = field(default_factory=dict)          # a module's [module] internet: the outside servers and the search it asks the organization to approve (``web_access.parse_asks``)
    needs_groups: list = field(default_factory=list)   # a module's [module] needs_groups: the groups its definitions and code name, which the organization defines (``_needs_groups``)
    left_out: dict = field(default_factory=dict)       # the overlay's ``leave_out``: "workflows" / "types" / "views" -> the ids of its modules' it never installs
    settings: list = field(default_factory=list)       # the overlay's ``settings``: the groups of its own organization settings, each with a schema (``settings_schema``)
    folder_name: str = ""            # set by the hub on the copy it unpacked from its database: the overlay's folder name
    made_fn: object = None           # set by the hub: the roles and data classes made under Settings (``(roles, data_classes)``, rows of the database)

    @property
    def name(self) -> str:
        if self.folder_name:
            return self.folder_name
        for top in OVERLAYS_DIRS:
            if self.dir.parent == top.resolve():
                return self.dir.name
        return str(self.dir)

    def all_parts(self) -> list["Pack"]:
        return [self, *self.modules, *self.connectors]

    @property
    def practice(self) -> dict:  # the older name of ``organization``, for code a client wrote before the word changed
        return self.organization

    # --- lookups, across the organization and its modules
    def event_label(self, action: str) -> str | None:
        """The label a pack or module declares for an event (``[[events]]``: ``id``, ``label``), as the track names it."""
        for part in self.all_parts():
            for ev in part.events:
                if isinstance(ev, dict) and ev.get("id") == action and isinstance(ev.get("label"), str) and ev["label"].strip():
                    return ev["label"].strip()
        return None

    def role_ids(self) -> set[str]:
        return {r["id"] for p in self.all_parts() for r in p.roles} | {r["id"] for r in self.made()[0]}

    def all_data_classes(self) -> list[dict]:
        return [dc for p in self.all_parts() for dc in p.data_classes] + list(self.made()[1])

    def makes_of(self, roles) -> set[str]:
        """The schemes these groups may make records of: those whose Create list in an ``access`` section names one of them."""
        out: set[str] = set()
        for p in self.all_parts():
            for sid, lists in ((p.access or {}).get("schemes") or {}).items():
                if any(r in (lists.get("create") or []) for r in roles):
                    out.add(sid)
        return out

    def made(self) -> tuple[list[dict], list[dict]]:
        """The roles and the data classes made under Settings (proposed by one policy owner and approved by another),
        as the hub reads them from its database: ``([role rows], [data class rows])``. Empty where nothing wires one."""
        return self.made_fn() if self.made_fn else ([], [])

    def class_of(self, rtype: str) -> str | None:
        for dc in self.all_data_classes():
            if rtype in dc.get("record_types", []):
                return dc["id"]
        return None

    def record_types(self) -> list[str]:
        return [t for dc in self.all_data_classes() for t in dc.get("record_types", [])]

    def all_skills(self) -> dict:
        return {k: v for p in self.all_parts() for k, v in p.skills.items()}

    def member_types(self) -> set[str]:
        """Record types whose references name a member of the organization (``Practitioner/<member id>``)."""
        return set(self.organization.get("member_types", ["Member"])) | {"Member"}

    # --- the subjects: who or what the organization's work is about (a client and a matter; a customer and a
    # product). Each has its own pages; the first is the main one, where the top bar searches.
    @property
    def subject(self) -> dict:
        """The main subject (the first ``[[subjects]]``); ``{}`` for a module, which has none of its own."""
        return self.subjects[0] if self.subjects else {}

    @property
    def subject_type(self) -> str:
        return self.subject.get("type", "")

    def subject_decl(self, type_or_ref) -> dict | None:
        """What the organization says of a subject type (its words, its path), or None when the type is not one of its
        ``[[subjects]]`` (a type that extends Subject without being declared has the pages every record has)."""
        t = str(type_or_ref or "").split("/", 1)[0]
        return next((sd for sd in self.subjects if sd["type"] == t), None)

    def facts(self, rec: dict, today=None, is_a=None) -> dict | None:
        """The headline facts on a subject's page, when a module's or the organization's code says (``facts``); else
        None, and the core shows the type's ``fact = true`` fields. A module answers for the subject types it
        defines and the organization for the rest, so the first answer wins. ``today`` (the organization's date) and
        ``is_a`` (the hub's) go to a ``facts`` that takes them."""
        for fn in self._code_fns("facts"):
            try:
                found = fn(rec, **taken(fn, today=today, is_a=is_a))
                if found is not None:
                    return found
            except Exception:  # cosmetic, like summaries
                pass
        return None

    @property
    def names_records(self) -> bool:
        """Whether any module's or the organization's code names records (:meth:`summarize`)."""
        return bool(self._code_fns("summarize"))

    def summarize(self, rec: dict, is_a=None) -> str | None:
        """A record's name, when a module's or the organization's code gives one (``summarize``); else None, and the
        core names it from its type's ``title``. ``is_a`` (the hub's) goes to a ``summarize`` that takes it."""
        for fn in self._code_fns("summarize"):  # a module summarizes its own types; the organization the rest
            try:
                text = fn(rec, **taken(fn, is_a=is_a))
                if text:
                    return text
            except Exception:  # a summary is cosmetic; never let it break a page
                pass
        return None

    def _code_fns(self, name: str) -> list:
        """The ``facts`` or ``summarize`` functions of the code, each module's first, then the organization's own: its
        pack's code, and the scripts of an overlay (a script may define either one)."""
        fns = []
        for part in [*self.modules, self]:
            fn = getattr(part.module, name, None) if part.module else None
            if fn:
                fns.append(fn)
        for script in vars(self.scripts).values() if self.scripts is not None else ():
            fn = getattr(script, name, None)
            if callable(fn):
                fns.append(fn)
        return fns

    def step_takers(self, step) -> list[str]:
        """The groups that take a step's work, as the organization's files say (``access``): the groups its exits list,
        and the Move list of its workflow's record type for an exit that lists none (``assign_to`` does not change
        it). A hub asks its own tuples instead (``Hub.work_takers``)."""
        wid, exits = getattr(step, "workflow", ""), getattr(step, "exits", None) or []
        if not wid or not exits or step.kind not in ("task", "gate"):
            return []
        access = self.access or {}
        listed = ((access.get("workflows") or {}).get(wid) or {}).get("exits") or {}
        own = {e: list(listed.get(e) or []) for e in exits}
        groups = [g for e in exits for g in own[e]]
        if not all(own.values()):
            groups += self._move_list(wid)
        return list(dict.fromkeys(groups))

    def _move_list(self, wid: str) -> list[str]:
        """The Move list of the scheme of the record type workflow ``wid`` is about, as ``access`` says it."""
        rtype = None
        for p in self.all_parts():
            if wid in p.workflow_sources:
                rtype = remarks.loads(p.workflow_sources[wid]).get("record")
        if not rtype:
            return []
        if self.__dict__.get("_type_schemes") is None:
            from . import schema
            try:
                types = schema.parse_all({tid: src for p in self.all_parts() for tid, src in p.type_sources.items()})
            except Exception:  # noqa: BLE001 - types that do not read are refused where they are read
                types = {}
            self.__dict__["_type_schemes"] = {tid: rt.data_class for tid, rt in types.items()}
        scheme = self.__dict__["_type_schemes"].get(rtype)
        return list((((self.access or {}).get("schemes") or {}).get(scheme) or {}).get("move") or [])

    def knows_action(self, name: str) -> bool:
        """Whether a workflow step may name this action: a core action, one in a part's code, or one in force that is a record."""
        from .engine import core_actions
        if name in core_actions(self) or name in self.actions:
            return True
        return bool(self.actions_fn) and name in self.actions_fn()

    def is_written(self, name: str | None) -> bool:
        """Whether a step that names this action names one that is a record (``nova/actions.py``), not one in the code of the core or of a part:
        the organization's own by how it begins, a module's by its being in force. (``Hub.action_is_written``: or having been.)"""
        from .engine import CORE_ACTIONS
        return bool(name) and (name.startswith("own.") or name not in CORE_ACTIONS and bool(self.actions_fn) and name in self.actions_fn())

    def knows_provider(self, name: str) -> bool:
        """Whether a step may read or warn with this data provider: a core one or a part's."""
        from .engine import CORE_PROVIDERS
        return name in CORE_PROVIDERS or name in self.providers

    def missing_names(self, wf) -> list[tuple[str, str, str]]:
        """``(where, kind, name)`` for each action, data provider and start guard ``wf`` names that nothing loaded gives:
        ``where`` is "step <id>", "on_cancel <id>" or "its start", ``kind`` "action", "provider" or "guard"."""
        out = []
        if wf.start_guard and wf.start_guard not in self.guards:
            out.append(("its start", "guard", wf.start_guard))
        if wf.start_note and wf.start_note not in self.guards:
            out.append(("its start", "guard", wf.start_note))
        for where, steps in (("on_cancel", wf.on_cancel), ("step", wf.steps)):
            for s in steps:
                if s.action and not self.knows_action(s.action):
                    out.append((f"{where} {s.id}", "action", s.action))
                if s.through and not self.knows_action(s.through.action):
                    out.append((f"{where} {s.id}", "action", s.through.action))
                names = [c[9:] for c in s.context if c.startswith("provider:")] + [w for w in s.warns() if not w.startswith("action:")] \
                    + ([s.subtasks[9:]] if s.subtasks else [])
                out += [(f"{where} {s.id}", "provider", n) for n in names if not self.knows_provider(n)]
        return out

    def action_param_specs(self, action: str) -> tuple[list | None, bool]:
        """``(parameters, open)`` an action declares (field specs; ``open``: any other name is kept too), or ``(None,
        False)`` when it declares none (it stays unchecked)."""
        from .engine import CORE_ACTION_OPEN, CORE_ACTION_PARAMS
        if action in CORE_ACTION_PARAMS:
            return CORE_ACTION_PARAMS[action], action in CORE_ACTION_OPEN
        got = self.action_params.get(action)
        if self.own_params_fn and self.is_written(action):
            own = self.own_params_fn(action)
            if isinstance(got, list):   # a version of a module's action: what the module declares of its parameters holds, with any it adds
                return [*got, *(f for f in own or () if f["name"] not in {g.get("name") for g in got})], False
            return own, False
        return (got, False) if isinstance(got, list) else (None, False)

    def _param_problems(self, step, where: str, wf=None) -> list[str]:
        """What a step gives its action that the action's declared parameters refuse: a name it does not have, one it
        needs and is not given, a literal of the wrong type. A value that holds ``{{...}}`` is filled in when the step runs
        and passes. An action that declares nothing is not checked."""
        from .fields import given_problem, param_literal_problem
        from .workflows import answering_work
        literal_problem = given_problem if self.is_written(step.action) and step.action not in self.action_params else param_literal_problem
        specs, is_open = self.action_param_specs(step.action) if step.action else (None, False)
        if specs is None:
            return []
        params = step.params or {}
        by_name = {sp["name"]: sp for sp in specs}
        problems = []
        if not is_open:
            for k in params:
                if k not in by_name:
                    problems.append(f"{where}: {step.action} has no parameter {k!r} (parameters: "
                                    f"{', '.join(by_name) or 'none'})")
        for sp in specs:
            if sp.get("required") and sp["name"] not in params and sp.get("default") is None:
                problems.append(f"{where}: {step.action} needs its parameter {sp['name']!r}: {sp.get('label') or sp['name']}")
        for k, v in params.items():
            why = literal_problem(by_name[k], v) if k in by_name else None
            if why:
                problems.append(f"{where}: {step.action}: {why}")
            if wf is not None and by_name.get(k, {}).get("who_did") and v not in (None, "") and not answering_work(v, wf):
                problems.append(f"{where}: {step.action}: {k} says who answered, so it is exactly {{{{<work>.by}}}} of a work of this "
                                f"workflow, or is left out: Nova says who answered, never a workflow's own words")
        return problems

    def known_actions(self) -> str:
        """Every action a step may name, in a list for a message: the core's, those in the parts' code and those in force that are records."""
        from .engine import core_actions
        return ", ".join(sorted({*core_actions(self), *self.actions, *(self.actions_fn() if self.actions_fn else ())}))

    def check_workflow(self, wf) -> list[str]:
        """Pack-level checks of a parsed workflow (groups, skills, actions, schemes exist)."""
        from . import schema
        problems = []
        roles = self.role_ids()
        classes = {dc["id"] for dc in self.all_data_classes()}
        skills = self.skills_fn() if self.skills_fn else self.all_skills()
        types = self.types_fn() if self.types_fn else set(self.record_types())
        problems += _every_type_problems(wf)
        for meaning, said in ((getattr(wf, "shape", None) or {}).get("signers") or {}).items():
            problems += [f"signatures: {meaning!r}: there is no group {r!r} (groups: {', '.join(sorted(roles))})"
                         for r in said["roles"] if r != "everyone" and r not in roles]
        if wf.record and wf.record != "Record" and wf.record not in types:
            problems.append(f"record: {wf.record!r} is not a record type of this organization. {schema.TYPE_FIRST}")
        if getattr(wf, "deadline_escalate_to", None) and wf.deadline_escalate_to not in roles:
            problems.append(f"deadline: there is no group {wf.deadline_escalate_to!r} (groups: {', '.join(sorted(roles))})")
        for r in getattr(wf, "cancel_by", None) or []:
            if r not in roles:
                problems.append(f"cancel_by: there is no group {r!r} (groups: {', '.join(sorted(roles))})")
        if getattr(wf, "start_guard", None) and wf.start_guard not in self.guards:
            problems.append(f"trigger.start_guard: there is no guard {wf.start_guard!r} (a pack.py's GUARDS names "
                            f"it)")
        if getattr(wf, "start_note", None) and wf.start_note not in self.guards:
            problems.append(f"trigger.start_note: there is no guard {wf.start_note!r} (a pack.py's GUARDS names it)")
        for s in getattr(wf, "on_cancel", None) or []:
            if s.action and not self.knows_action(s.action):
                problems.append(f"on_cancel {s.id}: there is no action {s.action!r}{_own_first(s.action)} (actions: {self.known_actions()})")
            problems += self._param_problems(s, f"on_cancel {s.id}", wf)
        given = {f["name"] for f in wf.inputs}
        for s in wf.steps:
            if t := s.through:   # (what it goes through is an action a step names, with its parameters)
                if not self.knows_action(t.action):
                    problems.append(f"step {s.id}: there is no action {t.action!r}{_own_first(t.action)} (actions: {self.known_actions()})")
                problems += self._param_problems(t, f"step {s.id}: through", wf)
            for r in (s.escalate_to, s.people_role, *s.reassign_by):
                if r and r not in roles:
                    problems.append(f"step {s.id}: there is no group {r!r} (groups: {', '.join(sorted(roles))})")
            if s.kind == "task" and s.assign_to and (s.escalate_to or s.people_role) and not (self.takers_fn(wf, s) if self.takers_fn else self.step_takers(s)):
                problems.append(f"step {s.id}: a task given to one person (assign_to) that no group may take (its ways out "
                                f"list none, and the Move list of its record type is empty): nobody takes it over, so it has no "
                                f"escalate_to or people_role")
            if s.skill and s.skill not in skills:
                problems.append(f"step {s.id}: there is no skill {s.skill!r}. One of your organization's own is approved before the workflow that names it.")
            for f in s.fields:
                for r in f.get("roles") or []:
                    if r not in roles:
                        problems.append(f"step {s.id}: field {f['name']}: there is no group {r!r} (groups: "
                                        f"{', '.join(sorted(roles))})")
            if s.action and not self.knows_action(s.action):
                problems.append(f"step {s.id}: there is no action {s.action!r}{_own_first(s.action)} (actions: {self.known_actions()})")
            problems += self._param_problems(s, f"step {s.id}", wf)
            for c in s.context:
                if c.startswith("record:"):
                    if c[7:] not in classes and not (c[7:].startswith(field_lines.PREFIX)   # (a field's own class: the hub
                                                     and c[7:].removeprefix(field_lines.PREFIX).partition(".")[0] in types):   # asks for the field)
                        problems.append(f"step {s.id}: context {c!r}: there is no scheme {c[7:]!r}")
                elif c.startswith("file:"):
                    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", c[5:]):
                        problems.append(f"step {s.id}: context {c!r}: file: names an attachment field of the run's "
                                        f"record, e.g. file:document")
                    elif not any(x.startswith("record:") and not x[7:].startswith(field_lines.PREFIX) for x in s.context):
                        problems.append(f"step {s.id}: context {c!r}: say the scheme the run's record is read in "
                                        f"too (record:<scheme>): the file is that record's")
                elif c.startswith("input."):   # else whoever does the work is shown an empty line for it
                    if c[6:].split(".")[0] not in given:
                        problems.append(f"step {s.id}: context {c!r}: the start form has no field {c[6:].split('.')[0]!r}"
                                        + (f" (it has {', '.join(sorted(given))})" if given else " (it asks nothing)"))
                elif c.startswith("action:"):   # (whether there is such an action: ``context_actions.problems``)
                    if not actions_ids.BROUGHT.fullmatch(c[len("action:"):]) or c.startswith("action:provider."):
                        problems.append(f'step {s.id}: context {c!r}: an action that shows a step is named "action:own.<id>", or a module\'s '
                                        f'"action:<module>.<id>"')
                elif c.startswith("provider:"):
                    name = c[9:]
                    if not self.knows_provider(name):
                        problems.append(f"step {s.id}: context {c!r}: there is no provider {name!r}")
            for n in s.warns():
                if not n.startswith("action:"):
                    if not self.knows_provider(n):
                        problems.append(f"step {s.id}: warn {n!r}: there is no provider {n!r}")
                elif not actions_ids.BROUGHT.fullmatch(n[len("action:"):]) or n.startswith("action:provider."):
                    problems.append(f'step {s.id}: warn {n!r}: an action that warns is named "action:own.<id>", or a module\'s "action:<module>.<id>"')
            if s.subtasks and not self.knows_provider(s.subtasks[9:]):
                problems.append(f"step {s.id}: subtasks of {s.subtasks!r}: there is no provider {s.subtasks[9:]!r}")
        return problems


SKILL_ID = re.compile(r"[a-z][a-z0-9\-]*")
# every key a skill may hold (``practice_rules`` and ``chat`` are earlier overlays': read, the first renamed, the second ignored)
SKILL_KEYS = {"id", "title", "instructions", "output", "reading", "organization_rules", "check", "practice_rules", "chat"}


def parse_skill(source: str) -> Skill:
    """A skill: what an agent is told to do, and the shape of its answer (``kind = "skill"`` under change control). It is written as
    Markdown with its settings on top (``nova/text_files.py``) or as JSON, and is the same skill either way.
    ``organization_rules = false``: its work touches nothing the organization's own rules for its agents (``agent_rules``,
    written for its trade) are about, so they are not said to it: a module that no one trade owns says so for its
    skills, or an agent would carry a trade's words into work that has none. (A ``chat`` key an older skill carries is
    ignored.)"""
    from .workflows import DefinitionError

    try:
        s = remarks.loads(source)
    except remarks.TextError as exc:
        known = remarks.is_json(source) or not remarks.is_toml(source)
        raise DefinitionError([f"The skill is {exc}" if known else "The skill is neither Markdown with its settings on top (a line of ---, "
                               "the settings as name: value, another line of ---, then the instructions) nor JSON"]) from None
    if "practice_rules" in s and "organization_rules" not in s:  # the older name of the key, in a skill kept as written
        s["organization_rules"] = s.pop("practice_rules")
    problems = []
    for k in s:  # a key nobody reads is a typo that would be quietly ignored
        if k not in SKILL_KEYS:
            near = difflib.get_close_matches(str(k), sorted(SKILL_KEYS - {"practice_rules", "chat"}), n=1)
            problems.append(f'unknown key "{k}"' + (f' (did you mean "{near[0]}"?)' if near else ""))
    sid = str(s.get("id", ""))
    if not SKILL_ID.fullmatch(sid) or sid == "new":
        problems.append("id: give the skill an id of lower-case letters, digits and dashes")
    if not str(s.get("instructions", "")).strip():
        problems.append("instructions: say what the agent is to do")
    problems += [q for spec in s.get("output", []) for q in check_spec(spec)]
    seen: set = set()
    for spec in s.get("output", []):  # two answers of one name: the later would quietly replace the first
        name = spec.get("name") if isinstance(spec, dict) else None
        if name in seen:
            problems.append(f"output: {name!r} is the name of more than one answer; each is named once")
        seen.add(name)
    reading, more = parse_reading(s.get("reading"), s.get("output", []))
    problems += more
    if not isinstance(s.get("organization_rules", True), bool):
        problems.append("organization_rules: true or false")
    check = s.get("check")
    if check is not None and not (isinstance(check, str) and (actions_ids.ID.fullmatch(check) or actions_ids.BROUGHT.fullmatch(check))
                                  and not check.startswith(actions_ids.PREFIX)):
        problems.append("check: the id of the action that checks an agent's answer")
    if problems:
        raise DefinitionError(problems)
    return Skill(id=sid, title=str(s.get("title", sid)), instructions=str(s.get("instructions", "")).strip(),
                 output=[normalize(f) for f in s.get("output", [])], source=source, reading=reading,
                 organization_rules=s.get("organization_rules", True), check=check)


READ_KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


def parse_reading(r, output: list) -> tuple[dict | None, list[str]]:
    """A skill's ``[reading]``: how a picture its step carries is read, by the agent's reading model (its profile's
    ``reading_model``), before the step is answered from what was read. ``words``: the output field (text) the
    picture's words go in, as read; the answering model does not write it. ``[[reading.form]]``: a kind of document,
    known by its words (``says``: any of these, whole, in any case), and the ``fields`` read from a picture of one
    (each a key the reading model fills, named for what it holds: ``box_14_employment_income``). Its ``answer``: the
    output fields given as read, which the answering model is not asked: an output takes one field's value
    (``amount = "box_14_employment_income"``), and a text output takes a line, ``label: value``, for each of its
    fields that was read (``boxes = { "16" = "box_16_cpp" }``). Its ``always``: the fields every document of the form
    has (a T4's boxes 24 and 26), each of which, not read with the rest, is asked for again, alone (a reading model
    asked many keys at once leaves some out; asked again for all it left out, it fills boxes the document does not
    have). A picture whose words are no form's is answered from its words alone. ``(reading, problems)``."""
    if r is None:
        return None, []
    if not isinstance(r, dict):
        return None, ["reading: a table, with words and its forms"]
    problems = []
    extra = sorted(set(r) - {"words", "form"})
    if extra:
        problems.append(f"reading holds words and form, not {', '.join(extra)}")
    words = r.get("words")
    kinds = {str(f.get("name")): f.get("type") for f in output if isinstance(f, dict)}
    if words is not None and kinds.get(str(words)) != "text":
        problems.append(f"reading.words: {words!r} is not a text field of the skill's output")
    forms = []
    for i, f in enumerate(r.get("form") or []):
        says = f.get("says") if isinstance(f, dict) else None
        keys = f.get("fields") if isinstance(f, dict) else None
        if not isinstance(f, dict) or sorted(set(f) - {"says", "fields", "answer", "always"}):
            problems.append(f"reading.form {i + 1}: says, fields, answer and always, nothing else")
            continue
        if not says or not isinstance(says, list) or not all(isinstance(w, str) and w.strip() for w in says):
            problems.append(f"reading.form {i + 1}: says is a list of the words a document of this form has")
        if not keys or not isinstance(keys, list) or not all(isinstance(k, str) and READ_KEY.fullmatch(k)
                                                             for k in keys) or len(set(keys)) != len(keys):
            problems.append(f"reading.form {i + 1}: fields is a list of keys (letters, digits and _), each once")
            continue
        answer, before = f.get("answer") or {}, len(problems)
        if not isinstance(answer, dict):
            problems.append(f"reading.form {i + 1}: answer is a table of the output fields given as read")
            answer = {}
        for name, src in answer.items():
            if name not in kinds or name == words:
                problems.append(f"reading.form {i + 1}: answer.{name} is not a field of the skill's output (its "
                                f"words go in {words})" if name == words and words else
                                f"reading.form {i + 1}: answer.{name} is not a field of the skill's output")
            elif isinstance(src, str) and src in keys:
                continue
            elif (isinstance(src, dict) and src and kinds[name] == "text"
                  and all(isinstance(k, str) and k.strip() and v in keys for k, v in src.items())):
                continue
            else:
                problems.append(f"reading.form {i + 1}: answer.{name} names one of the form's fields, or (a text "
                                f"field) its lines, each label naming one")
        always = f.get("always") or []
        if not isinstance(always, list) or not all(isinstance(k, str) and k in keys for k in always):
            problems.append(f"reading.form {i + 1}: always lists some of its fields, the ones every such document has")
        if len(problems) == before:
            forms.append({"says": [w.strip() for w in says], "fields": list(keys),
                          "answer": {k: (dict(v) if isinstance(v, dict) else v) for k, v in answer.items()},
                          **({"always": list(always)} if always else {})})
    if not words and not forms and not problems:
        problems.append("reading: name the field its words go in (words), a form to read, or both")
    return ({"words": str(words) if words else None, "forms": forms} if not problems else None), problems


def reading_form(reading: dict | None, words: str) -> dict | None:
    """The first of a reading's forms whose words (``says``) the picture's words have, whole and in any case."""
    for f in (reading or {}).get("forms") or []:
        if any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", words or "", re.I) for w in f["says"]):
            return f
    return None


def _code(code_dir: Path) -> dict[str, bytes] | None:
    """A pack's code, as bytes by path: ``pack.py``, and each ``lib/<name>.py`` (none without a pack.py)."""
    libs = sorted((code_dir / "lib").glob("*.py")) if (code_dir / "lib").is_dir() else []
    if not (code_dir / "pack.py").exists():
        if libs:
            raise ValueError(f"{code_dir.name}: lib/ holds more of a pack.py's code, and there is no pack.py")
        return None
    out = {"pack.py": (code_dir / "pack.py").read_bytes()}
    for p in libs:
        if not p.stem.isidentifier() or p.stem.startswith("_"):
            raise ValueError(f"{code_dir.name}: lib/{p.name}: a module's name is a Python name, not starting with _")
        out[f"lib/{p.name}"] = p.read_bytes()
    return out


def code_sha256(code: dict[str, bytes] | None) -> str:
    """One hash over a pack's code: pack.py's own sha256 when it is the whole of it (so a pack that adds no lib/ keeps
    the hash it was installed with), else over every file's path and bytes."""
    if not code:
        return ""
    if list(code) == ["pack.py"]:
        return hashlib.sha256(code["pack.py"]).hexdigest()
    h = hashlib.sha256()
    for path in sorted(code):
        h.update(path.encode() + b"\0" + code[path] + b"\0")
    return h.hexdigest()


SOURCE = "__nova_source__"   # in the namespace of a package's code: the bytes it was run from


def code_of(fn) -> str | None:
    """The source of one function of a loaded package (a module's, a connector's or an overlay's), from the bytes that were run and never
    from disk; a wrapper that says what it wraps (``functools.wraps``) is read through. None for anything else."""
    fn = inspect.unwrap(fn)
    code, source = getattr(fn, "__code__", None), getattr(fn, "__globals__", {}).get(SOURCE)
    if code is None or source is None:
        return None
    lines = io.StringIO(source.decode("utf-8", "replace"), newline=None).readlines()
    return textwrap.dedent("".join(inspect.getblock(lines[code.co_firstlineno - 1:])))


def function_in(folder, fn) -> tuple[str | None, bool]:
    """``(the source of the function that ``fn`` is, as the package in ``folder`` has it, whether any of its code differs from what runs)``,
    read and not run. It is found by its name, in the file of the same name where two have it; None where there is no one such."""
    fn = inspect.unwrap(fn)
    here = getattr(fn, "__code__", None)
    try:
        code = _code(Path(folder)) or {}
    except (OSError, ValueError):
        return None, True
    differs = getattr(fn, "__globals__", {}).get(SOURCE) not in code.values()
    found = []
    for path, raw in code.items():
        text = raw.decode("utf-8", "replace")
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError):
            continue
        lines = io.StringIO(text, newline=None).readlines()
        for node in tree.body:
            if here is not None and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == here.co_name:
                first = min([node.lineno, *(d.lineno for d in node.decorator_list)])
                found.append((path, textwrap.dedent("".join(lines[first - 1:node.end_lineno]))))
    if len(found) > 1:
        found = [x for x in found if Path(x[0]).name == Path(here.co_filename).name]
    return (found[0][1] if len(found) == 1 else None), differs


def _load_module(pack_dir: Path, pack_id: str, code: dict[str, bytes] | None = None):
    """Run a pack's code. ``code``: the bytes that were hashed (``_code``), so what runs is exactly what was checked:
    each ``lib/<name>.py`` first, in name order, then pack.py."""
    code = _code(pack_dir) if code is None else code
    if not code:
        return None
    name = f"nova_pack_{pack_id.replace('-', '_')}"
    mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location(name, pack_dir / "pack.py"))
    lib = types.SimpleNamespace()
    for path in sorted(p for p in code if p != "pack.py"):
        stem = path[len("lib/"):-len(".py")]
        part = importlib.util.module_from_spec(importlib.util.spec_from_file_location(f"{name}_{stem}",
                                                                                     pack_dir / path))
        part.__dict__.update({SOURCE: code[path]}, pack=mod, lib=lib)
        setattr(lib, stem, part)
        exec(compile(code[path], str(pack_dir / path), "exec"), part.__dict__)
    mod.__dict__.update({SOURCE: code["pack.py"]}, lib=lib)
    exec(compile(code["pack.py"], str(pack_dir / "pack.py"), "exec"), mod.__dict__)
    return mod


# The first part of every address the core serves: a subject's path is none of these (``/clients`` is the pack's to
# name, ``/records`` is not). tests/test_neutral_pack.py holds this to the web app's routes.
TOP_SEGMENTS = frozenset({
    "", "access", "actions", "all-work", "api", "blocks", "board", "connectors", "create", "define", "items", "listed", "login", "logout", "me", "modules", "notices",
    "outbox", "panel", "records", "runs", "schedule", "settings", "setup", "start", "static", "team", "track", "views",
    "workflows", "your-work", "oidc", "mcp", "oauth", ".well-known", "chat", "agents", "pages", "organization", "search", "learn",
    "asks", "specification-sets", "specification-sets-copy"})
SUBJECT_KEYS = {"type", "label", "plural", "path", "icon", "registered_event", "register_label", "search_hint"}
SUBJECT_ICONS = ("people", "records", "list", "board", "team", "module")


def _subjects(doc: dict, kind: str = "organization") -> list[dict]:
    """Who and what the organization's work is about. The pack says so (``[[subjects]]``, each with ``type = "Matter"``,
    ``"Client"``, ``"Product"``): the core assumes no profession, and not that there is only one, or any: an organization
    whose work is not about a person or a thing names none (a team that only keeps documents, for one), and its records are found at
    ``/records``."""
    import difflib
    if "subject" in doc:
        raise ValueError("pack.json: [subject] is written [[subjects]] (an organization may have several; the first is "
                         "the main one)")
    rows = doc.get("subjects", [])
    if kind != "organization":
        if rows:
            raise ValueError(f"{UNIT_FILES[kind]}: a {kind} adds to an organization; the organization's [[subjects]] say who its work "
                             "is about")
        return []
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("pack.json: [[subjects]] is a list of tables, each with the type (extending the core's "
                         "Subject) that the organization's work is about; an organization whose work is about no "
                         "one thing names none")
    out = []
    for s in rows:
        t = s.get("type")
        if not t or not isinstance(t, str):
            raise ValueError("pack.json: [[subjects]] type is required (a record type that extends the core's Subject)")
        for k in sorted(set(s) - SUBJECT_KEYS):
            near = difflib.get_close_matches(k, sorted(SUBJECT_KEYS), 1)
            raise ValueError(f"pack.json: [[subjects]] {t}: unknown key {k!r}"
                             + (f" (did you mean {near[0]!r}?)" if near else ""))
        label = str(s.get("label", t))
        sd = {"type": t, "label": label, "plural": str(s.get("plural", label + "s")),
              "path": str(s.get("path", (label + "s").lower().replace(" ", "-"))),
              "icon": str(s.get("icon", "people")),
              "registered_event": str(s.get("registered_event", f"{t.lower()}.registered")),
              "register_label": str(s.get("register_label", f"Start {label.lower()} intake")),
              "search_hint": str(s.get("search_hint", "name or number"))}
        if not re.fullmatch(r"[a-z][a-z0-9-]*", sd["path"]):
            raise ValueError(f"pack.json: [[subjects]] {t}: path {sd['path']!r} is lower-case letters, digits and "
                             "dashes (it is part of an address)")
        if sd["path"] in TOP_SEGMENTS:
            raise ValueError(f"pack.json: [[subjects]] {t}: /{sd['path']} is an address of the hub's own; give it "
                             "another path")
        if sd["icon"] not in SUBJECT_ICONS:
            raise ValueError(f"pack.json: [[subjects]] {t}: icon is one of {', '.join(SUBJECT_ICONS)}")
        for other in out:
            for k in ("type", "path"):
                if other[k] == sd[k]:
                    raise ValueError(f"pack.json: [[subjects]]: two subjects have the {k} {sd[k]!r}")
        out.append(sd)
    return out


def subjects_from_pinned(old: dict) -> list[dict]:
    """The ``[[subjects]]`` an organization's pinned ``subject`` (the one subject a hub put into force before an organization
    could name several) reads as: the same type, words and path; what it never said is the default."""
    if not isinstance(old, dict):
        raise ValueError("a pinned subject is a table")
    return _subjects({"subjects": [old]})


def _sources(d: Path) -> dict[str, str]:
    out = {}
    for p in definitions.files(d):
        src = remarks.read(p)
        out[str(remarks.loads(src)["id"])] = src
    return out


def _action_sources(d: Path) -> dict[str, str]:
    """The actions a directory holds, each as the one text it is kept and approved as: ``<name>.json`` says what the action is, and
    ``<name>.py`` beside it is its Python (``nova/actions.py``)."""
    out, code = {}, {p.stem: p for p in sorted(d.glob("*.py"))} if d.is_dir() else {}
    for p in definitions.files(d):
        doc = remarks.raw(remarks.read(p))
        if "code" in doc or p.stem not in code:
            raise ValueError(f"actions/{p.name}: its Python is written in {p.stem}.py beside it" + (
                ", not under code" if "code" in doc else ", and there is no such file"))
        out[str(doc.get("id"))] = remarks.dumps({**doc, "code": code.pop(p.stem).read_text(encoding="utf-8")})
    if code:
        raise ValueError(f"actions/{next(iter(code))}.py: what the action is called, reads and changes is written in {next(iter(code))}.json "
                         f"beside it, and there is no such file")
    return out


def unnamed_actions(actions, workflows) -> list[str]:
    """The ids among ``actions`` that no step of these ``workflows`` (texts, a module's own and what it adds to another's) names: nothing runs
    one of those, whatever it does. An organization's own workflow may name it, so it is pointed out, never refused."""
    named, todo = set(), [remarks.loads(text) for text in workflows]
    while todo:
        x = todo.pop()
        if isinstance(x, dict) and isinstance(x.get("action"), str):
            named.add(x["action"])
        todo += [v for v in (x.values() if isinstance(x, dict) else x) if isinstance(v, (dict, list))]
    return sorted(set(actions) - named)


class ModuleChanged(ValueError):
    """A module's pack.py is not the code that was installed: it is not run until someone upgrades to it."""


EXTENDS = {"types": "type", "views": "view", "workflows": "workflow"}


def _extensions(d: Path) -> dict:
    """``extends/types/<Type>.json``, ``extends/views/<view>.json`` and ``extends/workflows/<id>.json``: fields,
    signatures, lifecycle moves, columns, widgets, or a workflow's states and edges (``[[state]]``, ``[[edge]]``; work
    on a state it has, ``[[state]] state = "<id>"`` with ``[[state.work]]``; automations on an edge it has,
    ``[[edge]] edge = "<id>"`` with ``[[edge.do]]``: ``nova/states.py``) a module adds to a definition another
    part of the organization owns. An organization changes or removes what others own through change control. Only additions:
    every value is a list of tables (``[[field]]``, ``[[lifecycle.transition]]``), appended to what the organization has."""
    out = {}
    for sub, kind in EXTENDS.items():
        for p in definitions.files(d / "extends" / sub):
            src = remarks.read(p)
            doc = remarks.loads(src)
            if definitions.marks(remarks.raw(src)):
                raise ValueError(f"extends/{sub}/{p.name}: added_by is the hub's mark on what a module adds; a module's "
                                 f"file does not write it")
            def additions(v):
                return isinstance(v, list) and all(isinstance(x, dict) for x in v)
            def link_table(k, v):  # a type's [links]: links.budget = ["Document"], or one with its own table
                return kind == "type" and k == "links" and isinstance(v, dict) and v and all(
                    isinstance(x, dict) or (isinstance(x, list) and all(isinstance(t, str) for t in x)) for x in v.values())
            def also_table(k, v):  # a type's [also]: keys the type leaves unset (active, workflow, lifecycle...)
                return kind == "type" and k == "also" and isinstance(v, dict) and bool(v)
            bad = [k for k, v in doc.items()
                   if not (additions(v) or link_table(k, v) or also_table(k, v)
                           or (isinstance(v, dict) and v and all(additions(x) for x in v.values())))]
            if kind == "workflow":
                bad += [k for k in doc if k not in ("state", "edge") and k not in bad]
            if bad:
                raise ValueError(f"extends/{sub}/{p.name}: only adds lists of tables ([[field]], [[state]], "
                                 f"[[edge]], [[lifecycle.transition]]...), not {', '.join(bad)}")
            out[(kind, p.stem)] = src
    return out


RECORD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,63}")
LIMITED_TO = "@limited_to"   # in a record's file: the groups a space is limited to from the start (no field is called so)


def _records(d: Path, adds: bool = False) -> dict[str, dict]:
    """``records/<Type>/<id>.json``: the fields of each record the part ships, by "Type/id" (``nova/shipped.py``). ``adds``:
    ``extends/records/<Type>/<id>.json``, rows for lists of a record another part ships."""
    out, where = {}, "extends/records" if adds else "records"
    for folder in sorted(p for p in (d / where).iterdir() if p.is_dir()) if (d / where).is_dir() else []:
        for p in definitions.files(folder):
            what, doc = f"{where}/{folder.name}/{p.name}", remarks.loads(remarks.read(p))
            if not RECORD_ID.fullmatch(p.stem):
                raise ValueError(f"{what}: a record's id is letters, digits, dots and dashes, at most 64")
            if own := sorted({"id", "resourceType", "meta"} & set(doc)):
                raise ValueError(f"{what}: it holds the record's fields only, not {', '.join(own)}: the file's name is the record's id "
                                 f"and its folder the type")
            if adds and (not doc or not all(isinstance(v, list) and v for v in doc.values())):
                raise ValueError(f"{what}: only adds rows to lists the record has ({{\"<field>\": [...]}})")
            if LIMITED_TO in doc:
                groups = doc[LIMITED_TO]
                if adds:
                    raise ValueError(f"{what}: who may see a record is said by the part that ships it, not by one that adds to it ({LIMITED_TO})")
                if not (isinstance(groups, list) and groups and all(isinstance(g, str) and g and ":" not in g for g in groups)):
                    raise ValueError(f"{what}: {LIMITED_TO} is a list of groups by their ids: nobody is named one by one")
                if "everyone" in groups:
                    raise ValueError(f"{what}: {LIMITED_TO} does not take everyone, which is no limit: leave it out")
            out[f"{folder.name}/{p.stem}"] = doc
    return out


def _shipped_records(layers: list[Path]) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """The records the layers of a part ship, as ``_records`` reads them, and beside them the groups each that says so is limited to. A later
    layer that says none keeps an earlier one's: one file in place of another opens nothing."""
    out, limited = {}, {}
    for d in layers:
        for ref, doc in _records(d).items():
            if LIMITED_TO in doc:
                limited[ref] = list(dict.fromkeys(doc.pop(LIMITED_TO)))
            out[ref] = doc
    return out, limited


def _check_copied_limits(pack, kind: str) -> None:
    """A space that an action of a module or a connector makes takes the limit (``limits_from``) only of a space the same part ships with
    one, named ``Type/<the record's id>``: nobody approves which space a name means, as a person does for their own action's."""
    for aid, src in sorted(pack.action_sources.items()):
        try:
            named = remarks.loads(src).get("limits_from")
        except (ValueError, AttributeError):
            continue   # refused where the action is read
        if other := [x for x in named if x not in pack.record_limits] if isinstance(named, list) else []:
            raise ValueError(f"{kind} {pack.id}: action {aid}: limits_from names only a space the {kind} ships with a limit "
                             f"({LIMITED_TO}), as Type/id: not {', '.join(map(str, other))}")


def _merged_ext(layers: list[Path]) -> dict:
    return {k: v for d in layers for k, v in _extensions(d).items()}


def base_requires() -> list[str]:
    """The modules the base organization requires, so that every organization has them, by id."""
    doc = remarks.loads(remarks.read(definitions.unit_file(find_base(), "base")))
    return [parse_require("the base organization", r)[0] for r in doc.get("requires") or []]


def module_folder(mid: str) -> Path | None:
    """The folder of the module of that name that came with this Nova: in the modules directory in use, else, for one the base
    organization requires, beside the base organization, which it ships with (``NOVA_MODULES`` may name a directory without it)."""
    if definitions.has_unit_file(MODULES_DIR / mid, "module"):
        return MODULES_DIR / mid
    from .connectors import SHIPPED_DIR
    if definitions.has_unit_file(SHIPPED_DIR / mid, "connector"):
        return SHIPPED_DIR / mid
    beside = Path(BASE_DIR).resolve().parent / "modules" / mid
    return beside if definitions.has_unit_file(beside, "module") and mid in base_requires() else None


def find(name_or_path: str, kind: str = "organization") -> Path:
    """An organization (an overlay) by path, or by name in the overlays directories (a name in two is refused, never one
    picked); a module by path or by name in the modules."""
    p = Path(name_or_path)
    marker = UNIT_STEMS[kind]
    if definitions.has_unit_file(p, marker):
        return p.resolve()
    if kind == "organization":
        seen = {(top / name_or_path).resolve(): top for top in OVERLAYS_DIRS
                if definitions.has_unit_file(top / name_or_path, marker)}
        if len(seen) > 1:
            raise ValueError(f"{name_or_path} is found in more than one place ({', '.join(map(str, seen.values()))}): "
                             f"a name is kept by one only; pass the path of the one meant")
        if seen:
            return next(iter(seen))
    elif kind == "module" and (d := module_folder(name_or_path)) is not None:
        return d.resolve()
    raise FileNotFoundError(f"no {kind} {'overlay' if kind == 'organization' else ''} at {name_or_path}".replace("  ", " "))


def digest_is(recorded: str, now: str, now_bytes: str, aliases: dict | None = None) -> bool:
    """Whether a digest a review or an install recorded is the one the files have: the digest as taken now (what they
    say), the digest as taken before definitions were JSON (their bytes: the files are as they were), or one that is
    known to say what the files say now (``aliases``: an older digest -> the digest of what it covered, as the hub
    noted it ``Hub._digest_aliases``)."""
    return bool(recorded) and (recorded in (now, now_bytes) or (aliases or {}).get(recorded) == now)


ASK_FOR_IMAGE = "ask whoever runs Nova for an image with"


class LibraryMissing(ValueError):
    """A module whose ``libraries`` names one this Nova does not have: its code is not run."""


def check_libraries(mid: str, libraries) -> None:
    """Refuse a module whose code needs a library that is not in this Nova's image, before any of it runs: a sentence a person can
    act on (``module_package.without_libraries``), not the import error it would end in."""
    from .module_package import without_libraries
    if not isinstance(libraries, list) or not all(isinstance(x, str) and x.isidentifier() for x in libraries):
        raise ValueError(f"the module {mid}: libraries is a list of names Python imports, the first part only (\"h5py\")")
    if why := without_libraries(mid, libraries):
        raise LibraryMissing(why)


def unit_kind(d: Path) -> str:
    """What the folder ``d`` holds of the two that are installed: a ``"module"``, or a ``"connector"`` by its marker file."""
    if not definitions.has_unit_file(d, "connector"):
        return "module"
    if definitions.has_unit_file(d, "module"):
        raise ValueError(f"{d.name} holds both module.json and connector.json: it is one or the other")
    return "connector"


def load_module(name_or_path: str, expect_sha256: str | None = None, *, run_code: bool = True,
                expect_digest: str | None = None, aliases: dict | None = None, leave_out: dict | None = None,
                in_force: bool = False) -> Pack:
    """An overlay module (document control, quality, product lifecycle...): a pack with ``[module]`` instead of
    ``[organization]``. ``expect_sha256``: the pack.py that was installed; other code is refused before it runs.
    ``expect_digest``: every file as it was reviewed and installed (code and definitions); a module whose files differ
    is refused before its code runs. ``run_code=False`` reads its definitions only (to list or plan it), without
    running its pack.py. ``leave_out``: what the organization leaves out of its modules (``Pack.left_out``): the module is
    returned without those definitions, as it is installed and upgraded here. ``in_force``: a module put into force before,
    about to run; one written for a core older than this one still runs is refused before its code runs
    (``contract.check_still_runs``). Code that needs a library this Nova does not have is never run (``check_libraries``)."""
    at = Path(name_or_path)   # (a connector is installed from a folder of its own, never found by name here)
    kind = unit_kind(at) if len(at.parts) > 1 else "module"
    if expect_digest:
        pack_dir = find(name_or_path, kind)
        now = digest(pack_dir)
        if not digest_is(expect_digest, now, byte_digest(pack_dir), aliases):
            load(name_or_path, kind=kind, run_code=False)  # a file that does not read is named as such first
            raise ModuleChanged(f"the files of the {pack_dir.name} {kind} are not the ones that were reviewed and "
                                f"installed (it was {expect_digest[:12]}, it is {now[:12]} now): it is not run until a "
                                f"policy owner reviews and upgrades it")
    m = load(name_or_path, kind=kind, expect_sha256=expect_sha256, run_code=run_code, in_force=in_force)
    if kind == "connector" and not m.reaches and _code(m.dir):
        raise ValueError(f"the connector {m.id} has code and says no address it reaches: connector.json lists them in "
                         f"reaches, so whoever installs it reads them first")
    if expect_digest and not digest_is(expect_digest, m.digest, m.byte_digest, aliases):  # changed between the check and the read
        raise ModuleChanged(f"the files of the {m.id} module changed while it was being loaded: it is not run until "
                            f"a policy owner reviews and upgrades it")
    if leave_out:
        left_out_of(m, leave_out)
    return m


# ------------------------------------------------------------------------------------------------ groups, schemes, access
# A unit writes ``groups`` (the organization's own; a module names none), ``schemes`` and ``members[].groups``, and the
# organization's ``access`` lists who may do what (``docs/plans/groups-and-access.md``). What the older Nova wrote
# (``roles``, ``data_classes``, ``grants``, ``members[].roles``, a type's ``data_class``, a workflow's ``starters``, a
# step's ``role``) is refused at load (``removed_keys``), saying the key to use. Inside, a group is held as a ``roles``
# row and a scheme as a ``data_classes`` row (``Pack.roles``, ``Pack.data_classes``), as the database holds them.
ACCESS_ACTIONS = ("view", "create", "edit", "delete", "move", "limit")
ORGANIZATION_POWERS = ("policy_owner", "member_admin", "break_glass")
ACCESS_KEYS = ("lines", "schemes", "workflows", "organization")

REMOVED = {
    "roles": "groups are written as `groups`, a table for each (an id, a name, a description); a module names none, the "
             "organization's overlay does",
    "data_classes": "access classes are `schemes` now: declare each with an id, a name and a description, and list who may do "
                    "what in the overlay's `access.schemes.<id>`",
    "grants": "who may do what is written as lists of groups in the overlay's `access` (`schemes`, `workflows` and "
              "`organization`)",
    "role_words": "a module names no groups, so there are none to put words on: the overlay's own `groups` have their names "
                  "and descriptions",
}


def removed_keys(doc: dict, kind: str, at: str) -> list[str]:
    """What a unit says that is no longer read at its top: ``roles``, ``data_classes``, ``grants`` and ``role_words``, and a
    member's ``roles``. Each as a plain sentence that names the key to use. (A type's ``data_class``, a workflow's
    ``trigger.starters`` and a work's ``role`` are refused where those are read: ``schema.REMOVED_KEY``,
    ``states.REMOVED_KEY``.)"""
    out = [f"{at}: `{key}` is no longer read: {words}" for key, words in REMOVED.items() if key in doc]
    ids = [str(m.get("id")) for m in doc.get("members") or [] if isinstance(m, dict) and "roles" in m]
    if ids:
        out.append(f"{at}: members {', '.join(ids)}: `roles` is no longer read: a member's groups are `groups`, "
                   f"e.g. \"groups\": [\"crew\"]")
    return out


def member_rows(doc: dict) -> list[dict]:
    """The unit's ``members``, each holding its ``groups`` (inside, as ``roles``: the key the rest of Nova reads a member's
    groups under)."""
    out = []
    for m in doc.get("members") or []:
        if isinstance(m, dict) and "groups" in m:
            m = {**m, "roles": list(m["groups"])}
            m.pop("groups")
        out.append(m)
    return out


def _id_list(value, where: str, problems: list[str]) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
        problems.append(f"{where}: a list of group ids, e.g. [\"crew\"]")
        return []
    if len(set(value)) != len(value):
        problems.append(f"{where}: {next(x for x in value if value.count(x) > 1)} is listed twice")
    return value


def access_keys(doc: dict, kind: str, at: str) -> list[str]:
    """What is wrong with a unit's ``groups``, ``schemes``, ``members[].groups`` and ``access``, as far as the unit alone
    shows (``check_access`` checks what they name, once every part is read): a list of sentences."""
    problems: list[str] = []
    for key, what in (("groups", "group"), ("schemes", "scheme")):
        if key in doc and not isinstance(doc[key], list):
            problems.append(f"{at}: {key} are written as a list of tables, one for each {what}")
    for key in ("groups", "schemes"):
        for x in doc.get(key) if isinstance(doc.get(key), list) else []:
            if not isinstance(x, dict) or not isinstance(x.get("id"), str) or not x["id"]:
                problems.append(f"{at}: {key}: each has an id")
                continue
            if key == "groups":
                if x["id"] == "everyone":
                    problems.append(f"{at}: groups: 'everyone' is every person, and is named in a list, not defined")
                if "people_only" in x and not isinstance(x["people_only"], bool):
                    problems.append(f"{at}: groups: {x['id']}: people_only is true (only a person holds it) or left out")
                if "agents_only" in x and not isinstance(x["agents_only"], bool):
                    problems.append(f"{at}: groups: {x['id']}: agents_only is true (only an agent or a service holds it) or left out")
                if x.get("people_only") is True and x.get("agents_only") is True:
                    problems.append(f"{at}: groups: {x['id']}: people_only and agents_only cannot both be true: nobody could hold it")
            elif "restricted" in x and not isinstance(x["restricted"], bool):
                problems.append(f"{at}: schemes: {x['id']}: restricted is true or false")
    for m in doc.get("members") or []:
        if isinstance(m, dict) and "groups" in m:
            _id_list(m["groups"], f"{at}: members {m.get('id')}: groups", problems)
    access = doc.get("access")
    if access is None:
        return problems
    if kind != "organization":
        return [*problems, f"{at}: access is the organization's: it lists groups, which a module or connector names none of"]
    if not isinstance(access, dict) or set(access) - set(ACCESS_KEYS) - {"remark"}:
        return [*problems, f"{at}: access holds {', '.join(ACCESS_KEYS)}, and nothing else"]
    lines = access.get("lines", [])
    if not isinstance(lines, list):
        problems.append(f"{at}: access.lines: a list, each line with its types and lists of groups")
    else:
        for n, line in enumerate(lines, 1):
            if not isinstance(line, dict) or set(line) - {"types", "remark", *ACCESS_ACTIONS} or not line.get("types"):
                problems.append(f"{at}: access.lines {n}: types, and lists for {', '.join(ACCESS_ACTIONS)}, and nothing else")
                continue
            for key, groups in line.items():
                if key != "remark":
                    _id_list(groups, f"{at}: access.lines {n}.{key}", problems)
    schemes = access.get("schemes", {})
    if not isinstance(schemes, dict):
        problems.append(f"{at}: access.schemes: one entry for each scheme, with its lists")
    else:
        for sid, lists in schemes.items():
            if not isinstance(lists, dict) or set(lists) - set(ACCESS_ACTIONS):
                problems.append(f"{at}: access.schemes.{sid}: lists for {', '.join(ACCESS_ACTIONS)}, and nothing else")
                continue
            for action, groups in lists.items():
                _id_list(groups, f"{at}: access.schemes.{sid}.{action}", problems)
    flows = access.get("workflows", {})
    if not isinstance(flows, dict):
        problems.append(f"{at}: access.workflows: one entry for each workflow, with its start and exits")
    else:
        for wid, spec in flows.items():
            if not isinstance(spec, dict) or set(spec) - {"start", "exits"}:
                problems.append(f"{at}: access.workflows.{wid}: a start list and exits, one list for each edge")
                continue
            if "start" in spec:
                _id_list(spec["start"], f"{at}: access.workflows.{wid}.start", problems)
            if not isinstance(spec.get("exits", {}), dict):
                problems.append(f"{at}: access.workflows.{wid}.exits: one list for each edge id")
                continue
            for edge, groups in (spec.get("exits") or {}).items():
                _id_list(groups, f"{at}: access.workflows.{wid}.exits.{edge}", problems)
    org = access.get("organization", {})
    if not isinstance(org, dict) or set(org) - set(ORGANIZATION_POWERS):
        problems.append(f"{at}: access.organization: lists for {', '.join(ORGANIZATION_POWERS)}, and nothing else")
    else:
        for power, groups in org.items():
            if "everyone" in _id_list(groups, f"{at}: access.organization.{power}", problems):
                problems.append(f"{at}: access.organization.{power}: 'everyone' may not hold a power of the organization")
    return problems


def scheme_of(tid: str, sources: dict, read=lambda t: None) -> str | None:
    """The access scheme of the type ``tid``, named by it or by a type it is under. ``sources``: types as their files say them, by id;
    ``read(id)``: one that is read already. None: no such type."""
    from . import schema
    seen = set()
    at = tid
    while at not in seen:
        seen.add(at)
        if at in sources:
            raw = remarks.raw(sources[at])
            if raw.get("scheme"):
                return str(raw["scheme"])
            at = str(raw.get("extends") or "")
        elif (rt := read(at)) is not None:
            return rt.data_class or schema.unsaid_scheme(tid)
        else:
            break
    return None if tid not in sources else schema.unsaid_scheme(tid)


def schemes_of_lines(access: dict, where: str, sources: dict, read=lambda t: None) -> dict:
    """``access`` with its suggested ``lines`` (``{"types": [...], "view": [...], ...}``, the words of a permission specification's
    line) said as the lists of the schemes those types name, which is what Standard takes a new type's line from. Types that share a
    scheme share its lists, so two lines that say otherwise of one are refused."""
    if "lines" not in access:
        return access
    out = copy.deepcopy({k: v for k, v in access.items() if k != "lines"})
    said: dict[str, dict] = {}
    for line in access["lines"]:
        lists = {a: line[a] for a in ACCESS_ACTIONS if a in line}
        for tid in line["types"]:
            sid = scheme_of(tid, sources, read)
            if sid is None:
                raise ValueError(f"{where}: lines: there is no record type {tid!r}")
            if said.setdefault(sid, lists) != lists:
                raise ValueError(f"{where}: lines: {tid} shares its lists (the scheme {sid}) with a type of another line: say the same "
                                 f"of both")
    for sid, lists in said.items():
        here = out.setdefault("schemes", {}).setdefault(sid, {})
        for action, groups in lists.items():
            here[action] = list(dict.fromkeys([*here.get(action, []), *groups]))
    return out


def access_groups(access: dict | None) -> set[str]:
    """Every group an ``access`` section names."""
    access = access or {}
    out: set[str] = set()
    for line in access.get("lines") or []:
        out |= {g for a in ACCESS_ACTIONS for g in line.get(a) or []}
    for lists in (access.get("schemes") or {}).values():
        for groups in lists.values():
            out |= set(groups)
    for spec in (access.get("workflows") or {}).values():
        out |= set(spec.get("start") or [])
        for groups in (spec.get("exits") or {}).values():
            out |= set(groups)
    for groups in (access.get("organization") or {}).values():
        out |= set(groups)
    return out


def shipped_schemes(modules_at: dict[str, Path] | None = None) -> set[str]:
    """The ids of the schemes (access classes) the modules Nova ships, and those in the modules directory in use, declare,
    installed or not: an organization's ``access`` may list the groups of a scheme whose module it installs later.
    ``modules_at``: the modules the organization has in force too, and the packages that wait (``load``): one of them may be
    in neither place."""
    out: set[str] = set()
    paths = [path for root in {MODULES_DIR, Path(__file__).resolve().parent.parent / "modules"} if root.is_dir()
             for path in sorted(root.glob("*/module.json"))]
    kept = (d / f"{unit_kind(d)}.json" for d in (modules_at or {}).values())
    for path in [*paths, *kept]:
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        out |= {d["id"] for d in doc.get("schemes") or [] if isinstance(d, dict) and isinstance(d.get("id"), str)}
    return out


def shipped_types() -> dict[str, str]:
    """The types of the modules Nova ships and of those in the modules directory in use, installed or not: an organization's lines may
    name one of a module it installs later."""
    return {k: v for root in {MODULES_DIR, Path(__file__).resolve().parent.parent / "modules"} if root.is_dir()
            for d in sorted(root.glob("*/types")) for k, v in _sources(d).items()}


def check_access(pack: Pack, modules_at: dict[str, Path] | None = None, in_force: bool = False) -> list[str]:
    """What an organization's ``access`` names that no part of it defines: a group, or a scheme (an access class). The
    workflows and edges it names are not checked here (a workflow may be made after the files are read): ``Hub.access_warnings``
    says one that is not in force. ``in_force``: an overlay put into force stays readable whatever module went since, so of one
    a scheme that is not here is only warned of there."""
    import difflib
    access = pack.access or {}
    groups = {r["id"] for p in pack.all_parts() for r in p.roles} | {"everyone"}
    schemes = {d["id"] for p in pack.all_parts() for d in p.data_classes}
    problems = []
    for gid in sorted(access_groups(access) - groups):
        near = difflib.get_close_matches(gid, sorted(groups), 1)
        problems.append(f"there is no group {gid!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
    if in_force:
        return problems
    later = shipped_schemes(modules_at)   # a module installed later brings its own
    for sid in sorted(set(access.get("schemes") or {}) - schemes - later):
        near = difflib.get_close_matches(sid, sorted(schemes | later), 1)
        problems.append(f"there is no scheme {sid!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
    return problems


BASE_NO = ("types", "screens", "settings", "pack.py", "lib", "scripts", "blocks", "actions")  # what the base organization never carries
BASE_KEYS = {"version", "base", "requires", "groups", "members", "schemes", "access", "events", "calendar",
             "record_labels", "portal", "models", "internet", "shortcuts"}


def find_base() -> Path:
    """The directory of the base organization (``base/base.json``), as ``NOVA_BASE`` or ``BASE_DIR`` says; it is
    checked to be one that brings no types and no code."""
    d = Path(BASE_DIR).resolve()
    if not definitions.has_unit_file(d, "base"):
        raise FileNotFoundError(f"no base organization at {d} (base.json is not there)")
    check_base_dir(d)
    return d


def check_base_dir(d: Path) -> None:
    """The base organization brings no types: nothing of a trade (types, code, blocks, subjects). It holds settings,
    roles, members, views and skills, and what it needs of modules (``requires``)."""
    for name in BASE_NO:
        if (d / name).exists():
            raise ValueError(f"the base organization ({d}) brings no {name if name != 'pack.py' else 'code'}: "
                             f"{name}{'/' if (d / name).is_dir() else ''} is not allowed there; types come from "
                             f"modules, and an overlay requires them")
    doc = remarks.loads(remarks.read(definitions.unit_file(d, "base")))
    for k in ("subjects", "subject", "modules"):
        if k in doc:
            raise ValueError(f"the base organization ({d}) names no {k}: who the work is about is the overlay's "
                             f"[[subjects]] (one or none), and its modules are what it requires")
    gone = removed_keys(doc, "organization", "base.json")
    if gone:
        raise ValueError("; ".join(gone))
    extra = sorted(set(doc) - BASE_KEYS)
    if extra:
        raise ValueError(f"base.json: unknown key {extra[0]!r}")


def base_version() -> str:
    """The version the base organization on disk says (``base.json``), read alone, for a page that names it."""
    doc = remarks.loads(remarks.read(definitions.unit_file(find_base(), "base")))
    return str(doc.get("version") or "")


@dataclass
class BaseOrg:
    """The base organization as read from disk, for a caller that wants what it holds (settings, roles, members, views,
    skills) without an overlay: the hub's defaults, the CLI's status. ``organization`` is its ``[base]`` table."""
    dir: Path
    version: str
    organization: dict
    roles: list
    members: list
    requires: list
    requires_version: dict
    view_sources: dict
    skills: dict
    workflow_sources: dict
    digest: str


def load_base() -> BaseOrg:
    """Read the base organization (``find_base``): a clean call for the hub, the CLI and the tests. Runs no code."""
    d = find_base()
    doc = _layer_doc(d, "organization")
    needs = _merged_requires([doc], "the base organization")
    skills = {}
    for p in definitions.files(d / "skills"):
        sk = parse_skill(remarks.read(p))
        skills[sk.id] = sk
    workflows = {}
    for p in definitions.files(d / "workflows"):
        src = remarks.read(p)
        workflows[remarks.loads(src)["id"]] = src
    return BaseOrg(dir=d, version=str(doc.get("version") or doc["organization"].get("version", "0")),
                   organization=doc["organization"], roles=list(doc.get("groups", [])), members=member_rows(doc),
                   requires=[r for r, _ in needs], requires_version={r: v for r, v in needs if v},
                   view_sources=_sources(d / "views"), skills=skills, workflow_sources=workflows,
                   digest=definitions.meaning_digest(d))


def modules_named(pack_dir: Path) -> list[str]:
    """The modules an organization's files name, before they are loaded: what it and the base organization require, and its
    ``modules``."""
    docs = [_layer_doc(d, "organization") for d in _layers(pack_dir, "organization")]
    return list(dict.fromkeys([m for m, _ in _merged_requires(docs, f"the organization {pack_dir.name}")]
                              + list(_overlaid(docs).get("modules") or [])))


def module_version_in(d: Path) -> str:
    """The version a module's folder says (its module.json, read alone)."""
    kind = unit_kind(d)
    doc = remarks.loads(remarks.read(_unit_path(d, kind)))
    unit = doc.get(kind)
    return str(doc.get("version") or (unit if isinstance(unit, dict) else {}).get("version", "0"))


def _layer_doc(d: Path, kind: str) -> dict:
    """One layer's data: a pack's ``pack.json`` or a module's ``module.json`` as it is, the base organization's
    ``base.json`` with its ``"base"`` table read as ``"organization"``, which is how the layers are laid over each other."""
    if kind == "organization" and definitions.has_unit_file(d, "base"):
        doc = remarks.loads(remarks.read(definitions.unit_file(d, "base")))
        doc["organization"] = doc.pop("base", {})
        return doc
    doc = remarks.loads(remarks.read(_unit_path(d, kind)))
    return older_table_name(doc, d.name) if kind == "organization" else doc


def older_table_name(doc: dict, where: str) -> dict:
    """An overlay written before the word changed says ``[practice]`` (and ``[practice.<module>]`` with a
    module's settings) where it now says ``[organization]``: the older name is read as the new one. Both in one file
    is refused, since which one holds the settings would be a guess."""
    if "practice" in doc:
        if "organization" in doc:
            raise ValueError(f"the overlay {where}: its pack has both [practice] and [organization]; they are the "
                             f"same table (an older name for it), so keep [organization] and move what [practice] "
                             f"says into it")
        doc["organization"] = doc.pop("practice")
    return doc


def _merged_requires(docs: list[dict], where: str) -> list[tuple[str, str | None]]:
    """What an organization builds on, from every layer, base first: a layer's ``[organization] requires`` and its top-level
    ``requires`` (an overlay's way of saying which modules it stands on), as ``("id", least version or None)``. A layer
    adds to what the layers under it require and never drops one; one module named twice keeps the later version."""
    out: dict[str, str | None] = {}
    for doc in docs:
        for r in [*(doc.get("organization", {}).get("requires") or []), *(doc.get("requires") or [])]:
            mid, ver = parse_require(where, r)
            if mid not in out or (ver and version_key(ver) > version_key(out[mid])):
                out[mid] = ver or out.get(mid)
    return list(out.items())


def _layers(pack_dir: Path, kind: str) -> list[Path]:
    """The directories a unit is read from, base first: an organization (an overlay) is ``[base organization, overlay]``
    (``base = "base"``: ``find_base``); a module or connector is itself alone."""
    if kind != "organization":
        return [pack_dir]
    base = remarks.loads(remarks.read(_unit_path(pack_dir, "organization"))).get("base")
    if not base:
        raise ValueError(f"the organization {pack_dir.name}: it names no base: an organization is an overlay on the base "
                         f"organization, so its pack.json says \"base\": \"{BASE_ID}\"")
    if base != BASE_ID:
        raise ValueError(f"the organization {pack_dir.name}: \"base\": {base!r}: an overlay stands on the base organization "
                         f"(\"base\": \"{BASE_ID}\") and on the modules it requires, not on another overlay or a pack")
    if (pack_dir / "pack.py").exists() or (pack_dir / "lib").exists():
        raise ValueError(f"the organization {pack_dir.name}: an overlay brings no pack.py or lib/: its own code is "
                         f"scripts/ (a module brings the rest)")
    base_dir = find_base()
    if base_dir == pack_dir.resolve():
        raise ValueError(f"the organization {pack_dir.name}: base names itself")
    return [base_dir, pack_dir]


def _overlaid(docs: list[dict]) -> dict:
    """The base's pack.json with the overlay's on top: [organization] key by key, any other key whole."""
    out = dict(docs[0])
    for d in docs[1:]:
        for k, v in d.items():
            if k == "organization":
                out["organization"] = {**out.get("organization", {}), **v}
            elif k == "types" and isinstance(v, dict) and isinstance(out.get(k), dict):
                out[k] = {**out[k], **v}   # a type at a time, as [organization] is merged
            elif k not in ("base", "requires"):
                out[k] = v
    out.pop("base", None)
    return out


def digest(pack_dir: Path) -> str:
    """One hash over every file of a unit (its code and its definitions), so a review covers all of it; an overlay's
    covers the base organization's files too, so a change to either is reviewed."""
    return _digest(pack_dir, definitions.meaning_digest)


def byte_digest(pack_dir: Path) -> str:
    """The digest as it was taken before definitions were JSON (every file by its bytes): what a review recorded then
    is checked against it, so a unit whose files have not changed is as reviewed as ever."""
    return _digest(pack_dir, definitions.byte_digest)


def digest_before_convert(pack_dir: Path) -> str | None:
    """The digest a unit had before ``nova overlay convert`` (``definitions.digest_before_convert``), for an overlay with the
    base organization's layer as it was (the one Nova ships, as ``legacy_digests`` knows it, or one converted with its own
    sidecar). None when it cannot be worked out."""
    if not definitions.has_unit_file(pack_dir, "pack"):
        return definitions.digest_before_convert(pack_dir)
    h = hashlib.sha256()
    for d in _layers(pack_dir, "organization"):
        old = definitions.digest_before_convert(d)
        if old is None and d != pack_dir.resolve():
            now = definitions.meaning_digest(d)
            old = next((o for o, n in legacy_digests().items() if n == now), None)
        if old is None:
            return None
        h.update(old.encode() + b"\0")
    return h.hexdigest()


def _digest(pack_dir: Path, of_files) -> str:
    if not definitions.has_unit_file(pack_dir, "pack"):
        return of_files(pack_dir)
    h = hashlib.sha256()
    for d in _layers(pack_dir, "organization"):
        h.update(of_files(d).encode() + b"\0")
    return h.hexdigest()


def load(name_or_path: str, kind: str = "organization", expect_sha256: str | None = None, *, run_modules: bool | None = None,
         run_code: bool = True, in_force: bool = False, leave_out_change: dict | None = None,
         modules_at: dict[str, Path] | None = None, waiting_at: dict[str, Path] | None = None) -> Pack:
    """``in_force``: read for a hub that already has the pack installed (``Hub``'s open), where an ``[[internet.mcp]]``
    server that names no tool, as an earlier core allowed, opens and gives none (``web_access.parse``).
    ``modules_at``: for an organization, where the modules it runs are read from (module id -> folder: the copies the hub
    keeps of those in force, ``Hub._modules_at``); any other module it names is found by name in the modules directory. Whether
    one of those is as new as the organization asks is the hub's to say (``Hub.upgrade_pack``), for only another version of the
    module, put in force first, would change it.
    ``waiting_at``: where the modules are that were added and wait to be installed: the organization may list the groups of
    their schemes, as of a module Nova ships, and may not name them yet.
    ``leave_out_change``: what the organization changed in the browser of the overlay's own ``leave_out`` (``left_out_merged``):
    the overlay is read with its list as changed."""
    pack_dir = find(name_or_path, kind)
    try:
        return _load(pack_dir, kind, expect_sha256, run_code, run_modules, in_force, leave_out_change, modules_at, waiting_at)
    except (KeyError, TypeError, AttributeError, remarks.TextError, UnicodeDecodeError) as exc:
        # a file without an id, or not JSON or TOML at all: named, so the organization can say which module is broken
        raise ValueError(f"the {kind} {pack_dir.name} has a file that does not read: {type(exc).__name__} {exc}") \
            from None


UNIT_STEMS = {"organization": "pack", "module": "module", "connector": "connector"}
UNIT_FILES = {k: f"{v}.json" for k, v in UNIT_STEMS.items()}   # as they are written; a ``.toml`` is read one more release


def _unit_path(d: Path, kind: str) -> Path:
    """The unit's own file (``pack.json``, ``module.json``, ``connector.json``), or its older ``.toml``."""
    p = definitions.unit_file(d, UNIT_STEMS[kind])
    if p is None:
        raise FileNotFoundError(f"{d.name}/{UNIT_FILES[kind]} is not there")
    return p


def _load(pack_dir: Path, kind: str, expect_sha256: str | None, run_code: bool,
          run_modules: bool | None = None, in_force: bool = False, leave_out_change: dict | None = None,
          modules_at: dict[str, Path] | None = None, waiting_at: dict[str, Path] | None = None) -> Pack:
    layers = _layers(pack_dir, kind)
    code = _code(pack_dir) if kind != "organization" else None  # a module's pack.py; an overlay's code is its scripts/
    scripts = overlay_scripts.files(pack_dir) if kind == "organization" else None
    mod_sha = overlay_scripts.sha256(code_sha256(code), scripts)
    if expect_sha256 is not None and mod_sha != expect_sha256:
        raise ModuleChanged(f"{pack_dir.name}/pack.py{' and lib/' if len(code or {}) > 1 else ''}{' and scripts/' if scripts else ''} is not the code that "
                            f"was installed (it was "
                            f"{expect_sha256[:12] or 'absent'}, it is {mod_sha[:12] or 'absent'} now): it is not run "
                            f"until a policy owner upgrades the module")
    docs = [_layer_doc(d, kind) for d in layers]
    gone = [p for d in docs for p in removed_keys(d, kind, f"the {kind} {pack_dir.name}")]
    if gone:
        raise ValueError("; ".join(dict.fromkeys(gone)))
    doc = _overlaid(docs)
    if kind in ("module", "connector"):
        doc["organization"] = doc.pop(kind, {})
        if kind == "connector":  # a connector says what it needs of the overlay; the loader reads that as requires
            if "requires" in doc["organization"]:
                raise ValueError(f"the connector {pack_dir.name}: it says needs, not requires")
            doc["organization"]["requires"] = doc["organization"].pop("needs", [])
    else:  # the base organization names no organization: the overlay's directory is its id unless it says
        doc["organization"].setdefault("id", pack_dir.name)
    skills = {}
    for p in [p for d in layers for p in definitions.files(d / "skills")]:
        try:
            sk = parse_skill(remarks.read(p))
        except ValueError as exc:
            raise ValueError(f"skill {p.name}: {exc}") from None
        skills[sk.id] = sk
    workflows = {}
    for p in [p for d in layers for p in definitions.files(d / "workflows")]:
        src = remarks.read(p)
        workflows[remarks.loads(src)["id"]] = src
    blocks = {}
    for p in [p for d in layers for p in definitions.files(d / "blocks")]:
        src = remarks.read(p)
        blocks[remarks.loads(src)["id"]] = src
    ready = {}  # its ready-made prompts
    for p in [p for d in layers for p in definitions.files(d / "prompts")]:
        try:
            one = prompts.parse(remarks.read(p))
        except ValueError as exc:
            raise ValueError(f"prompt {p.name}: {exc}") from None
        ready[one["id"]] = one
    pack_id = doc["organization"].get("id") if kind != "organization" \
        else doc["organization"].get("kind", pack_dir.name)
    pack_id = pack_id or pack_dir.name
    from .contract import check_requires, check_still_runs
    check_requires(f"the {kind} {pack_dir.name}", doc["organization"].get("requires_core"))
    if kind != "organization" and in_force and run_code:
        check_still_runs(f"the {kind} {pack_dir.name}", doc["organization"].get("requires_core"))
    shipped = _shipped_records(layers)
    if run_code and (kind == "module" or kind == "connector" and in_force):
        check_libraries(pack_dir.name, doc["organization"].get("libraries") or [])
    if kind == "organization":  # its "now" and "today" (``clock``): a pack that does not say would date notes in UTC
        from .clock import zone
        if not str(doc["organization"].get("timezone") or "").strip():
            raise ValueError(f"the organization {pack_dir.name}: [organization] timezone: say the organization's time zone "
                             "(a name like America/Halifax)")
        zone(doc["organization"]["timezone"])
    needs = _merged_requires(docs, f"the {kind} {pack_dir.name}") if kind == "organization" else \
        [parse_require(f"the {kind} {pack_dir.name}", r) for r in doc["organization"].get("requires", []) or []]
    problems = access_keys(doc, kind, f"the {kind} {pack_dir.name}")
    if problems:
        raise ValueError("; ".join(problems))
    if "own" in (pack_id, pack_dir.name):
        raise ValueError(f"the {kind} {pack_dir.name}: own is reserved for the actions people write in the web (own.<name>): "
                         f"name it something else")
    mod = _load_module(pack_dir, pack_id, code) if run_code and code else None
    script_ns = overlay_scripts.run(pack_dir, pack_dir.name, scripts, mod) if run_code and scripts else None
    check_map(doc["organization"].get("sign_in_groups"), f"the {kind} {pack_dir.name}: organization.sign_in_groups")
    pack = Pack(id=pack_id, dir=pack_dir, organization=doc["organization"], roles=list(doc.get("groups", [])), on_base=kind == "organization",
                data_classes=list(doc.get("schemes", [])), members=member_rows(doc),
                access=copy.deepcopy(doc.get("access") or {}),
                calendar=doc.get("calendar", {}), skills=skills, workflow_sources=workflows,
                record_labels=doc.get("record_labels", {}), module=mod, subjects=_subjects(doc, kind),
                block_sources=blocks, action_sources={k: v for d in layers for k, v in _action_sources(d / "actions").items()},
                type_sources={k: v for d in layers for k, v in _sources(d / "types").items()},
                screen_sources={k: v for d in layers for k, v in _sources(d / "screens").items()},
                settings_sources={k: v for d in layers for k, v in _sources(d / "settings").items()},
                view_sources={k: v for d in layers for k, v in _sources(d / "views").items()},
                gate_sources={k: v for d in layers for k, v in _sources(d / "gates").items()},
                record_sources=shipped[0], record_limits=shipped[1],
                record_additions={k: v for d in layers for k, v in _records(d, adds=True).items()},
                prompts=ready, events=list(doc.get("events", [])), version=str(doc.get("version") or doc["organization"].get("version", "0")),
                kind=kind, module_sha256=mod_sha, digest=digest(pack_dir), byte_digest=byte_digest(pack_dir), requires=[r for r, _ in needs],
                requires_version={r: v for r, v in needs if v},
                extensions=_merged_ext(layers), portal=dict(doc.get("portal") or {}),
                models=_models(doc.get("models"), f"the {kind} {pack_dir.name}"),
                settings=settings_schema(doc.get("settings"), f"the {kind} {pack_dir.name}"),
                internet=_internet(doc.get("internet"), f"the {kind} {pack_dir.name}", in_force),
                base=BASE_ID if kind == "organization" else "",
                requires_by={parse_require("", r)[0]: pack_dir.name for r in docs[-1].get("requires") or []}
                if kind == "organization" else {},
                named_modules={m: "overlay" for m in doc.get("modules", []) or []} if kind == "organization" else {})
    if kind in ("module", "connector"):
        pack.replaces_types = _replaces_types(doc["organization"].get("replaces_types"), kind, pack_dir.name,
                                              pack.type_sources)
        pack.gives = _gives(doc["organization"].get("hand_over"), kind, pack)
        pack.needs_groups = _needs_groups(doc["organization"].get("needs_groups"), f"the {kind} {pack_dir.name}")
        pack.starts_with = _starts_with(doc["organization"].get("starts_with"), f"the {kind} {pack_dir.name}")
        if kind == "module":
            from .web_access import parse_asks
            pack.asks = parse_asks(doc["organization"].get("internet"), f"the {kind} {pack_dir.name}")
    if kind == "connector":
        from .connectors import check_ids, declared
        check_ids(pack, pack_dir, workflows, blocks)
        pack.reaches, pack.asked_settings = declared(doc["organization"], pack.id)
    elif kind == "module":
        if pack_id != pack_dir.name:
            raise ValueError(f"the module in {pack_dir.name}/ calls itself {pack_id}: a module's id is its directory's "
                             f"name, so the organization finds it again when it starts")
        replaces = doc["organization"].get("replaces", [])
        if not isinstance(replaces, list) or not all(isinstance(r, str) and r.startswith(pack_id + "-") for r in replaces) \
                or set(replaces) & set(workflows):
            raise ValueError(f"module {pack_id}: replaces lists the ids of workflows an older version had and this one "
                             f"does not (each starts with {pack_id + '-'!r}), the work done another way")
        prefix = pack_id + "-"
        for what, ids in (("workflow", workflows), ("block", blocks), ("view", pack.view_sources),
                          ("prompt", ready), ("gate", pack.gate_sources), ("screen", pack.screen_sources),
                          ("record", [r.split("/", 1)[1] for r in pack.record_sources])):
            bad = [i for i in ids if not i.startswith(prefix)]
            if bad:
                raise ValueError(f"module {pack_id}: {what} ids start with {prefix!r}: {', '.join(bad)}")
        stem = pack_id.replace("-", "_")   # (a settings form's id has no dashes)
        if bad := [i for i in pack.settings_sources if i != stem and not i.startswith(stem + "_")]:
            raise ValueError(f"module {pack_id}: settings page ids are {stem!r} or start with {stem + '_'!r}: {', '.join(bad)}")
        if bad := [i for i in pack.action_sources if not i.startswith(pack_id + ".")]:
            raise ValueError(f"module {pack_id}: action ids start with {pack_id + '.'!r}: {', '.join(bad)}")
    if kind != "organization":
        _check_copied_limits(pack, kind)
    else:
        # ``run_modules=False``: the modules it lists are read, not run; the hub runs each one's code only if it is
        # the code that was signed in
        # a pack that builds on modules says so (``[organization] requires``): they are installed with it, first, whether
        # or not its ``modules`` (an overlay's) names them, so an overlay adds modules to them and never drops one
        listed = [m for m in pack.requires if m not in doc.get("modules", [])] + list(doc.get("modules", []))
        def read(mid: str) -> Pack:
            return load_module(str((modules_at or {}).get(mid, mid)), run_code=run_code if run_modules is None else run_modules and run_code,
                               in_force=in_force)
        pack.modules = [read(m) for m in listed]
        for m in pack.modules:   # an upgraded module may build on one the overlay does not name: it is in force here, so it is read too
            pack.modules += [read(r) for r in m.requires if r in (modules_at or {}) and r not in [x.id for x in pack.modules]]
        old = too_old(pack, {m.id: m.version for m in pack.modules if m.id not in (modules_at or {})})
        if old:
            raise ValueError(f"the organization {pack_dir.name} builds on {', '.join(old)}")
        from .type_handover import say_new_names
        if odd := sorted(i for i in pack.action_sources if "." in i and not any(i in m.action_sources for m in pack.modules)):
            raise ValueError(f"the organization {pack_dir.name}: an action of its own has an id with no dot in it (a workflow step names it "
                             f"own.<id>), and no module it requires brings {', '.join(odd)}")
        say_new_names(pack, doc)   # a type one of its modules handed over is read by its new name, whatever the overlay calls it
        _apply_type_words(pack, doc.get("types"), f"the organization {pack_dir.name}")
    from .web_access import agree, check_action_params, read_action_params, read_actions, read_tables, unread_not_own
    declared, unreadable = read_tables(code)  # from the very bytes hashed above and run below
    params_read, params_built = read_action_params(code)
    outputs_read, outputs_built = read_action_params(code, "ACTION_OUTPUT")
    gives_read, gives_built = read_action_params(code, "PROVIDER_GIVES")
    # (not read_actions: a pack.py also adds actions to ACTIONS in code, from lib/, so its literal is not all of them; with
    # the code not run, the actions it names are checked once it runs, here and in add_module)
    check_action_params(params_read, set(getattr(mod, "ACTIONS", {})) if mod is not None else None,
                        f"the {kind} {pack_dir.name}")
    check_action_params(outputs_read, set(getattr(mod, "ACTIONS", {})) if mod is not None else None,
                        f"the {kind} {pack_dir.name}", "ACTION_OUTPUT")
    check_provider_gives(gives_read, set(getattr(mod, "PROVIDERS", {})) if mod is not None else None, f"the {kind} {pack_dir.name}")
    unread_not_own(declared["UNREAD"], set(getattr(mod, "ACTIONS", {})) if mod is not None else read_actions(code),
                   f"the {kind} {pack_dir.name}")
    pack.outside_read, pack.unread_read = declared["OUTSIDE"], declared["UNREAD"]
    pack.action_params, pack.action_outputs, pack.provider_gives = params_read, outputs_read, gives_read
    if mod is not None and getattr(mod, "ACTION_PARAMS", {}) != params_read:
        raise ValueError(f"the {kind} {pack_dir.name}: ACTION_PARAMS as pack.py runs it is not the literal table it declares. "
                         f"Write it out as a literal table and change it nowhere else, so what the editor and the checks "
                         f"read is what runs")
    if mod is not None and getattr(mod, "ACTION_OUTPUT", {}) != outputs_read:
        raise ValueError(f"the {kind} {pack_dir.name}: ACTION_OUTPUT as pack.py runs it is not the literal table it declares. "
                         f"Write it out as a literal table and change it nowhere else")
    if mod is not None and getattr(mod, "PROVIDER_GIVES", {}) != gives_read:
        raise ValueError(f"the {kind} {pack_dir.name}: PROVIDER_GIVES as pack.py runs it is not the literal table it declares. "
                         f"Write it out as a literal table and change it nowhere else")
    if mod is None:
        pack.built = [f"{pack_id}: {n}" for n in [*unreadable, *(["ACTION_PARAMS"] if params_built else []), *(["ACTION_OUTPUT"] if outputs_built else []),
                                                  *(["PROVIDER_GIVES"] if gives_built else [])]]
    if mod is not None:
        pack.actions = dict(getattr(mod, "ACTIONS", {}))
        sneaky = sorted(a for a in pack.actions if str(a).startswith("own."))
        if sneaky:
            raise ValueError(f"the {kind} {pack_dir.name}: own is reserved for the actions people write in the web: "
                             f"{', '.join(sneaky)} cannot be given by code")
        if twice := sorted(set(pack.actions) & set(pack.action_sources)):
            raise ValueError(f"the {kind} {pack_dir.name}: {', '.join(twice)} is in actions/ and in the code of its pack.py: an action is written once")
        pack.providers = dict(getattr(mod, "PROVIDERS", {}))
        pack.standins = dict(getattr(mod, "STANDINS", {}))
        pack.guards = dict(getattr(mod, "GUARDS", {}))
        pack.offers = dict(getattr(mod, "OFFERS", {}))
        pack.action_checks = dict(getattr(mod, "ACTION_CHECKS", {}))
        pack.action_said = dict(getattr(mod, "ACTION_SAID", {}))
        pack.provider_words = dict(getattr(mod, "PROVIDER_WORDS", {}))
        pack.checks = dict(getattr(mod, "CHECKS", {}))
        pack.gates = dict(getattr(mod, "GATES", {}))
        pack.writes = dict(getattr(mod, "WRITES", {}))
        pack.ticks = _ticks(getattr(mod, "TICKS", {}), pack_id if kind != "organization" else None, f"the {kind} {pack_dir.name}")
        pack.moved = _moved(getattr(mod, "MOVED", {}), pack_id if kind != "organization" else None, f"the {kind} {pack_dir.name}")
        if in_force:
            pass_over(pack, mod)
        else:
            no_longer_read(mod, f"the {kind} {pack_dir.name}")
        where = f"the {kind} {pack_dir.name}"
        owner = pack_id if kind != "organization" else None
        pack.routes = hooks.read_routes(getattr(mod, "ROUTES", {}), owner, where, TOP_SEGMENTS)
        pack.viewers = hooks.read_viewers(getattr(mod, "VIEWERS", {}), owner, where)
        pack.editing = hooks.read_editing(getattr(mod, "EDITING", {}), owner, where)
        pack.agent_reads = hooks.read_agent_reads(getattr(mod, "AGENT_READS", {}), owner, where)
        pack.file_fields = hooks.read_file_fields(getattr(mod, "FILE_FIELDS", {}), owner, where)
        pack.file_changes = hooks.read_file_changes(getattr(mod, "FILE_CHANGES", {}), owner, where)
        pack.file_answers = hooks.read_file_answers(getattr(mod, "FILE_ANSWERS", {}), owner, where)
        pack.file_fill = hooks.read_file_fill(getattr(mod, "FILE_FILL", {}), owner, where)
        pack.selfchecks = hooks.read_selfchecks(getattr(mod, "SELFCHECKS", {}), where)
        pack.env = hooks.read_env(getattr(mod, "ENV", {}), where)
        pack.outside = dict(getattr(mod, "OUTSIDE", {}))
        pack.unread = dict(getattr(mod, "UNREAD", {}))
        agree({"OUTSIDE": pack.outside, "UNREAD": pack.unread}, declared, unreadable, f"the {kind} {pack_dir.name}")
        pack.upgrades = dict(getattr(mod, "UPGRADES", {}))
    s_declared, s_built = {}, []
    if scripts:  # an overlay's OUTSIDE and UNREAD, as literals read from the bytes hashed: what the checks and a reviewer read
        s_declared, s_built, s_own = overlay_scripts.declared(scripts)
        unread_not_own(s_declared["UNREAD"], s_own, f"the overlay {pack_dir.name}")
        pack.outside_read = {**pack.outside_read, **s_declared["OUTSIDE"]}
        pack.unread_read = {**pack.unread_read, **s_declared["UNREAD"]}
        pack.action_params = {**pack.action_params, **overlay_scripts.declared_params(scripts, f"the overlay {pack_dir.name}")}
        pack.built = [*pack.built, *[f"{pack_id}: {b.rpartition(': ')[2]}" for b in s_built]]
    if script_ns is not None:  # a custom overlay's scripts/: their hooks join the organization's, ids under the overlay's name
        pack.scripts = script_ns
        overlay_scripts.merge(pack, script_ns, pack_dir.name, f"the overlay {pack_dir.name}", s_declared or None, s_built,
                              in_force=in_force)
    for m in pack.modules:
        add_module(pack, m)
    if kind == "organization":  # what the overlay attaches from outside: checked against the modules it required
        from .connectors import attach
        attach(pack, doc.get("connectors"), run_code=run_code if run_modules is None else run_modules and run_code,
               in_force=in_force)
        if not in_force:   # (a hub that has it open may hold a group made under Settings, which no file names)
            missing = groups_missing(pack, {r["id"]: r for part in pack.all_parts() for r in part.roles})
            if missing:
                raise ValueError(f"the organization {pack_dir.name}: " + "; ".join(missing))
        pack.hand_over = _hand_over(doc.get("hand_over"), f"the organization {pack_dir.name}", pack)
        _apply_leave_out(pack, doc.get("leave_out"), f"the organization {pack_dir.name}", leave_out_change)
    _one_usual(pack)
    if kind == "organization" and pack.subjects:  # [[subjects]] (one or none) name types: each is defined by the organization or a module it requires or names
        defined = {t for part in pack.all_parts() for t in part.type_sources}
        for sub in pack.subjects:
            if sub["type"] not in defined:
                import difflib
                near = difflib.get_close_matches(sub["type"], sorted(defined), 1)
                raise ValueError(f"the organization {pack_dir.name}: [[subjects]] {sub['type']}: no record type of that "
                                 f"name is defined by the organization or by any module it requires or names"
                                 + (f" (did you mean {near[0]!r}?)" if near else ""))
    if kind == "organization":
        if "lines" in pack.access:
            sources = {**shipped_types(), **{k: v for part in pack.all_parts() for k, v in part.type_sources.items()}}
            pack.access = schemes_of_lines(pack.access, f"the organization {pack_dir.name}: access", sources)
        problems = check_access(pack, {**(waiting_at or {}), **(modules_at or {})}, in_force)
        if problems:
            raise ValueError(f"the organization {pack_dir.name}: access: " + "; ".join(problems))
    if kind == "organization":  # [portal] names roles, workflows and members of the organization and its modules: checked
        from .portal import check_config  # once they are all read, with every problem named at once
        problems = check_config(pack)
        if problems:
            raise ValueError(f"the organization {pack_dir.name}: [portal]: " + "; ".join(problems))
        _check_hosted_agents(pack)
        _check_thinking(pack)
        from .web_access import check_pack
        check_pack(pack)  # an agent that reads outside words holds no write, and what it drafts goes to a person first
    return pack

TYPE_WORDS = ("key", "label", "plural", "summary")   # what an organization may say of a type a module brings: [types.<TypeId>]
NUMBER_WORD = "number"   # and the pattern of its number series ([number] pattern, or a module's [also.number]): kept apart, applied when the type is read
_TYPE_KEY = re.compile(r"[A-Z][A-Z0-9]{0,7}")


def type_with_words(src: str, words: dict, where: str) -> str:
    """A type's text (JSON) with its own top-level ``key``, ``label``, ``plural`` and ``summary`` set to ``words`` (each in
    the place it had, or after ``id`` when it had none). Everything else in the text is kept, remarks included. The
    result must read back as the same type with exactly those values, or this raises."""
    try:
        doc = remarks.raw(src)
    except remarks.TextError as exc:
        raise ValueError(f"{where}: its {', '.join(words)} cannot be set this way ({exc}); replace the type by id "
                         f"(types/<Id>.json) instead") from None
    if "id" not in doc:
        raise ValueError(f"{where}: the type has no id")
    out = {}
    for k, v in doc.items():
        out[k] = words.get(k, v)
        if k == "id":
            out.update({n: w for n, w in words.items() if n not in doc})
    if any(remarks.loads(remarks.dumps(out)).get(k) != v for k, v in words.items()):
        raise ValueError(f"{where}: its {', '.join(words)} cannot be set this way; replace the type by id "
                         f"(types/<Id>.json) instead")
    return remarks.dumps(out)


TYPE_ID = re.compile(r"[A-Za-z][A-Za-z0-9]*")


def _replaces_types(table, kind: str, name: str, types: dict) -> dict:
    """``replaces_types = { NewType = "OldType" }`` of a module's ``[module]`` (a connector's ``[connector]``): the record
    types this version has under a new id that an older version shipped under another. An upgrade turns every record
    of the old id into one of the new, in place (``Hub.retype_records``). Each new id is a type of the part's own, each
    old id one it no longer ships. Returns {new: old}."""
    if table is None:
        return {}
    at = f"{kind} {name}: replaces_types"
    if not isinstance(table, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in table.items()):
        raise ValueError(f"{at} is an object of the type ids this version has now and the ids they had: "
                         f"\"replaces_types\": {{ \"NewType\": \"OldType\" }}")
    olds = list(table.values())
    for new, old in table.items():
        if new not in types:
            raise ValueError(f"{at}: {new} is not a type this {kind} ships (types/{new}.json)")
        if not TYPE_ID.fullmatch(old) or old == new or old in types or olds.count(old) > 1:
            raise ValueError(f"{at}: {new} = {old!r}: the old id is a type id the {kind} no longer ships, and only one "
                             f"type takes it")
    return dict(table)


def _gives(table, kind: str, m: Pack) -> list[dict]:
    """``"hand_over": [{"to": "rooms", "types": {"Den": "Room"}, "schemes": {"dens": "rooms"}}]`` of a module's ``[module]``: record
    types an older version of it shipped that another module, which it requires, has now, each with the id it has there, and the
    schemes that go with them. The upgrade to this version makes the records the other type's, in place, and the lists the other
    scheme's (``nova/type_handover.py``). It stays in every later version: an organization may come from any older one."""
    if table is None:
        return []
    at = f"the {kind} {m.dir.name}: hand_over"
    if kind != "module":
        raise ValueError(f"{at}: only a module hands a type over to another module")
    if not isinstance(table, list) or not all(isinstance(x, dict) for x in table):
        raise ValueError(f"{at} is a list of tables, one for each module it hands a type to")
    out, seen = [], set()
    schemes = {d["id"] for d in m.data_classes}
    for x in table:
        extra = sorted(set(x) - {"to", "types", "schemes", "remark"})
        if extra:
            raise ValueError(f"{at}: it may say to, types and schemes, not {', '.join(extra)}")
        if x.get("to") not in m.requires:
            raise ValueError(f"{at}: to = {x.get('to')!r} is not a module this one requires")
        row = {"to": x["to"], "types": x.get("types") or {}, "schemes": x.get("schemes") or {}}
        for key, here in (("types", m.type_sources), ("schemes", schemes)):
            pairs = row[key]
            if not isinstance(pairs, dict) or not all(isinstance(i, str) and i for i in (*pairs, *pairs.values())):
                raise ValueError(f"{at}: {key} says the id each had here and the id it has there: {{\"Den\": \"Room\"}}")
            for old, new in pairs.items():
                if old in here or old == new or old in seen or (key == "types" and not TYPE_ID.fullmatch(old)):
                    raise ValueError(f"{at}: {key}: {old!r} is an id this version no longer has, said once, and another there")
                seen.add(old)
        if not row["types"]:
            raise ValueError(f"{at}: say which types go to {x['to']}")
        out.append(row)
    return out


def _needs_groups(table, where: str) -> list[dict]:
    """``"needs_groups": [{"id", "name", "description", "people_only" | "agents_only"}]`` of a module's ``[module]``: the groups
    its definitions and its code name. A module defines no group: the organization does, under these ids, with names and
    lists of its own (``groups_missing`` says which are not there)."""
    if table is None:
        return []
    out, seen = [], set()
    if not isinstance(table, list):
        raise ValueError(f"{where}: needs_groups is a list of the groups it names, each with an id, a name and a description")
    for g in table:
        extra = set(g) - {"id", "name", "description", "people_only", "agents_only", "remark"} if isinstance(g, dict) else {"?"}
        if extra or not all(isinstance(g.get(k), str) and g[k].strip() for k in ("id", "name", "description")):
            raise ValueError(f"{where}: needs_groups: each group has an id, a name and a description, and may say people_only "
                             f"or agents_only, nothing else")
        if g["id"] in seen:
            raise ValueError(f"{where}: needs_groups: {g['id']} is listed twice")
        if any(k in g and g[k] is not True for k in ("people_only", "agents_only")) or (g.get("people_only") and g.get("agents_only")):
            raise ValueError(f"{where}: needs_groups: {g['id']}: people_only or agents_only is true, or left out; never both")
        seen.add(g["id"])
        out.append({k: v for k, v in g.items() if k != "remark"})
    return out


def _starts_with(table, where: str) -> dict:
    """``"starts_with": {"schemes": {...}, "workflows": {...}}`` of a module's ``[module]``: who may do what with what it brings, as an
    overlay's ``access`` says it, for an organization that has not said so itself (``Hub._start_with``). The lists are the organization's
    from then on. The groups they name are the module's ``needs_groups``, those of a module it builds on, and ``everyone``."""
    if table is None:
        return {}
    if not isinstance(table, dict) or set(table) - {"lines", "schemes", "workflows", "remark"}:
        raise ValueError(f"{where}: starts_with holds lines and workflows, with their lists of groups, and nothing else")
    if problems := access_keys({"access": table}, "organization", f"{where}: starts_with"):
        raise ValueError("; ".join(problems))
    return {k: copy.deepcopy(v) for k, v in table.items() if k != "remark"}


def groups_missing(pack: Pack, have: dict[str, dict], modules: list | None = None) -> list[str]:
    """What the modules' ``needs_groups`` ask for that ``have`` (group id -> its row) does not hold, in words: a group nobody
    defines, or one that lets in who the module says it must not."""
    out = []
    for m in pack.modules if modules is None else modules:
        for g in m.needs_groups:
            row = have.get(g["id"])
            if row is None:
                out.append(f"the {m.id} module needs a group {g['id']} ({g['name']}: {g['description'].rstrip('.')}): define it in "
                           f"the overlay's groups")
                continue
            for key, who in (("people_only", "people"), ("agents_only", "agents")):
                if g.get(key) and not row.get(key):
                    out.append(f"the {m.id} module needs the group {g['id']} to be for {who} only (\"{key}\": true)")
    return out


HAND_OVER = {"types": ("type", "type_sources"), "workflows": ("workflow", "workflow_sources"), "skills": ("skill", "skills"),
             "blocks": ("block", "block_sources"), "views": ("view", "view_sources"), "gates": ("gate", "gate_sources"),
             "screens": ("screen", "screen_sources")}   # what an overlay may hand over by id
HAND_OVER_KEYS = {"to", "schemes", "names", "remark", *HAND_OVER}
_NAME_START = re.compile(r"[a-z][a-z0-9]*[.-][a-z0-9.-]*")


def _hand_over(table, where: str, pack: Pack) -> list[dict]:
    """``hand_over`` of an overlay's pack.json: definitions this organization had of its own that a module it requires brings
    now. A list, one table for each module::

        "hand_over": [{"to": "matters", "types": ["Matter"], "schemes": ["matters"], "names": {"acme-matter-": "matters-"}}]

    ``types``, ``screens``, ``workflows``, ``skills``, ``blocks``, ``views``, ``gates`` and ``schemes`` list what keeps its id. ``names`` says how the ids of the
    rest begin now, by how they began: ``acme-matter-close`` is ``matters-close`` (a workflow, a skill, a view, a screen, a block, or an
    id of the code: an action, a provider, a guard, an upgrade). Only an id the module has under its new name is renamed.
    The overlay says it, never the module: a module takes nothing it was not given, and holds no name of the
    organizations that used to have its definitions. What an upgrade does with it: ``nova/handover.py``."""
    if table is None:
        return []
    if not isinstance(table, list) or not all(isinstance(x, dict) for x in table):
        raise ValueError(f"{where}: hand_over is a list of tables, one for each module it hands definitions to")
    modules, out, starts = {m.id: m for m in pack.modules}, [], {}
    others = [p.id for p in pack.all_parts() if p is not pack]
    for x in table:
        to = x.get("to")
        if to not in modules:
            raise ValueError(f"{where}: hand_over: to = {to!r} is not a module the overlay requires")
        at, m = f"{where}: hand_over to {to}", modules[to]
        extra = sorted(set(x) - HAND_OVER_KEYS)
        if extra or to in [o["to"] for o in out]:
            raise ValueError(f"{at}: " + (f"it may say {', '.join(sorted(HAND_OVER_KEYS))}, not {', '.join(extra)}" if extra
                                          else "said twice: one table for each module"))
        row = {"to": to, "names": {}}
        for key in (*HAND_OVER, "schemes"):
            ids = x.get(key) or []
            if not isinstance(ids, list) or not all(isinstance(i, str) and i for i in ids) or len(set(ids)) != len(ids):
                raise ValueError(f"{at}: {key} is a list of ids, each said once")
            brings = {d["id"] for d in m.data_classes} if key == "schemes" else set(getattr(m, HAND_OVER[key][1]))
            own = {d["id"] for d in pack.data_classes} if key == "schemes" else set(getattr(pack, HAND_OVER[key][1]))
            for i in ids:
                if i not in brings:
                    raise ValueError(f"{at}: {key}: the module has no {i}")
                if i in own:
                    raise ValueError(f"{at}: {key}: the organization still defines {i} itself: take it out of the overlay's files")
            row[key] = list(ids)
        names = x.get("names") or {}
        if not isinstance(names, dict):
            raise ValueError(f"{at}: names is a table: how an id began, and how it begins now")
        for old, new in names.items():
            if not _NAME_START.fullmatch(old) or not isinstance(new, str) or not new.startswith((to + "-", to + ".")):
                raise ValueError(f"{at}: names: {old!r} = {new!r}: how an id began (lower-case letters and digits, with a dash or a "
                                 f"dot), and how it begins now, which is under {to}")
            taken = next((o for o in others if old.startswith((o + "-", o + "."))), None)
            if taken or new in starts.values() or old in starts:
                raise ValueError(f"{at}: names: {old!r}: " + (f"ids that begin so are {taken}'s" if taken else
                                                               "an id is renamed one way, and two ids never become one"))
            starts[old] = row["names"][old] = new
        out.append(row)
    return out


LEAVE_OUT = {"workflows": ("workflow", "workflow_sources"), "types": ("type", "type_sources"),
             "views": ("view", "view_sources")}   # what an organization may leave out of its modules: [leave_out] key -> (kind, the part's sources)


def _leave_out_table(table, where: str) -> dict:
    """``"leave_out": {"workflows": [...], "types": [...], "views": [...]}`` of an overlay's pack.json, read: each a list of
    ids, sorted, empty ones dropped. A key other than those three is refused in words."""
    if table is None:
        return {}
    if not isinstance(table, dict):
        raise ValueError(f"{where}: leave_out is a table of what the organization leaves out of the modules it uses: "
                         f"\"leave_out\": {{\"workflows\": [\"<workflow id>\"]}}")
    out = {}
    for key, ids in table.items():
        if key not in LEAVE_OUT:
            raise ValueError(f"{where}: leave_out says {key!r}; it may name {', '.join(LEAVE_OUT)} (lists of ids)")
        if not isinstance(ids, list) or not all(isinstance(i, str) and i.strip() for i in ids):
            raise ValueError(f"{where}: leave_out.{key} is a list of ids, e.g. \"{key}\": [\"an-id\"]")
        if ids:
            out[key] = sorted({i.strip() for i in ids})
    return out


def left_out_of(part: Pack, left_out: dict) -> list[str]:
    """Take what an organization leaves out (``Pack.left_out``) from one module or connector as it was read: its workflows,
    types and views by id, what it adds to them (``extensions``), a type in its data classes and shortcuts. Returns the
    ids it did have, as ``"workflow dms-training"``. The module's files and its digest are as they were."""
    gone = []
    for key, ids in left_out.items():
        kind, attr = LEAVE_OUT[key]
        sources = getattr(part, attr)
        for did in ids:
            if did in sources:
                del sources[did]
                gone.append(f"{kind} {did}")
    part.extensions = {k: v for k, v in part.extensions.items()
                       if k[1] not in left_out.get({"workflow": "workflows", "type": "types",
                                                    "view": "views"}.get(k[0], ""), ())}
    types = set(left_out.get("types", ()))
    if types:
        for gid in [g for g, src in part.gate_sources.items() if _only_for(src, types)]:   # a gate for nothing but
            del part.gate_sources[gid]                                                     # what is left out goes with it
        for dc in part.data_classes:
            if dc.get("record_types"):
                dc["record_types"] = [t for t in dc["record_types"] if t not in types]
        if isinstance(part.organization.get("shortcuts"), list):
            part.organization["shortcuts"] = [t for t in part.organization["shortcuts"] if t not in types]
    return gone


def _walk(node):
    """Every table (dict) inside a definition's data, however deep."""
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def left_out_merged(base: dict, change: dict | None) -> dict:
    """The overlay's own ``leave_out`` (``base``) as the organization changed it in the browser (``change``:
    ``{"add": {key: ids}, "back": {key: ids}}``): what was added joins it, what was brought back leaves it. Sorted, empty
    keys dropped."""
    change = change or {}
    out = {}
    for key in LEAVE_OUT:
        ids = (set(base.get(key, ())) | set((change.get("add") or {}).get(key, ()))) - set(
            (change.get("back") or {}).get(key, ()))
        if ids:
            out[key] = sorted(ids)
    return out


def left_out_returned(part: Pack, fresh: Pack, key: str, did: str) -> None:
    """Put one definition an organization left out back into ``part`` (a module as it was read with it left out), from
    ``fresh``, the same module read in full: its text, what other modules add to it, and, for a type, its place in the
    data classes and shortcuts."""
    kind, attr = LEAVE_OUT[key]
    if did in getattr(fresh, attr):
        getattr(part, attr)[did] = getattr(fresh, attr)[did]
    part.extensions.update({k: v for k, v in fresh.extensions.items() if k == (kind, did)})
    if key == "types":
        mine = {dc.get("id"): dc for dc in part.data_classes}
        for dc in fresh.data_classes:
            held = mine.get(dc.get("id"))
            if held is not None and did in (dc.get("record_types") or []) and did not in held.setdefault("record_types", []):
                held["record_types"].append(did)
        shortcuts, now = fresh.organization.get("shortcuts"), part.organization.get("shortcuts")
        if isinstance(shortcuts, list) and isinstance(now, list) and did in shortcuts and did not in now:
            now.append(did)


def left_out_uses(items, left_out: dict) -> list[str]:
    """What still names something left out, in words, among the definitions that stay (``items``: each as ``(kind, id, text,
    where)``, ``where`` said in the words): a record type that is walked by a workflow left out, or runs one in place of
    another (``instead_of``), a workflow that starts one
    (``workflow.start``; one that says ``"optional": true`` is skipped when the workflow is not in force, and is no
    problem), a view that lists one, and a type, workflow or view that names a type left out. Code (a module's actions) is
    not read here: it asks the hub whether a workflow is in force."""
    flows, types = set(left_out.get("workflows", ())), set(left_out.get("types", ()))
    out = []
    for kind, did, src, where in items:
        doc = remarks.loads(src)
        at = f"the {kind} {did} ({where})"
        wf = doc.get("workflow")
        if kind == "type" and isinstance(wf, dict) and wf.get("id") in flows:
            out.append(f"{at} is walked by the workflow {wf['id']}: leave the type out too, or keep the workflow")
        if kind == "type" and isinstance(doc.get("instead_of"), dict):   # (one it takes the place of may be left out)
            out += [f"{at} runs the workflow {new} in place of {old}: leave the type out too, or keep the workflow"
                    for old, new in doc["instead_of"].items() if new in flows]
        for node in _walk(doc):
            if node.get("action") == "workflow.start" and isinstance(node.get("params"), dict):
                w = node["params"].get("workflow")
                if w in flows and node["params"].get("optional") is not True:
                    out.append(f"{at} starts the workflow {w} (step {node.get('id', '?')}): leave that out too, "
                               f"keep {w}, or say \"optional\": true in the step's params")
            if kind == "view" and isinstance(node.get("workflow"), str) and node["workflow"] in flows:
                out.append(f"{at} shows the workflow {node['workflow']}")
            if types:
                named = [t for key in ("type", "record", "extends", "of", "parent")
                         for t in [node.get(key)] if isinstance(t, str) and t in types]
                tg = node.get("target")
                named += [t for t in ([tg] if isinstance(tg, str) else tg if isinstance(tg, list) else [])
                          if isinstance(t, str) and t in types]
                named += [t for t in (node.get("types") or [] if kind == "gate" else []) if t in types]
                out += [f"{at} names the type {t}" for t in dict.fromkeys(named)]
    return list(dict.fromkeys(out))


def _usual_said(parts: list) -> dict[str, list[tuple[str, str]]]:
    """``{record type: [(workflow, the part that brings it)]}`` of the workflows of ``parts`` that say they are its usual one."""
    said: dict[str, list[tuple[str, str]]] = {}
    for part in parts:
        for wid, src in part.workflow_sources.items():
            try:
                doc = remarks.loads(src)
            except remarks.TextError:
                continue   # (refused where it is read)
            if doc.get("usual") is True:
                said.setdefault(doc.get("record"), []).append((wid, part.id))
    return said


def _one_usual(pack: Pack) -> None:
    """A type has one usual workflow among those the modules bring, and one among the organization's own, which wins."""
    for parts in ([p for p in pack.all_parts() if p is not pack], [pack]):
        for tid, said in sorted(_usual_said(parts).items()):
            if len(said) > 1:
                raise ValueError(f"two workflows say they are the usual one of {tid}: "
                                 + " and ".join(f"{wid} ({part})" for wid, part in said) + "; one of them may")


def _left_out_uses(pack: Pack, left_out: dict) -> list[str]:
    """``left_out_uses`` over the definitions of the overlay and its modules, as they are read, and each type that would be left
    with no usual workflow."""
    usual = {tid: [wid for wid, _ in said] for tid, said in _usual_said(pack.all_parts()).items()}
    gone, types = set(left_out.get("workflows", ())), set(left_out.get("types", ()))
    stay = {tid for part in pack.all_parts() for tid in part.type_sources} - types
    unled = [f"the type {tid} follows the workflow {wids[0]} as its usual one: leave the type out too, or keep the workflow"
             for tid, wids in sorted(usual.items()) if tid in stay and set(wids) <= gone]
    return unled + left_out_uses(((kind, did, src, part.id if part is not pack else "the overlay")
                          for part in pack.all_parts()
                          for kind, attr in (("type", "type_sources"), ("workflow", "workflow_sources"),
                                             ("view", "view_sources"), ("gate", "gate_sources"))
                          for did, src in getattr(part, attr).items()), left_out)


def _only_for(gate_source: str, types: set) -> bool:
    """Whether every type a gate is for is one of ``types``."""
    try:
        named = remarks.loads(gate_source).get("types")
    except (remarks.TextError, AttributeError):
        return False
    return bool(named) and isinstance(named, list) and all(t in types for t in named)


def _apply_leave_out(pack: Pack, table, where: str, change: dict | None = None) -> None:
    """``leave_out`` in an overlay's pack.json: workflows, types and views of the modules (and connectors) it uses that this
    organization never installs: not active, not offered, started by nothing. Each id must be one a module or connector
    brings (a misspelt one is refused with the nearest) and not one the overlay (or the base organization) defines
    itself; what the definitions that stay still name of them is refused in words. An older core reads no such key, so an
    overlay that uses it says ``requires_core`` 1.21.
    ``change``: what the organization changed in the browser (``left_out_merged``): the list is read as changed. It was
    checked when it was approved, so what no module brings now is dropped from it quietly, and what the definitions that
    stay name of it is not refused again here."""
    left = _leave_out_table(table, where)
    parts = [p for p in pack.all_parts() if p is not pack]
    for key, ids in left.items():
        kind, attr = LEAVE_OUT[key]
        brought = {d for p in parts for d in getattr(p, attr)}
        for did in ids:
            if did in getattr(pack, attr):
                raise ValueError(f"{where}: leave_out.{key}: the organization defines the {kind} {did} itself: "
                                 f"leave it out of the overlay's files, not here")
            if did not in brought:
                import difflib
                near = difflib.get_close_matches(did, sorted(brought), 1)
                raise ValueError(f"{where}: leave_out.{key}: no module or connector the organization uses brings a "
                                 f"{kind} {did!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
    if change:
        added = {}
        for key, ids in (change.get("add") or {}).items():
            attr = LEAVE_OUT[key][1]
            brought = {d for p in parts for d in getattr(p, attr)}
            added[key] = [i for i in ids if i in brought and i not in getattr(pack, attr)]
        left = left_out_merged(left, {**change, "add": added})
    pack.left_out = left
    if not left:
        return
    for p in parts:
        left_out_of(p, left)
    problems = _left_out_uses(pack, left)
    if problems and not change:
        raise ValueError(f"{where}: leave_out: " + "; ".join(problems))


def _apply_type_words(pack: Pack, table, where: str) -> None:
    """``[types.<TypeId>]`` in an overlay's pack.json: the key (the prefix of its records' keys: ABC-1), the label, the
    plural and the summary of a type one of the organization's modules brings, set without replacing the type. What the
    organization then defines under the type's id is the module's text with those words, so it is installed as the
    overlay's replacement of the type, flagged (``Hub.overlay_overrides``) and left alone by a module upgrade, as any
    replacement. ``number`` says the pattern of the type's number series (``TW-{seq:04}``): the series is the module's
    (a type's own ``[number]``, or one a module adds with ``[also.number]``), only its pattern is the organization's, applied
    whenever the type is read (``schema._parse``), so it holds through every module upgrade. A type the organization (or its
    base) defines itself, or one no module brings, is refused; so is a
    replacement of the same type by id (say it there), a key another type given here has, and a bad key. Whether the
    key is another family's, or differs from what the type's records were given, is checked when the type goes in
    (``Catalog._key_problems``)."""
    if table is None:
        return
    if not isinstance(table, dict) or not all(isinstance(v, dict) for v in table.values()):
        raise ValueError(f"{where}: [types] holds one table for each type: [types.<TypeId>] key = \"...\"")
    brought = {tid: m for m in pack.modules for tid in m.type_sources}
    keys: dict[str, str] = {}
    for tid, words in table.items():
        at = f"{where}: [types.{tid}]"
        if tid in pack.type_sources:
            raise ValueError(f"{at}: the organization defines {tid} itself (types/{tid}.json): change it there, not here")
        if tid not in brought:
            import difflib
            near = difflib.get_close_matches(tid, sorted(brought), 1)
            raise ValueError(f"{at}: no module the organization builds on brings a type of that id"
                             + (f" (did you mean {near[0]!r}?)" if near else ""))
        bad = sorted(set(words) - set(TYPE_WORDS) - {NUMBER_WORD})
        if bad or not words:
            raise ValueError(f"{at}: say {', '.join((*TYPE_WORDS, NUMBER_WORD))} (not {', '.join(bad) or 'nothing'}); any "
                             f"other change to a module's type is a replacement of it by id (types/{tid}.json)")
        for k, v in words.items():
            if not isinstance(v, str) or not v.strip() or "\n" in v:
                raise ValueError(f"{at}: {k} is a line of words")
        if "key" in words:
            if not _TYPE_KEY.fullmatch(words["key"]):
                raise ValueError(f"{at}: key is one to eight capital letters and digits, starting with a letter "
                                 f"(ABC, CP), not {words['key']!r}")
            if words["key"] in keys:
                raise ValueError(f"{at}: key {words['key']} is also {keys[words['key']]}'s: two types of different "
                                 f"families would have the same keys")
            keys[words["key"]] = tid
        if NUMBER_WORD in words:
            numbered = any("number" in (remarks.loads(src).get("also") or {}) or "number" in remarks.loads(src)
                           for m in pack.modules
                           for src in ([m.type_sources[tid]] if tid in m.type_sources else [])
                           + [t for (kind, did), t in m.extensions.items() if kind == "type" and did == tid])
            if not numbered:
                raise ValueError(f"{at}: number: no module the organization builds on gives {tid} a number series "
                                 f"([number], or [also.number] in an extension) to set the pattern of")
            from . import schema
            pattern = words[NUMBER_WORD].strip()
            if (sum(1 for m in schema.NUMBER_TOKEN.finditer(pattern) if m.group(1).startswith("seq")) != 1
                    or not schema.NUMBER_TEXT.fullmatch(schema.NUMBER_TOKEN.sub("", pattern))
                    or schema.NUMBER_TOKEN.sub("", pattern).count("{") or len(pattern) > 40):
                raise ValueError(f"{at}: number is a pattern naming {{seq}} once, with {{year}} and {{month}} if the "
                                 f"series is dated, e.g. \"TW-{{seq:04}}\" (at most 40 characters)")
            pack.type_numbers[tid] = pattern
        text_words = {k: v.strip() for k, v in words.items() if k != NUMBER_WORD}
        if text_words:
            pack.type_sources[tid] = type_with_words(brought[tid].type_sources[tid], text_words, at)
    pack.type_words = {tid: dict(w) for tid, w in table.items()}


TICK_ID = re.compile(r"[a-z0-9][a-z0-9-]*\.[a-z0-9][a-z0-9-]*\Z")
TICK_LEAST = 30  # seconds: the shortest interval of a module's clock work


def _ticks(table, module: str | None, where: str) -> dict:
    """``TICKS`` of a pack.py: ``{"<module id>.<verb>": {"every": seconds (30 or more), "run": fn(hub, now)[, "name": "words"]}}``, checked
    in words. A module's ids start with its own id and a dot, as its actions do by custom; an organization's are
    ``<anything>.<verb>``. Returns a table of its own (``every`` a whole number)."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: TICKS is a table of \"<module>.<verb>\" = {{\"every\": seconds, \"run\": fn(hub, now)}}")
    out = {}
    for tid, spec in table.items():
        if not isinstance(tid, str) or not TICK_ID.match(tid):
            raise ValueError(f"{where}: TICKS: {tid!r} is not an id like \"<module>.<verb>\" (lower-case letters, "
                             f"digits and dashes, one dot)")
        if module and not tid.startswith(module + "."):
            raise ValueError(f"{where}: TICKS: {tid!r} must start with the module's id and a dot ({module}.)")
        every = spec.get("every") if isinstance(spec, dict) else None
        run = spec.get("run") if isinstance(spec, dict) else None
        if isinstance(every, bool) or not isinstance(every, int) or every < TICK_LEAST:
            raise ValueError(f"{where}: TICKS {tid}: every is a whole number of seconds, {TICK_LEAST} or more")
        if not callable(run):
            raise ValueError(f"{where}: TICKS {tid}: run is a function fn(hub, now)")
        out[tid] = {"every": every, "run": run}
        if isinstance(spec, dict) and spec.get("name") is not None:
            name = spec["name"]
            if not isinstance(name, str) or not name.strip() or len(name) > 60 or name != name.strip():
                raise ValueError(f"{where}: TICKS {tid}: name is a few words a person reads for this work, "
                                 f"60 characters or fewer (\"Nightly sync\")")
            out[tid]["name"] = name
    return out


GONE_TABLES = {"PANELS": "a card beside a record's page is a screen with widgets (screens/, \"as\": [\"beside\"]), which shows lists that "
                         "actions give",
               "PAGES": "a page of a module's own is a view (views/), and MOVED says where its old address leads"}


def no_longer_read(mod, where: str) -> None:
    """Refuses a pack.py (or an overlay's script) that still declares a table Nova dropped, saying what takes its place. Only of
    what is read to be put in force: what is in force already is passed over (:func:`pass_over`), never stopped."""
    for name, instead in GONE_TABLES.items():
        if getattr(mod, name, None):
            raise ValueError(f"{where}: {name} is no longer read: {instead}")


def pass_over(pack: "Pack", mod) -> None:
    """A dropped table of a pack.py or script that is in force already: nothing of it runs. What it had is noted, so policy
    owners are told (``Pack.dropped``) and a page that was there says where it went (``Pack.gone_pages``); one it said had
    moved to a view leads there as before."""
    pack.dropped = [*pack.dropped, *(n for n in GONE_TABLES if getattr(mod, n, None) and n not in pack.dropped)]
    pages = getattr(mod, "PAGES", None)
    for pid, spec in (pages.items() if isinstance(pages, dict) else ()):
        address = "/pages/" + str(pid).replace(".", "/", 1)
        to = spec.get("moved") if isinstance(spec, dict) else None
        if isinstance(to, str) and to.startswith("/views/"):
            pack.moved = {**pack.moved, address: to}
        else:
            pack.gone_pages = [*pack.gone_pages, address]


def declares_gone(code: bytes) -> list[str]:
    """The dropped tables a pack.py declares, read from its text: for what is offered, none of whose code runs yet."""
    import ast
    found = []
    for node in ast.parse(code).body:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, ast.AnnAssign) else []
        value = getattr(node, "value", None)
        if value is not None and not (isinstance(value, ast.Dict) and not value.keys):
            found += [t.id for t in targets if isinstance(t, ast.Name) and t.id in GONE_TABLES]
    return found


def _moved(table, module: str | None, where: str) -> dict:
    """``MOVED`` of a pack.py: ``{"/pages/<module id>/<name>": "/views/<id>"}``, the old addresses of pages that are now views."""
    if not isinstance(table, dict):
        raise ValueError(f"{where}: MOVED is a table of \"/pages/<module>/<name>\" = \"/views/...\"")
    for old, new in table.items():
        if not (isinstance(old, str) and old.startswith(f"/pages/{module}/" if module else "/pages/")):
            raise ValueError(f"{where}: MOVED: {old!r} is an address like /pages/{module or '<module>'}/<name>")
        if not (isinstance(new, str) and new.startswith("/views/")):
            raise ValueError(f"{where}: MOVED {old}: it leads to a view, /views/<id>")
    return dict(table)


def _internet(doc, where: str, in_force: bool = False) -> dict:
    """``[internet]``, pinned with the pack's other settings (``nova/web_access.py``). A module has none. It may ask (its ``[module]
    internet``); only the organization says yes, and which of its agents."""
    from .web_access import parse
    return parse(doc, where, in_force=in_force)


SETTING_KINDS = ("text", "number", "yes_no", "words", "person", "choice", "url", "long", "amount", "date", "group")
SETTING_FIELD_KEYS = {"name", "label", "kind", "help", "choices", "min", "max", "required", "secret"}
SETTING_GROUP_KEYS = {"key", "label", "description", "fields", "remark"}
CORE_ORGANIZATION_KEYS = {"id", "name", "code", "kind", "timezone", "phone", "email", "address", "website", "escalation_role",
                          "shortcuts", "office_format", "blank_kinds", "search_seconds", "ask_to_join", "sign_in_groups", "jurisdiction", "privacy_law", "data_residency", "logo", "requires_core", "requires",
                          "version", "replaces", "replaces_types", "hand_over", "needs", "needs_groups", "starts_with", "internet", "libraries", "connectors"}


def settings_schema(doc, where: str) -> list[dict]:
    """``settings``: the groups of an overlay's own organization settings. Each group is a table the overlay keeps in its
    ``organization`` (``organization.<group>``), with a ``key``, a ``label`` and a few words on what it is, and its ``fields``: each
    a ``name``, a ``label``, a ``kind`` (text, number, yes_no, words, person, choice or url: an https address) and its ``help``; a choice names its
    ``choices``, and so may words that are ticked from a list, a number its ``min`` and ``max``. A field that holds a key, a password or a token
    says ``"secret": true``: no action is given it (``actions.unnameable``); the page still shows it as any field. Settings shows the group and proposes a change to its fields (a second policy
    owner approves, as for a record type); a key of the table that no field names stays as the overlay wrote it. Checked here,
    with words saying what is wrong."""
    if doc is None:
        return []
    if not isinstance(doc, list):
        raise ValueError(f"{where}: settings is a list of groups, each with a key, a label and its fields")
    out, seen = [], set()
    for n, g in enumerate(doc, 1):
        at = f"{where}: settings group {n}"
        if not isinstance(g, dict) or set(g) - SETTING_GROUP_KEYS:
            raise ValueError(f"{at}: a group names key, label, description and fields, nothing else")
        key = str(g.get("key") or "").strip()
        if not re.fullmatch(r"[a-z][a-z0-9_]*", key) or key in CORE_ORGANIZATION_KEYS:
            raise ValueError(f"{at}: key is the name of the table in the organization's settings (lower-case letters, digits "
                             f"and underscores), not one the core keeps")
        if key in seen:
            raise ValueError(f"{at}: {key} is a group already")
        seen.add(key)
        label = str(g.get("label") or "").strip()
        if not label:
            raise ValueError(f"{at}: say in words what the group is called (label)")
        fields, names = [], set()
        for m, f in enumerate(g.get("fields") or [], 1):
            fat = f"{at}, field {m}"
            if not isinstance(f, dict) or set(f) - SETTING_FIELD_KEYS:
                raise ValueError(f"{fat}: a field names {', '.join(sorted(SETTING_FIELD_KEYS))}, nothing else")
            name = str(f.get("name") or "").strip()
            if not re.fullmatch(r"[a-z][a-z0-9_]*", name) or name in names:
                raise ValueError(f"{fat}: name is lower-case letters, digits and underscores, and is not used twice")
            names.add(name)
            kind = str(f.get("kind") or "text")
            if kind not in SETTING_KINDS:
                raise ValueError(f"{fat}: kind is {', '.join(SETTING_KINDS)}, not {kind!r}")
            if not str(f.get("label") or "").strip():
                raise ValueError(f"{fat}: say in words what the field is (label)")
            row = {"name": name, "label": str(f["label"]).strip(), "kind": kind, "help": str(f.get("help") or "").strip(),
                   "required": f.get("required") is True, **({"secret": True} if f.get("secret") else {})}
            if not isinstance(f.get("secret", False), bool):
                raise ValueError(f"{fat}: secret is true or false")
            if kind == "choice" or kind == "words" and f.get("choices") is not None:   # one of them, or any number of them
                ch = f.get("choices")
                if not isinstance(ch, list) or not ch or not all(isinstance(c, str) and c.strip() for c in ch):
                    raise ValueError(f"{fat}: a choice names its choices (a list of words)")
                row["choices"] = [c.strip() for c in ch]
            if kind == "number":
                for k in ("min", "max"):
                    if f.get(k) is not None:
                        if isinstance(f[k], bool) or not isinstance(f[k], (int, float)):
                            raise ValueError(f"{fat}: {k} is a number")
                        row[k] = f[k]
            out_f = row
            fields.append(out_f)
        if not fields:
            raise ValueError(f"{at}: a group has fields")
        out.append({"key": key, "label": label, "description": str(g.get("description") or "").strip(), "fields": fields})
    return out


HOSTED_BACKENDS = ("anthropic", "litellm", "ollama")  # a backend whose models may be listed as hosted


def _models(doc, where: str) -> dict:
    """``[[models.hosted]]``: the models off the premises the organization has decided its data may be sent to, and the
    agents that may use each. Each names its ``provider`` and ``region`` (shown wherever the model is picked), its
    ``models`` (``backend/name``, as a profile names them) and its ``agents`` (member ids). A model off the premises
    that no entry lists for an agent is refused for it, in its profile and when it is used, whatever the hub's
    ``NOVA_ALLOW_EXTERNAL_MODELS`` says: both must allow it. An entry may also say ``"files": true``: the agents it
    lists, on a model it lists, are then given files as an agent on the premises is (their bytes, words and pictures),
    still only those they may read by every other rule; left out, such an agent is given none. A model may be in more than one
    entry, for different agents, and what an entry says of files is said of its own agents alone. It is pinned with the
    pack's other settings, so it changes only by a reviewed pack upgrade (a person's approval of an agent's profile
    lists a model, never files)."""
    if doc is None:
        return {}
    if not isinstance(doc, dict) or set(doc) - {"hosted"}:
        raise ValueError(f"{where}: [models] holds only [[models.hosted]] entries")
    hosted, seen = [], {}
    for n, e in enumerate(doc.get("hosted") or [], 1):
        at = f"{where}: models.hosted entry {n}"
        if not isinstance(e, dict) or set(e) - {"provider", "region", "models", "agents", "files"}:
            raise ValueError(f"{at}: an entry names provider, region, models and agents, and may say files, nothing else")
        if "files" in e and e["files"] is not True:
            raise ValueError(f"{at}: files is true (the agents it lists may be given files on those models), or "
                             "left out (they are given none)")
        provider, region = str(e.get("provider") or "").strip(), str(e.get("region") or "").strip()
        if not provider or not region:
            raise ValueError(f"{at}: say who the provider is and where it reads the data (provider, region)")
        specs, agents = e.get("models") or [], e.get("agents") or []
        if not isinstance(specs, list) or not specs or not all(isinstance(x, str) for x in specs):
            raise ValueError(f"{at}: models is a list of the models it allows (backend/name)")
        if not isinstance(agents, list) or not all(isinstance(x, str) and x.strip() for x in agents):
            raise ValueError(f"{at}: agents is a list of the agents (member ids) that may use them")
        names = sorted({a.strip() for a in agents})
        for spec in specs:
            backend, _, name = spec.partition("/")
            if backend not in HOSTED_BACKENDS or not name:
                raise ValueError(f"{at}: {spec!r} is not a model (backend/name; backend is "
                                 f"{', '.join(HOSTED_BACKENDS)})")
            for a in names or [""]:   # two entries may list a model for different agents, one of them with files
                if (spec, a) in seen:
                    raise ValueError(f"{at}: {spec} is listed already" + (f" for {a}" if a else "") + f", in entry {seen[spec, a]}")
                seen[spec, a] = n
        hosted.append({"provider": provider, "region": region, "models": list(specs),
                       "agents": names,
                       **({"files": True} if e.get("files") else {})})
    return {"hosted": hosted} if hosted else {}


def hosted_for(models: dict | None, agent_id: str) -> dict[str, dict]:
    """The models off the premises an agent may use, by the organization's ``[[models.hosted]]``: ``{spec: {provider,
    region}}``, and ``"files": True`` on one an entry lets the agent be given files on (:func:`_models`). None for one it
    does not list. Where a model is listed more than once for the agent (the pack's, and one a second policy owner's
    approval added), it is files-allowed if either entry says so, except that an entry the organization approved (``"decided": True``, listed after the
    pack's) that gives no files takes them away from the model: a second policy owner's narrowing is in force. Files are never
    given by anything but an entry that says so."""
    out: dict[str, dict] = {}
    for e in (models or {}).get("hosted") or []:
        if agent_id not in e["agents"]:
            continue
        for spec in e["models"]:
            got = out.setdefault(spec, {})
            got.update(provider=e["provider"], region=e["region"])
            if e.get("files"):
                got["files"] = True
            elif e.get("decided"):
                got.pop("files", None)  # a listing the organization approved says no files, and its say is the last
    return out


def _check_hosted_agents(pack: Pack) -> None:
    """An agent the organization adds (or a module adds) that names a Claude model is one ``[[models.hosted]]`` lists for
    it: a pack does not put an agent on a model off the premises without saying so. A document is read on the
    premises: no agent's vision or reading model is Claude, and one answered by Claude names neither."""
    for part in pack.all_parts():
        for m in part.members:
            if m.get("kind") != "agent":
                continue
            allowed, profile = hosted_for(pack.models, m.get("id", "")), m.get("profile") or {}
            where = f"the organization {pack.dir.name}: the agent {m.get('id')}"
            for key in ("vision_model", "reading_model"):
                spec = str(profile.get(key) or "")
                if spec.startswith("anthropic/"):
                    raise ValueError(f"{where} names {spec} as its {key}: a document is read on the premises, by a "
                                     "model here")
            spec = str(profile.get("model") or "")
            if spec.startswith("anthropic/") and spec not in allowed:
                raise ValueError(f"{where} names {spec} as its model, which sends organization data off the premises: "
                                 "list it for the agent in [[models.hosted]]")
            if spec.startswith("anthropic/") and (profile.get("vision_model") or profile.get("reading_model")):
                raise ValueError(f"{where} is answered by {spec}, off the premises, so it is shown no document: it "
                                 "names no vision_model or reading_model")


def _check_thinking(pack: Pack) -> None:
    """An agent's ``thinking`` (how hard its model thinks on its work) is low, medium, high or max when said."""
    from .models import THINKING_LEVELS as order
    for part in pack.all_parts():
        for m in part.members:
            profile = m.get("profile") or {}
            if m.get("kind") != "agent" or "thinking" not in profile:
                continue
            if profile["thinking"] not in order:
                raise ValueError(f"the organization {pack.dir.name}: the agent {m.get('id')}: thinking is "
                                 f"{profile['thinking']!r}; it is low, medium, high or max, or left out")


REQUIRE = re.compile(r"\s*([a-z][a-z0-9-]*)\s*(?:>=\s*(\d+(?:\.\d+)*))?\s*")


def parse_require(where: str, text) -> tuple[str, str | None]:
    """One of a module's ``requires``: a module id, and the least version of it this one needs (``notes>=6``)."""
    m = REQUIRE.fullmatch(str(text))
    if not m:
        raise ValueError(f"{where}: requires = {text!r}: a module id, or one with the least version it needs "
                         f"(\"notes>=6\")")
    return m.group(1), m.group(2)


def version_key(v) -> tuple:
    """A module version to compare: "6" < "6.1" < "10"; words in it count as nothing."""
    return tuple(int(x) if x.isdigit() else 0 for x in str(v or "0").split("."))


def module_reasons(pack: Pack, installed: list[str]) -> dict[str, list[tuple[str, str]]]:
    """Why each installed module of an organization is there: ``{module: [(why, who)]}``. ``why`` is ``requires`` (the
    overlay's own ``requires`` or the base organization's names it, installed with it whatever else is said; ``who``
    the overlay, or the base), ``overlay`` (the overlay's ``modules`` adds it; ``who`` the overlay) or ``module``
    (``who``, another installed module, builds on it). None: a policy owner installed it on the organization's own, on the
    Modules page."""
    builds_on = {m.id: m.requires for m in pack.modules}
    out = {}
    for mid in installed:
        why = [("requires", pack.requires_by.get(mid) or pack.base or pack.dir.name)] if mid in pack.requires else []
        if mid in pack.named_modules:
            why.append((pack.named_modules[mid], pack.dir.name))
        why += [("module", other) for other in installed if other != mid and mid in builds_on.get(other, ())]
        out[mid] = why
    return out


def needs_words(m: Pack) -> list[str]:
    """What a module builds on, as its module.json says it: "dms", "dms 24 or later"."""
    return [f"{r} {m.requires_version[r]} or later" if r in m.requires_version else r for r in m.requires]


def check_provider_gives(table: dict, own: set | None, where: str) -> None:
    """Refuse (``ValueError``, in words) a ``PROVIDER_GIVES`` that says of a provider its own part does not give, or says it otherwise than
    ``{"gives": words, "of": [record types], "asks": bool}``."""
    if own is not None and (bad := sorted(set(table) - own)):
        raise ValueError(f"{where}: PROVIDER_GIVES names {', '.join(map(str, bad))}, which this part does not give (PROVIDERS)")
    for name, said in table.items():
        more = said.get("beyond", []) if isinstance(said, dict) else []
        looked = said.get("reads", []) if isinstance(said, dict) else []
        if not (isinstance(said, dict) and set(said) - {"beyond", "reads"} == {"gives", "of", "asks"} and isinstance(said["gives"], str) and said["gives"].strip()
                and isinstance(said["of"], list) and all(isinstance(t, str) for t in said["of"]) and isinstance(said["asks"], bool)
                and isinstance(more, list) and all(isinstance(w, str) and w.strip() for w in more)
                and isinstance(looked, list) and all(isinstance(t, str) for t in looked)):
            raise ValueError(f"{where}: PROVIDER_GIVES {name}: it says gives (words), of (a list of record types) and asks (true or false), "
                             f"and may say reads (a list of record types it looks at and gives nothing of), "
                             f"and beyond (a list of words: what it also uses that no record of those types holds)")


def too_old(m: Pack, versions: dict) -> list[str]:
    """Of what ``m`` builds on, those installed at a version older than it needs (``versions``: id → version), each
    as "dms 23 (needs 24 or later)"."""
    return [f"{r} {versions[r]} (needs {want} or later)" for r, want in m.requires_version.items()
            if r in versions and version_key(versions[r]) < version_key(want)]


# the code tables a part's pack.py brings (ACTIONS, PROVIDERS, STANDINS, GUARDS, OFFERS, CHECKS, GATES, UPGRADES), merged into the
# organization's: a module's upgrades are run as the organization's own are (``Hub.run_pack_upgrades``), under ids of their own
CODE_TABLES = ("actions", "providers", "provider_words", "standins", "guards", "offers", "action_checks", "action_said", "checks", "gates", "writes", "ticks", "outside", "unread", "moved",
               "upgrades", "routes", "viewers", "editing", "agent_reads", "file_fields", "file_changes", "file_answers", "file_fill", "selfchecks", "env")
READ_TABLES = ("outside_read", "unread_read", "action_params", "action_outputs", "provider_gives")  # declared in a pack.py and read, not run: never what is dispatched


def add_module(pack: Pack, m: Pack) -> None:
    """Merge an overlay module's code (actions, providers, guards, checks, stand-ins) into the organization. Its definitions stay
    in the module; lookups span every part. A module may not replace what the organization or another module defines."""
    have = {x.id for x in pack.modules if x is not m}
    missing = [r for r in m.requires if r not in have]
    if missing:
        raise ValueError(f"{m.kind} {m.id} {'needs' if m.kind == 'connector' else 'builds on'} {', '.join(missing)}: install "
                         f"{'it' if len(missing) == 1 else 'them'} first")
    old = too_old(m, {x.id: x.version for x in pack.modules if x is not m})
    if old:
        raise ValueError(f"{m.kind} {m.id} {'needs' if m.kind == 'connector' else 'builds on'} {', '.join(old)}: upgrade "
                         f"{'it' if len(old) == 1 else 'them'} first")
    if m.kind == "connector":
        from .connectors import check_adds_to
        check_adds_to(pack, m, f"the connector {m.id}")
    # check everything before changing anything, so a refused module leaves the organization as it was
    for what in CODE_TABLES:
        mine, theirs = getattr(pack, what), getattr(m, what)
        clash = sorted(k for k in set(mine) & set(theirs) if mine[k] is not theirs[k])
        if clash:
            raise ValueError(f"module {m.id}: {what} {', '.join(clash)} already exist in this organization")
    others = [p for p in pack.all_parts() if p is not m]
    if twice := sorted({a for p in others for a in {*m.actions, *m.action_sources} & {*(p.actions if p is not pack else ()), *p.action_sources}}):
        raise ValueError(f"module {m.id}: actions {', '.join(twice)} already exist in this organization")
    if m.id == "own" or any(str(a).startswith("own.") for a in m.actions):
        raise ValueError(f"module {m.id}: own is reserved for the actions people write in the web (own.<name>)")
    from .web_access import check_action_params, same_server
    check_action_params(m.action_params, set(m.actions) if m.module is not None else None, f"module {m.id}")
    check_action_params(m.action_outputs, set(m.actions) if m.module is not None else None, f"module {m.id}", "ACTION_OUTPUT")
    for s in m.asks.get("mcp") or ():   # one id is one place: what the organization approved for one module is not another's
        if other := next((x.id for x in pack.modules if x.id != m.id for y in x.asks.get("mcp") or ()
                          if y["id"] == s["id"] and not same_server(s, y)), None):
            raise ValueError(f"module {m.id} asks for the outside server {s['id']}, and the module {other} has another one under that id")
    hooks.check_clash(pack, m, f"module {m.id}")
    ids = {r["id"] for p in pack.all_parts() if p is not m for r in p.roles}
    clash = sorted(ids & {r["id"] for r in m.roles})
    if clash:
        raise ValueError(f"module {m.id}: groups {', '.join(clash)} already exist in this organization")
    if m not in pack.modules:
        pack.modules.append(m)
    for what in CODE_TABLES:
        getattr(pack, what).update(getattr(m, what))
    for what in READ_TABLES:  # what its code declares: for the checks only (nova/web_access.py)
        getattr(pack, what).update(getattr(m, what))
    pack.built = [*[b for b in pack.built if b not in m.built], *m.built]


def forked(pack: Pack) -> Pack:
    """A copy of the organization, or of one of its parts, whose lists and tables are its own: changed off to the side and then
    put in place with one assignment, so a request running in another thread sees the old modules or the new, never half."""
    new = copy.copy(pack)
    for name, value in vars(pack).items():
        if type(value) in (dict, list, set):
            setattr(new, name, copy.copy(value))
    new.__dict__.pop("_type_schemes", None)  # worked out from its parts' types
    return new


def part_of_its_own(part: Pack) -> Pack:
    """A copy of a module or a connector as it was read, for ``left_out_of`` and ``left_out_returned`` to change."""
    new = forked(part)
    new.data_classes, new.organization = copy.deepcopy(part.data_classes), copy.deepcopy(part.organization)
    return new


def remove_module(pack: Pack, m: Pack) -> None:
    """Undo ``add_module`` (an install that failed part way, or a module taken out)."""
    if m in pack.modules:
        pack.modules.remove(m)
    for what in CODE_TABLES:
        mine = getattr(pack, what)
        for k, v in getattr(m, what).items():
            if mine.get(k) is v:
                del mine[k]
    for what in READ_TABLES:
        mine = getattr(pack, what)
        for k, v in getattr(m, what).items():
            if mine.get(k) == v:
                del mine[k]
    pack.built = [b for b in pack.built if b not in m.built]


_LEGACY = Path(__file__).with_name("legacy_digests.json")


def legacy_digests() -> dict[str, str]:
    """``{older digest: digest}`` for the units Nova ships (modules, connectors, example overlays), as they were when their
    definitions were TOML: what a review or an install recorded then, in bytes, is the digest of what the same files say
    now (``nova/definitions.py``). Written by ``scripts/legacy_digests.py``; units in other places are noted by the hub."""
    try:
        return json.loads(_LEGACY.read_text())
    except (OSError, ValueError):
        return {}
