"""What is decided under Settings, beyond record types: the lists of groups that say who may do what, the law the
organization works under, the settings its overlay declares, the models off the premises an agent may use (and read files
on), and the addresses agents with internet access may read.

Each is proposed by one policy owner and approved, signed, by another, as a record type is: nothing a person types here
changes access or sends data anywhere at once. A proposal is one document of ``policy_changes`` per version (``kind``,
``key``, ``payload``); a newer proposal for the same thing replaces one still waiting, and approving it checks it against
what is in force then. What an approval puts in force is kept where the rest of the organization keeps it: access lists in
the tuples, settings in ``organization_local`` (on top of the overlay's own), listed models in ``hosted_listings`` (and the
overlay's own entries the organization stopped in ``hosted_stopped``), the addresses, the per-agent internet tools and
mentions, and what was approved of what modules ask to reach (``internet_asked``) in ``internet_local``. The organization's own version always wins over the overlay's. Other things the overlay
pinned and the organization changed here (models, internet) come back from an upgrade as a proposal with a diff
(``overlay``, :mod:`nova.overlay_diff`). What a module brought changes by a reviewed upgrade of it. The overlay's groups and
schemes are its own: their words come from its files. A group may be made here too (``nova/groups.py``), and a person changes
who is in any group on the people page.

Mixed into Hub."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

from . import context_actions
from . import fetches, field_lines
from . import permission_lines
from .credentials import CODE
from .db import utcnow
from .setup_flow import AGENTS, OUTSIDE, PEOPLE, RULES
from . import actions as actionsmod
from .store import DESC

# which workflow of what is asked for says who approves a change of each kind (``nova/setup_flow.py``); any kind not named is ``RULES``'s
ASK_OF = {CODE: PEOPLE, "frames": AGENTS, "internet": OUTSIDE, "hosted": OUTSIDE}
KINDS = {"setting": "setting", "hosted": "model off the premises",
         "internet": "internet access", "overlay": "overlay change", "access": "access list",
         "frames": "Frames every agent is given", "sign_in": "groups people get by signing in", "group": "groups", "group_chat": "groups",
         "space_permissions": "permission specification of a space", CODE: "way in of a member"}
# why a proposal of the kind ``own_access`` (a record type's own lists, to 1.350) is closed and not approved
OWN_ACCESS_GONE = "Who may do what with a record type's records is said in permission specifications now, not by lists of the type."
CORE_LABELS = {"jurisdiction": "Jurisdiction", "privacy_law": "Privacy law", "data_residency": "Where the data stays"}


def _same(a, b) -> bool:
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


class PolicyMixin:
    # ------------------------------------------------------------------ what was made under Settings
    def _made_rows(self) -> tuple[list[dict], list[dict]]:
        """The roles and the data classes made under Settings (``made_by`` names who proposed them). Asked on every read of the
        types (a record write asks for them a hundred times), so a request reads the two tables once (``_row_once``) and a
        write to either one ends the keeping (``_definition_written``)."""
        return self._row_once(("made",), lambda: ([r for r in self._group_rows() if r.get("made_by") is not None], self._made_classes()))

    def _made_classes(self) -> list[dict]:
        """The data classes made under Settings. The same query brings the row of the specifications' own class, which says whether any of
        them limits a field (``field_lines.lines``)."""
        from . import permission_lines
        rows = self.db.data_classes.find({"$or": [{"made_by": {"$ne": None}}, {"_id": permission_lines.SCHEME}]}, sort="name")
        self._defs[("fields somewhere",)] = any(r["id"] == permission_lines.SCHEME and bool(r.get("has_fields")) for r in rows)
        return [r for r in rows if r.get("made_by") is not None]

    def _group_rows(self) -> list[dict]:
        """Every group as it is kept, by name, read once a request: for those made under Settings and for the list a field offers."""
        return self._row_once(("groups",), lambda: self.db.roles.find({}, sort="name"))

    def policy_changes(self, kind: str | None = None, key: str | None = None, status: str | None = None) -> list[dict]:
        flt: dict = {}
        for k, v in (("kind", kind), ("key", key), ("status", status)):
            if v:
                flt[k] = v
        return self.db.policy_changes.find(flt, sort=[("created_at", DESC)])

    def policy_waiting(self, kind: str | None = None) -> list[dict]:
        """Changes proposed and not yet approved, oldest first."""
        return sorted(self.policy_changes(kind, status="proposed"), key=lambda r: r["created_at"])

    def policy_pending(self, kind: str, key: str) -> dict | None:
        return self.db.policy_changes.find_one({"kind": kind, "key": key, "status": "proposed"},
                                               sort=[("version", DESC)])

    def policy_history(self, kind: str, key: str) -> list[dict]:
        return self.db.policy_changes.find({"kind": kind, "key": key}, sort=[("version", DESC)])

    def setting_label(self, key: str) -> str:
        g = self.declared_groups().get(key)
        return g["label"] if g else CORE_LABELS.get(key, key)

    # ------------------------------------------------------------------ the one way a change is proposed, approved, withdrawn
    def _may_propose(self, actor: dict, kind: str) -> None:
        """Refuses whoever may not propose a change of the kind, before anything is said of what they asked for."""
        from .hub import Denied
        if actor.get("kind") != "person" or actor.get("status") != "active":
            raise Denied("a change to the organization's settings is proposed by a person")
        self.require(actor, "policy_owner", "organization:main", f"propose a change to the {KINDS[kind]}")

    def _policy_propose(self, actor: dict, kind: str, key: str, payload: dict, note: str, title, summary,
                        href: str, exclude=()) -> dict:
        if kind != CODE:   # (a member admin asks for one: ``setup_code_refusal`` has said that they may)
            self._may_propose(actor, kind)
        with self.db:
            waited = self.policy_pending(kind, key)
            for old in self.db.policy_changes.find({"kind": kind, "key": key, "status": "proposed"}):
                self._withdraw_policy(actor, old, "a newer proposal replaces it")
            version = (self.db.policy_changes.max("version", {"kind": kind, "key": key}) or 0) + 1
            row = {"_id": f"{kind}|{key}@{version}", "kind": kind, "key": key, "version": version, "status": "proposed",
                   "payload": payload, "author": actor["id"], "note": str(note or "")[:300], "created_at": utcnow(),
                   "approved_by": None, "approved_at": None}
            row["rule"] = self.kept_rule(ASK_OF.get(kind, RULES), waited)   # it keeps the rule it was asked under
            self.db.policy_changes.insert(row)
            seq = self.track.append(actor, "policy.proposed", f"policy:{kind}:{key}",
                                    data={"kind": kind, "key": key, "version": version, "note": row["note"],
                                          "payload": payload})
            self._tell_approvers(actor, seq, set(exclude), title, summary, href, waits=f"policy:{kind}:{key}")
        return row

    def _second_person(self, actor: dict, author: str, what: str = "approve a change to the organization's settings",
                       alone: str = "", row: dict | None = None) -> dict:
        """Whoever approves a change is a policy owner other than who proposed it, and not their sponsor, nor someone who
        issued them a credential still in use (the rule a record type's approval holds, ``_approvable``); unless ``row`` is of
        something whose second person Setup's workflow says, and it asked for none (``second_person_asked``)."""
        from .hub import Denied
        if actor.get("kind") != "person":
            raise Denied("a change to the organization's settings is approved by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", what)
        return self._approval_alone(actor, row or {"author": author}, alone)   # {} or what the owner approving alone carries

    def policy_ask_refusal(self, actor: dict, kind: str) -> str | None:
        """``ask_refusal`` for a change of the kind."""
        return self.ask_refusal(actor, ASK_OF.get(kind, RULES))

    def approve_policy(self, actor: dict, kind: str, key: str, version: int, meaning: str = "", alone: str = "",
                       frames_read=()) -> dict:
        """A policy owner other than the proposer puts a proposed change in force, signing what it says (the organization's
        owner alone, with a reason in ``alone``). ``frames_read``: as :meth:`Hub.approve_agent_profile` takes it."""
        from .hub import Denied, Invalid
        row = self.db.policy_changes.get(f"{kind}|{key}@{int(version)}")
        if not row or row["status"] != "proposed":
            raise Invalid("only a proposed change can be approved")
        if kind == "own_access":
            raise Invalid(OWN_ACCESS_GONE)
        if kind not in KINDS:
            raise Invalid("a role or an access class asked for in an older Nova is no longer changed here: propose a new group "
                          "on Who may do what, and who may do what in a permission specification")
        words = self.policy_words(row)
        title = str(words.get("title") or "")
        # a change to who may do what says which one in the refusal, not "the organization's settings"
        extra = self._second_person(actor, row["author"], alone=alone, row=row,
                                    **({"what": "approve a change to " + title.removeprefix("Change ")}
                                       if kind == "access" and title.startswith("Change ") else {}))
        if why := self.policy_ask_refusal(actor, kind):
            raise Denied(why)
        if kind == "frames":
            self._frames_were_read(self.frame_changes(row["payload"].get("was") or [], row["payload"]["frames"]), frames_read)
        digest = hashlib.sha256(json.dumps(row["payload"], sort_keys=True).encode()).hexdigest()
        meaning = meaning or f"I approve this change to the {KINDS[kind]}: {words['title']}"
        if extra:
            meaning = self._alone_meaning(meaning)
        with self._definitions_change():
            getattr(self, f"_apply_{kind}")(actor, {**row, "_alone": alone})
            self.db.policy_changes.update({"kind": kind, "key": key, "status": "active"}, {"$set": {"status": "retired"}},
                                          many=True)
            n = self.db.policy_changes.update({"_id": row["_id"], "status": "proposed"},
                                              {"$set": {"status": "active", "approved_by": actor["id"],
                                                        "approved_at": utcnow()}})
            if n != 1:
                raise Invalid("that change is no longer proposed")
            self._settle_approval(f"policy:{kind}:{key}")
            self.track.append(actor, "policy.approved", f"policy:{kind}:{key}",
                              data={"kind": kind, "key": key, "version": row["version"], "asked_by": row["author"],
                                    "payload_sha256": digest, **extra},
                              signed={"kind": kind, "key": key, "version": row["version"], "meaning": meaning,
                                      "payload_sha256": digest})
            self._defs_reset()
        return self.db.policy_changes.get(row["_id"])

    def withdraw_policy(self, actor: dict, kind: str, key: str, version: int, reason: str = "") -> None:
        """Its author withdraws a proposed change, or a policy owner declines it."""
        from .hub import Denied, Invalid
        with self.db:
            row = self.db.policy_changes.get(f"{kind}|{key}@{int(version)}")
            if not row or row["status"] != "proposed":
                raise Invalid("only a proposed change can be withdrawn or declined")
            if row["author"] != actor["id"] and not self.is_policy_owner(actor):
                raise Denied("only its author or a policy owner may withdraw a proposed change")
            self._withdraw_policy(actor, row, str(reason or "")[:300])
            self._settle_approval(f"policy:{kind}:{key}")

    def _withdraw_policy(self, actor: dict, row: dict, reason: str) -> None:
        self.db.policy_changes.set(row["_id"], {"status": "withdrawn"})
        if row["kind"] == CODE:   # and the code that waited for it never works
            self.db.setup_codes.update({"waits": row["_id"], "used_at": None}, {"$set": {"used_at": "superseded " + utcnow()}}, many=True)
        self.track.append(actor, "policy.withdrawn", f"policy:{row['kind']}:{row['key']}",
                          data={"kind": row["kind"], "key": row["key"], "version": row["version"], "reason": reason})

    # ------------------------------------------------------------------ what a proposal says, in words
    def policy_words(self, row: dict) -> dict:
        """``{"title", "lines"}``: what approving the change does, in plain words, for the page and the notice."""
        kind, key, p = row["kind"], row["key"], row["payload"]
        if kind == "access":
            return self._access_words(row)
        if kind == CODE:
            return self._code_words(row)
        if kind == "group":
            return self._group_words(row)
        if kind == "group_chat":
            return self._group_chat_words(row)
        if kind == "own_access":   # made in an older Nova: read in the history
            rt = self.record_types().get(key)
            return {"title": f"Give {rt.label if rt else key} records their own access", "lines": [OWN_ACCESS_GONE]}
        if kind == "frames":
            return self._frames_words(row)
        if kind == "space_permissions":
            return self._space_permissions_words(row)
        if kind == "sign_in":
            return self._sign_in_words(row)
        if kind == "setting":
            now = self.organization.get(key)
            if "values" in p:
                g = self.declared_groups().get(key) or {"label": key, "fields": []}   # (a form retired since: nothing of it is named)
                names = {f["name"]: f for f in g["fields"]}
                cur = self.group_values(key)
                said = self.setting_value_text
                lines = [f"{names[n]['label']}: {said(names[n], v) or 'nothing'} (was {said(names[n], cur.get(n)) or 'nothing'})"
                         for n, v in p["values"].items() if n in names]
                return {"title": f"Change the {g['label']} settings", "lines": lines}
            label = CORE_LABELS.get(key, key)
            return {"title": f"Change {label[:1].lower() + label[1:]}",
                    "lines": [f"{label}: {p['value'] or 'nothing'} (was {str(now or '') or 'nothing'})"]}
        if kind == "hosted":
            who = self.member_name_of(p["agent"])
            named = self._profile_names(p["agent"], p.get("replaces") or p["spec"]) if (
                p.get("stop") or p.get("remove") or p.get("replaces")) else ""
            if p.get("stop") or p.get("remove"):
                lines = ([f"{who} may no longer use {p['spec']}, a model that sends what it reads off the premises."]
                         if p.get("stop") else
                         [f"The listing made here for {p['spec']} is taken away: {who} goes back to what the overlay says of it, "
                          f"if it says anything."])
                return {"title": f"Stop {who} using {p['spec']}" if p.get("stop") else f"Take away the listing of {p['spec']} for {who}",
                        "lines": lines + ([named] if named and p.get("stop") else [])}
            what = self._hostable(p["spec"]) or self.hosted_models(p["agent"]).get(p["spec"]) \
                or self.pack_listed(p["agent"], p["spec"]) or {}
            lines = [f"{who} may use {p['spec']}"
                     + (f", run by {what['provider']} ({what.get('region') or 'outside'})" if what.get("provider") else "")
                     + ". What it is given goes there."]
            lines.append(f"{who} may be given files on it (their words, pictures and bytes go there too)." if p.get("files")
                         else f"{who} is given no files on it: it answers from what an agent here read.")
            if p.get("replaces"):
                lines.insert(0, f"{who} stops using {p['replaces']}, which the organization listed before.")
                if named:
                    lines.append(named)
            return {"title": (f"Let {who} use {p['spec']} instead of {p['replaces']}" if p.get("replaces")
                              else f"Let {who} use {p['spec']}") + (" and read files" if p.get("files") else ""),
                    "lines": lines}
        if kind == "overlay":
            return {"title": p["title"], "lines": list(p["lines"])}
        if key.startswith("agent:"):
            who = self.member_name_of(p["agent"])
            names = {t["name"]: t["label"][:1].lower() + t["label"][1:]
                     for t in self.internet_tools_available(p["agent"]) + self.internet_tools_asked()}
            lines = []
            if p.get("tools") is not None:
                lines.append(f"{who} may read the internet with: " + ", ".join(names.get(t, t) for t in p["tools"])
                             if p["tools"] else f"{who} has no internet access.")
                if p["tools"]:
                    lines.append("It writes nothing in Nova but the draft of a step a person then decides.")
                    skills = ((self.db.members.get(p["agent"]) or {}).get("profile") or {}).get("skills", [])
                    lines += [f"As things stand, {x}." for x in context_actions.gives(self, p["agent"], skills, web=True)]
                    own = (self.db.get_setting(self.INTERNET_LOCAL, {}) or {}).get("own") or {}
                    lines += [f"{o['title']} can change things outside with: {', '.join(o['spec']['added']['writes'])}."
                              for n, o in own.items() if n in p["tools"] and o["spec"] and o["spec"]["added"]["writes"]]
                lines += [f"This also approves {self._asked_said(x)}" for x in p.get("along") or ()]
            if p.get("comments") is not None:
                lines.append(f"{who} may answer a person's mention of it with a comment in that thread."
                             if p["comments"] else f"{who} does not answer mentions.")
            return {"title": f"Change what {who} may read on the internet" if p.get("tools") is not None
                    else f"Change whether {who} answers mentions", "lines": lines}
        if key.startswith("fetch:"):
            if p.get("drop"):
                return {"title": f"Stop fetching: {p['title']}", "lines": [f"The action's next fetch from {p['spec']['address']} is refused."]}
            return {"title": f"Approve fetching for {p['title']}", "lines": [self._place_said(p)]}
        if key != "allow_domains":
            if p.get("drop"):
                return {"title": f"No agent may use this any more: {p['title']}",
                        "lines": [("It was added here." if p.get("own") else f"{' and '.join(p['by'])} asks for it.")
                                  + " Every agent that has it loses it."]}
            if p.get("own"):
                return self._own_words(p)
            has = [self.member_name_of(a) for a in self._agents_named(key)]
            return {"title": f"Approve what {' and '.join(p['by'])} asks to reach: {p['title']}",
                    "lines": [self._asked_said(p),
                              f"{', '.join(has)} had it and may use it again at once." if has else
                              "This gives it to no agent: which agent uses it is changed agent by agent, on the same page."]}
        add, drop = p.get("add") or [], p.get("drop") or []
        lines = ([f"Agents with internet access may read: {', '.join(add)}"] if add else []) + (
            [f"Agents with internet access may no longer read: {', '.join(drop)}"] if drop else [])
        return {"title": "Change the addresses agents may read", "lines": lines}

    @staticmethod
    def _setting_text(v) -> str:
        if isinstance(v, bool):
            return "yes" if v else "no"
        if isinstance(v, list):
            return ", ".join(str(x) for x in v)
        return "" if v is None else str(v)

    def setting_value_text(self, f: dict, v) -> str:
        """A field's value in words: a person by their name, a group by its own."""
        if v and isinstance(v, str) and f.get("kind") == "person":
            return self.member_name_of(v)
        if v and f.get("kind") == "group":
            return next((r.get("name") or v for r in self.roles() if r["id"] == v), v)
        if self.held_in_file(f, v):
            return "written in the organization's file"
        return self._setting_text(v)

    def _class_label(self, cid: str) -> str:
        """What the lists ``cid`` are of, by name: an access scheme, or the types that a line of a permission specification names (never which
        specification that is: not everybody may open one)."""
        if cid.startswith(field_lines.PREFIX):
            return field_lines.label(self, cid)
        if (of := permission_lines.named_lists(self).get(cid)) is not None:
            types, made = self.record_types_for_reading(), of[1].get("from")
            if made and all(t in types and types[t].data_class == made for t in of[1]["types"]):
                cid = made   # (a line of Standard that is about what it was made from: said as that was)
            else:
                return ", ".join(self.records_words(t) for t in of[1]["types"])
        row = self.db.data_classes.get(cid)
        return (row or {}).get("name") or next((d.get("name") for d in self.pack.all_data_classes() if d["id"] == cid), cid)

    def member_name_of(self, mid: str) -> str:
        row = self.db.members.get(mid)
        return (row or {}).get("name") or mid

    # ------------------------------------------------------------------ the organization's own groups and schemes
    def _pack_words_upgraded(self, actor: dict, p, root: int) -> None:
        """What an upgrade of the organization's pack ``p`` does to the words of its own groups and schemes: each takes the
        pack's new name and description. (They are the overlay's: nothing here changes them but an upgrade of it.)"""
        for kind, table, items in (("role", self.db.roles, p.roles), ("data_class", self.db.data_classes, p.data_classes)):
            for item in items:
                rid = item["id"]
                row = table.get(rid)
                if not row or row.get("made_by") or row.get("module"):
                    continue
                new = {"name": item.get("name", rid), "description": " ".join(str(item.get("description") or "").split())}
                words = {k: v for k, v in new.items() if row.get(k) != v}
                if words:
                    table.set(rid, words)
                    self.track.append(actor, "role.words_set" if kind == "role" else "data_class.words_set", f"{kind}:{rid}",
                                      cause=root, data={"words": words, "was": {k: row.get(k) for k in words}})

    # ------------------------------------------------------------------ settings
    def setting_fields(self, key: str) -> list[dict]:
        """The fields a setting is proposed by: a declared group's, or the single text of one of the law's."""
        if key in self.declared_groups():
            return self.declared_groups()[key]["fields"]
        return [{"name": "value", "label": CORE_LABELS[key], "kind": "text", "help": "", "required": False}]

    def setting_said_by(self, key: str) -> dict[str, dict]:
        """Who says what holds of each field of a declared group: ``{name: {"by": "here" | "overlay" | "", "overlay": what the overlay's
        file says, where that is another value than the one that holds}}``. ``here``: a change approved on its page, which stands over the file."""
        said, here = (v if isinstance(v := (self.db.get_setting(k, {}) or {}).get(key), dict) else {} for k in ("organization", "organization_local"))
        return {n: {"by": "here" if n in here else "overlay" if said.get(n) not in (None, "", []) else "",
                    **({"overlay": said[n]} if n in here and said.get(n) not in (None, "", []) and not _same(said[n], here[n]) else {})}
                for n in (f["name"] for f in self.declared_groups()[key]["fields"])}

    @staticmethod
    def held_in_file(f: dict, v) -> bool:
        """Whether the value of a setting's field is more than the page's control for it can hold, a list or a table written in the
        organization's file: the page shows it and sends nothing, so that saving the form does not write its words over it."""
        return isinstance(v, dict) or isinstance(v, list) and (f["kind"] != "words" or not all(isinstance(x, str) for x in v))

    def clean_setting(self, key: str, given: dict) -> dict:
        """The values of a setting's fields as they are kept, checked (``{field: value}``). A field the form did not
        carry is left as it is."""
        limit = 200 if key in CORE_LABELS else 300
        return {f["name"]: self.clean_field(f, given[f["name"]], limit) for f in self.setting_fields(key) if f["name"] in given}

    def clean_field(self, f: dict, v, limit: int = 300):
        """One field's value as it is kept, checked."""
        from .hub import Invalid
        label = f["label"]
        kind = f["kind"]
        if kind == "yes_no":
            v = v is True or str(v).lower() in ("1", "true", "yes", "on")
        elif kind == "number":
            if str(v).strip() == "":
                if f.get("required"):
                    raise Invalid(f"{label}: give a number")
                v = None
            else:
                try:
                    num = float(str(v).strip())
                except ValueError:
                    raise Invalid(f"{label}: give a number") from None
                v = int(num) if num == int(num) else num
                if f.get("min") is not None and v < f["min"] or f.get("max") is not None and v > f["max"]:
                    raise Invalid(f"{label}: a number from {f.get('min', 'any')} to {f.get('max', 'any')}")
        elif kind == "words":
            if isinstance(v, str):
                v = re.split(r"[,\n]", v)
            v = [" ".join(str(x).split()) for x in (v or []) if str(x).strip()]
            if f.get("choices"):
                if bad := [x for x in v if x not in f["choices"]]:
                    raise Invalid(f"{label}: {', '.join(bad)} is not one of {', '.join(f['choices'])}")
                v = [c for c in f["choices"] if c in v]
            if any(len(x) > 100 for x in v):
                raise Invalid(f"{label}: each is at most 100 characters")
            if f.get("required") and not v:
                raise Invalid(f"{label}: give at least one")
        elif kind == "url":
            v = str(v or "").strip()
            if v:
                try:
                    parts = urlsplit(v) if len(v) <= 300 and not re.search(r"[\s\x00-\x1f\x7f]", v) else None
                    host = parts.hostname if parts else None
                except ValueError:
                    parts = host = None
                if parts is None or parts.scheme.lower() != "https" or not host or "@" in parts.netloc:
                    raise Invalid(f"{label}: give an https address, such as https://example.org/page")
            elif f.get("required"):
                raise Invalid(f"{label}: give an https address")
        elif kind == "person":
            v = str(v or "").strip()
            if v:
                m = self.db.members.get(v)
                if not m or m["kind"] != "person" or m["status"] != "active":
                    raise Invalid(f"{label}: {v} is not a person here who is switched on")
            elif f.get("required"):
                raise Invalid(f"{label}: choose a person")
        elif kind == "long":
            v = str(v or "").replace("\r\n", "\n").strip()
            if len(v) > 4000:
                raise Invalid(f"{label}: at most 4000 characters")
            if f.get("required") and not v:
                raise Invalid(f"{label}: this cannot be empty")
        elif kind == "amount":
            v = str(v if v is not None else "").strip()
            if v and not re.fullmatch(r"-?\d{1,15}(\.\d{1,2})?", v):
                raise Invalid(f"{label}: give an amount, such as 1250.00")
            if v:
                v = f"{Decimal(v):.2f}"
            elif f.get("required"):
                raise Invalid(f"{label}: give an amount")
        elif kind == "date":
            v = str(v or "").strip()
            if v:
                try:
                    v = date.fromisoformat(v).isoformat()
                except ValueError:
                    raise Invalid(f"{label}: give a date, such as 2027-01-31") from None
            elif f.get("required"):
                raise Invalid(f"{label}: give a date")
        elif kind == "group":
            v = str(v or "").strip()
            if v:
                if v not in {r["id"] for r in self.roles()}:
                    raise Invalid(f"{label}: there is no group {v!r}")
            elif f.get("required"):
                raise Invalid(f"{label}: choose a group")
        elif kind == "choice":
            v = str(v or "").strip()
            if v not in f["choices"] and not (v == "" and not f.get("required")):
                raise Invalid(f"{label}: choose one of {', '.join(f['choices'])}")
        else:
            v = " ".join(str(v or "").split())
            if len(v) > limit:
                raise Invalid(f"{label}: at most {limit} characters")
            if f.get("required") and not v:
                raise Invalid(f"{label}: this cannot be empty")
        return v

    def propose_setting(self, actor: dict, key: str, given: dict, note: str = "") -> dict:
        """Propose new values for the law the organization works under (``jurisdiction``, ``privacy_law``,
        ``data_residency``) or for the fields of a settings group its overlay declares. Another policy owner approves."""
        from .hub import Invalid
        if key not in self.ORGANIZATION_PROPOSED and key not in self.declared_groups():
            raise Invalid(f"{key!r} is not a setting that is proposed here")
        values = self.clean_setting(key, given)
        now = self.organization.get(key)
        if key in self.declared_groups():
            cur = self.group_values(key)
            values = {n: v for n, v in values.items() if not _same(cur.get(n), v) and not (v in ("", None, []) and n not in cur)}
            if not values:
                raise Invalid("those are the settings as they are: there is nothing to propose")
            payload = {"values": values}
        else:
            if values.get("value", "") == str(now or ""):
                raise Invalid("that is the setting as it is: there is nothing to propose")
            payload = {"value": values["value"]}
        label = self.setting_label(key)
        return self._policy_propose(actor, "setting", key, payload, note, f"A change to {label} waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed a change to {label}. {self.approver_of(RULES, True)} "
                                    f"approves it, on its page under Settings.", self.setting_href(key))

    def policy_href(self, row: dict) -> str:
        """Where the change is read and approved."""
        if row["kind"] == "access":
            return self.access_href(row["key"])
        if row["kind"] in ("group", "group_chat"):
            return self.GROUPS_HREF
        if row["kind"] == CODE:
            return f"/team/{row['key']}"
        if row["kind"] == "own_access":
            return f"/define/types/{row['key']}"
        if row["kind"] == "frames":
            return "/settings/frames"
        if row["kind"] == "space_permissions":   # the space may be one its approver may not open
            asked = next(iter(self.policy_history(row["kind"], row["key"])), None)
            return f"/records/{asked['payload']['to'] if asked else permission_lines.STANDARD}"
        if row["kind"] == "sign_in":
            return "/settings/sign-in-groups"
        return {"setting": self.setting_href(row["key"])}.get(row["kind"], "/settings/data-location")

    def setting_href(self, key: str) -> str:
        return f"/settings/declared/{key}" if key in self.declared_groups() else "/settings/data-location"

    def _apply_setting(self, actor: dict, row: dict) -> None:
        from .hub import Invalid
        key, p = row["key"], row["payload"]
        local = dict(self.db.get_setting("organization_local", {}) or {})
        before = self.group_values(key) if key in self.declared_groups() else self.organization.get(key)
        if key in self.declared_groups():
            values = self.clean_setting(key, p["values"])  # the group may have changed since it was proposed
            local[key] = {**(local.get(key) if isinstance(local.get(key), dict) else {}), **values}
            after = {**(before if isinstance(before, dict) else {}), **values}
            changed = {n: {"from": (before or {}).get(n) if isinstance(before, dict) else None, "to": v}
                       for n, v in values.items()}
        elif key in self.ORGANIZATION_PROPOSED:
            value = self.clean_setting(key, {"value": p["value"]})["value"]
            local[key], after = value, value
            changed = {key: {"from": before, "to": value}}
        else:
            raise Invalid(f"{key!r} is not a setting that is proposed here")
        self.db.set_setting("organization_local", local)
        self.track.append(actor, "organization.changed", f"organization:{self.organization.get('id', 'main')}",
                          data={"changed": changed, "asked_by": row["author"]})

    # ------------------------------------------------------------------ models off the premises, and reading files on them
    HOSTED_STOPPED = "hosted_stopped"   # ``agent|spec`` of the overlay's own entries the organization stopped using

    def hosted_stopped(self) -> set[str]:
        return set(self.db.get_setting(self.HOSTED_STOPPED, []) or [])

    def pack_hosted(self) -> list[dict]:
        """The overlay's ``[[models.hosted]]`` entries as it wrote them (before what the organization stopped)."""
        return list((getattr(self.pack, "models", None) or {}).get("hosted") or [])

    def pack_listed(self, agent: str, spec: str) -> dict | None:
        """What the overlay itself says of ``agent`` on ``spec`` (``{provider, region, files?}``), stopped here or not."""
        from .pack import hosted_for
        return hosted_for({"hosted": self.pack_hosted()}, agent).get(spec)

    def pack_hosted_now(self) -> list[dict]:
        """The overlay's entries less the pairs of an agent and a model the organization stopped using here: the
        organization's own version wins over the overlay's."""
        stopped = self.hosted_stopped()
        if not stopped:
            return self.pack_hosted()
        out = []
        for e in self.pack_hosted():
            for spec in e["models"]:
                agents = [a for a in e["agents"] if f"{a}|{spec}" not in stopped]
                if agents:
                    out.append({**e, "models": [spec], "agents": agents})
        return out

    def _profile_names(self, agent: str, spec: str) -> str:
        """Words for a proposal that takes ``spec`` away from ``agent``, when its profile still names it (else nothing)."""
        row = self.db.members.get(agent) or {}
        if (row.get("profile") or {}).get("model") != spec:
            return ""
        return (f"{row.get('name') or agent}'s profile still names {spec}: until it is moved to another model, what it "
                f"asks of that model is refused, plainly, and the profile says so.")

    def model_unlisted(self, member: dict | None) -> str | None:
        """In words, that an agent's profile names a model off the premises the organization no longer lists for it (stopped
        under Settings, or taken away by an upgrade): what it asks of the model is refused until it is moved to another model or
        the model is listed again. None when all is as it should be."""
        if not member or member.get("kind") != "agent":
            return None
        spec = (member.get("profile") or {}).get("model") or ""
        if not spec or not self.off_premises(spec) or spec in self.hosted_models(member["id"]):
            return None
        return (f"{member.get('name') or member['id']}'s profile names {spec}, which sends what it is given off the premises, "
                f"and the organization no longer lists it for this agent. What the agent asks of it is refused until its "
                f"profile names another model, or a policy owner lists {spec} for it again under Settings, Where data goes.")

    def propose_hosted(self, actor: dict, agent: str, spec: str, *, files: bool = False, remove: bool = False,
                       stop: bool = False, replaces: str = "", note: str = "") -> dict:
        """Propose that an agent may use a model off the premises (and be given files on it), or no longer may, or uses
        another model instead (``replaces``). ``stop``: no longer, even where the overlay lists it (the organization's own
        version wins over the overlay's, and over its upgrades); ``remove``: take away only the listing made here. The
        server must allow such models too."""
        from .hub import Invalid
        target = self.db.members.get(agent)
        spec = str(spec or "").strip()
        replaces = str(replaces or "").strip()
        if not target or target["kind"] != "agent":
            raise Invalid("name an agent")
        if not spec or not self.off_premises(spec):
            raise Invalid(f"{spec or 'that'} runs on the premises: only a model that sends data off the premises is listed here")
        mine = self.db.hosted_listings.get(f"{agent}|{spec}")
        listed = self.hosted_models(agent).get(spec)
        lid = f"{agent}|{spec}"
        who = target["name"]
        if remove and not stop and (mine is None or self.pack_listed(agent, spec) is None):
            stop, remove = True, False   # nothing of the overlay's below the listing made here: taking it away is stopping it
        if stop or remove:
            if stop and listed is None:
                raise Invalid(f"{spec} is not listed for {who}")
            payload = {"agent": agent, "spec": spec, **({"stop": True} if stop else {"remove": True})}
        else:
            if replaces:
                if not self.off_premises(replaces) or self.hosted_models(agent).get(replaces) is None:
                    raise Invalid(f"{replaces} is not listed for {who}: there is nothing to replace")
                if replaces == spec:
                    raise Invalid("name another model to use instead")
            what = self._hostable(spec)
            back = lid in self.hosted_stopped() and self.pack_listed(agent, spec)   # the overlay's, stopped here, used again
            if not listed and not what and not back:
                why = getattr(self.models, "not_hosted", lambda n: None)(spec.partition("/")[0])
                raise Invalid(f"{spec} cannot be listed here" + (f": {why}" if why else ": only a reviewed upgrade of the "
                                                                  "organization's overlay lists a model of that kind"))
            if not listed and not back:
                why = self.models.not_hosted(spec.partition("/")[0])
                if why:
                    raise Invalid(why)
            have_files = bool((listed or {}).get("files"))
            if listed and have_files == bool(files) and not replaces:
                raise Invalid(f"{who} may use {spec}" + (" and be given files on it" if files else " and is given no files "
                              "on it") + " already: there is nothing to propose")
            if listed and replaces:
                raise Invalid(f"{who} may use {spec} already: stop {replaces} instead")
            payload = {"agent": agent, "spec": spec, "files": bool(files), **({"replaces": replaces} if replaces else {})}
        words = self.policy_words({"kind": "hosted", "key": lid, "payload": payload})
        return self._policy_propose(actor, "hosted", lid, payload, note,
                                    f"A change to what {who} sends off the premises waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed: {words['title']}. {self.approver_of(OUTSIDE, True)} "
                                    f"approves it, on Settings under Where data goes.", "/settings/data-location")

    def _unlist_hosted(self, actor: dict, row: dict, agent: str, spec: str, *, stop: bool) -> None:
        """Take ``spec`` away from ``agent``: the listing made here, and with ``stop`` the overlay's own entry too (kept apart
        as stopped, so an upgrade of the overlay never lists it again by itself)."""
        from .hub import Invalid, member_ref
        lid = f"{agent}|{spec}"
        mine = self.db.hosted_listings.get(lid)
        theirs = stop and self.pack_listed(agent, spec) is not None and lid not in self.hosted_stopped()
        if mine is None and not theirs:
            raise Invalid(f"{spec} is not listed for {self.member_name_of(agent)} now")
        if mine is not None:
            self.db.hosted_listings.delete({"_id": lid})
        if theirs:
            self.db.set_setting(self.HOSTED_STOPPED, sorted(self.hosted_stopped() | {lid}))
        self.track.append(actor, "agent.hosted_unlisted", member_ref(agent),
                          data={"spec": spec, "asked_by": row["author"], "approved_by": actor["id"],
                                "stopped_the_overlays": bool(theirs)})

    def _apply_hosted(self, actor: dict, row: dict) -> None:
        from .hub import Invalid, member_ref
        p = row["payload"]
        agent, spec = p["agent"], p["spec"]
        target = self.db.members.get(agent)
        if not target or target["kind"] != "agent":
            raise Invalid(f"{agent} is not an agent now")
        lid = f"{agent}|{spec}"
        if p.get("stop") or p.get("remove"):
            self._unlist_hosted(actor, row, agent, spec, stop=bool(p.get("stop")))
            return
        if p.get("replaces"):
            self._unlist_hosted(actor, row, agent, p["replaces"], stop=True)
        back = lid in self.hosted_stopped() and self.pack_listed(agent, spec) is not None
        if back:
            self.db.set_setting(self.HOSTED_STOPPED, sorted(self.hosted_stopped() - {lid}))
        listed = self.hosted_models(agent).get(spec)
        what = listed or self._hostable(spec)
        if not what:
            raise Invalid(f"{spec} cannot be listed here now: propose it again")
        why = self.models.not_hosted(spec.partition("/")[0])
        if why and not listed:
            raise Invalid(why)
        if back and bool(listed.get("files")) == bool(p.get("files")) and self.db.hosted_listings.get(lid) is None:
            self.track.append(actor, "agent.hosted_listed", member_ref(agent),
                              data={"spec": spec, "provider": what["provider"], "region": what["region"],
                                    "files": bool(p.get("files")), "version": row["version"], "asked_by": row["author"],
                                    "approved_by": actor["id"], "the_overlays": True})
            return   # the overlay's own entry, as it says it: nothing of the organization's to keep beside it
        doc = {"_id": lid, "agent_id": agent, "spec": spec, "provider": what["provider"], "region": what["region"],
               "version": row["version"], "author": row["author"], "approved_by": actor["id"], "approved_at": utcnow(),
               "files": 1 if p.get("files") else 0}
        if self.db.hosted_listings.get(lid) is None:
            self.db.hosted_listings.insert(doc)
        else:
            self.db.hosted_listings.set(lid, {k: v for k, v in doc.items() if k != "_id"})
        self.track.append(actor, "agent.hosted_listed", member_ref(agent),
                          data={"spec": spec, "provider": what["provider"], "region": what["region"],
                                "files": bool(p.get("files")), "version": row["version"], "asked_by": row["author"],
                                "approved_by": actor["id"]})

    def _apply_overlay(self, actor: dict, row: dict) -> None:
        """Approving what an overlay upgrade changed that the organization had changed here: the overlay's version wins now
        (:mod:`nova.overlay_diff`)."""
        from . import overlay_diff
        overlay_diff.take(self, actor, row["payload"])

    # ------------------------------------------------------------------ internet addresses
    INTERNET_LOCAL = "internet_local"

    def internet_allowed(self) -> dict:
        """The addresses agents with internet access may read: ``{"pack": [...], "added": [...], "dropped": [...], "now": [...]}``,
        the overlay's own list, what a second policy owner approved on top, and what they took away."""
        table = (self.db.get_setting("pack_config") or {}).get("internet")
        # the reviewed list, even an empty one: only a pack that pinned none falls back to what is in memory
        pinned = (table.get("allow_domains") or []) if isinstance(table, dict) and "allow_domains" in table \
            else ((getattr(self.pack, "internet", None) or {}).get("allow_domains") or [])
        local = self.db.get_setting(self.INTERNET_LOCAL, {}) or {}
        add, drop = list(local.get("add") or []), list(local.get("drop") or [])
        return {"pack": sorted(pinned), "added": sorted(add), "dropped": sorted(drop),
                "now": sorted((set(pinned) | set(add)) - set(drop))}

    TOOL_WORDS = {"search": "search the web", "fetch": "read a page"}

    def _internet_with_local(self, table: dict, local: dict | None = None) -> dict:
        """The pinned ``[internet]`` table with what a second policy owner approved on top: addresses added or taken away, and,
        per agent, the tools it reads the internet with and whether it answers mentions (the organization's version wins over
        the overlay's, :meth:`_internet_agents_applied`). ``local``: what is approved, when not read from the database."""
        local = self.db.get_setting(self.INTERNET_LOCAL, {}) or {} if local is None else local
        if not local or (not table and not local.get("agents") and not local.get("own")):
            return table
        out = dict(table or {})
        ours = {sid: s for sid, s in (local.get("servers") or {}).items() if sid not in {x["id"] for x in out.get("mcp") or []}}
        if (search := self._search_here(local)) and (out.get("search") or {}).get("provider", "none") == "none":
            # an agent the overlay limits to nothing in particular keeps what it had: which agent searches is said agent by agent
            out["only"] = {**{a: ["fetch", *(f"mcp:{x['id']}" for x in out.get("mcp") or [] if a in x["agents"])]
                              for a in out.get("agents") or []}, **(out.get("only") or {})}
            out["search"] = search
        if ours:
            out["mcp"] = [*(out.get("mcp") or []), *({**{k: v for k, v in s.items() if k != "about"}, "agents": []} for s in ours.values())]
        if local.get("add") or local.get("drop") or (table and not local.get("agents")):
            now = (set(out.get("allow_domains") or []) | set(local.get("add") or [])) - set(local.get("drop") or [])
            out["allow_domains"] = sorted(now)
        if local.get("agents"):
            out = self._internet_agents_applied(out, local["agents"], frozenset(ours))
        return out

    @staticmethod
    def _internet_agents_applied(table: dict, agents: dict, ours: frozenset = frozenset()) -> dict:
        """``table`` as the organization's own choices per agent make it: ``{agent: {"tools": [...], "comments": bool}}``.
        ``tools`` names what the agent reads the internet with (``search``, ``fetch``, ``mcp:<server id>``), and none at all
        makes it no agent with internet access; ``comments`` says whether it may answer a mention. ``ours``: the servers approved here
        that a module asked for. The agents that use one are those whose ``tools`` name it; one that is not approved (any more) is no tool."""
        out = {"agents": [], "allow_domains": [], "search": {"provider": "none"}, "mcp": [], **table}
        web, only = set(out["agents"]), dict(out.get("only") or {})
        comments, servers = set(out.get("comments") or ()), [dict(x) for x in out["mcp"]]
        for aid, ch in sorted(agents.items()):
            if "tools" in ch:
                if ch["tools"]:
                    web.add(aid)
                    only[aid] = sorted(set(ch["tools"]))
                else:
                    web.discard(aid)
                    only.pop(aid, None)
                    comments.discard(aid)
                    for x in servers:
                        x["agents"] = [a for a in x["agents"] if a != aid]
                    servers = [x for x in servers if x["agents"] or x["id"] in ours]
            if "comments" in ch:
                (comments.add if ch["comments"] and aid in web else comments.discard)(aid)
        for x in servers:
            if x["id"] in ours:
                x["agents"] = sorted(a for a, names in only.items() if a in web and f"mcp:{x['id']}" in names)
        uses = {(a, f"mcp:{x['id']}") for x in servers for a in x["agents"]}
        only = {a: [n for n in names if not n.startswith("mcp:") or (a, n) in uses] for a, names in only.items()}
        out.update(agents=sorted(web), mcp=servers)
        for key, value in (("only", only), ("comments", sorted(comments & web))):
            if value:
                out[key] = value
            else:
                out.pop(key, None)
        return out

    INTERNET_FRESH = 5   # seconds a process goes on with the address list it has read before it reads the approved one again

    def refresh_internet(self, every: float | None = None) -> None:
        """Read the addresses approved on Settings from the database, at most every few seconds: a second policy owner's
        approval is made by one process (``_apply_internet``) and the others (other workers) read it here, when the list is
        consulted (``web_access.fetch``)."""
        import time
        every = self.INTERNET_FRESH if every is None else every
        if time.monotonic() - self.__dict__.get("_internet_read", -1e9) < every or not (
                getattr(self.pack, "internet", None) or self.db.get_setting(self.INTERNET_LOCAL)):
            return
        self._internet_read = time.monotonic()
        pinned = (self.db.get_setting("pack_config") or {}).get("internet")
        local = self.db.get_setting(self.INTERNET_LOCAL)
        if local and (pinned or local.get("agents") or local.get("own")):  # nothing approved here: the list in memory is the pinned one
            table = self._internet_with_local(pinned or {})
            if table != self.pack.internet:
                self._as_it_runs(internet=table)

    def propose_internet(self, actor: dict, add=(), drop=(), note: str = "") -> dict:
        """Propose that agents with internet access may read more addresses, or fewer. Another policy owner approves."""
        from .hub import Invalid
        from . import web_access
        if not (getattr(self.pack, "internet", None) or {}).get("agents"):
            raise Invalid("no agent has internet access here: the addresses are for them. Give an agent internet access "
                          "first, on this page")
        add = sorted({str(a).strip().lower() for a in add if str(a).strip()})
        drop = sorted({str(a).strip().lower() for a in drop if str(a).strip()})
        bad = [a for a in add if not web_access.HOST.fullmatch(a)]
        if bad:
            raise Invalid(f"{', '.join(bad)}: give an address as its name alone (python.org), with no https:// and no path")
        now = set(self.internet_allowed()["now"])
        add, drop = [a for a in add if a not in now], [a for a in drop if a in now]
        if not add and not drop:
            raise Invalid("that is the list as it is: there is nothing to propose")
        return self._policy_propose(actor, "internet", "allow_domains", {"add": add, "drop": drop}, note,
                                    "A change to what agents may read on the internet waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed a change to the addresses agents with "
                                    f"internet access may read. {self.approver_of(OUTSIDE, True)} approves it, on Settings under Where "
                                    f"data goes.", "/settings/data-location")

    def _apply_internet(self, actor: dict, row: dict) -> None:
        from .hub import Invalid
        if row["key"].startswith("agent:"):
            return self._apply_internet_agent(actor, row)
        if row["key"] != "allow_domains":
            return self._apply_internet_asked(actor, row)
        if not (getattr(self.pack, "internet", None) or {}).get("agents"):
            raise Invalid("no agent has internet access now: the proposal no longer applies")
        p = row["payload"]
        have = self.internet_allowed()
        target = (set(have["now"]) | set(p.get("add") or [])) - set(p.get("drop") or [])
        pack = set(have["pack"])
        local = {**(self.db.get_setting(self.INTERNET_LOCAL, {}) or {}), "add": sorted(target - pack),
                 "drop": sorted(pack - target)}   # what was approved per agent stays
        self.db.set_setting(self.INTERNET_LOCAL, local)
        self.pack.internet = self._internet_with_local((self.db.get_setting("pack_config") or {}).get("internet")
                                                       or self.pack.internet)
        self.track.append(actor, "internet.addresses_changed", "organization:main",
                          data={"added": p.get("add") or [], "dropped": p.get("drop") or [], "asked_by": row["author"]})

    # ------------------------------------------------------------------ what modules ask to reach
    def internet_asked(self) -> list[dict]:
        """What the modules that run here ask the organization to approve (``web_access.asked``), each ``{"name", "title", "about", "by",
        "spec", "state"}``. ``state``: ``overlay`` (the overlay's own ``internet`` says it, and its word stands), ``approved`` (here), or
        ``asked``: known, and reached by nobody."""
        from . import web_access
        pinned = (self.db.get_setting("pack_config") or {}).get("internet") or {}
        local, theirs = self.db.get_setting(self.INTERNET_LOCAL, {}) or {}, {f"mcp:{x['id']}" for x in pinned.get("mcp") or []}
        if (pinned.get("search") or {}).get("provider", "none") != "none":
            theirs.add("search")
        have = {f"mcp:{sid}": s for sid, s in (local.get("servers") or {}).items()}
        own = local.get("own") or {}
        return [{"name": name, **x, "state": "overlay" if name in theirs else "approved" if (
            name in own or (local.get("search") if name == "search" else web_access.same_server(have.get(name), x["spec"]))) else "asked"}
                for name, x in self._asked_now(local).items()]

    def _asked_now(self, local: dict) -> dict:
        """``web_access.asked``, and what a policy owner added here and a second one approved (``local["own"]``), as rows of the same kind
        under names of their own: a module's row never stands for one added here, nor one added here for a module's."""
        from . import web_access
        return web_access.asked(self.pack) | {name: {**o, "by": [web_access.ADDED_HERE], "own": True}
                                              for name, o in (local.get("own") or {}).items()}

    def _search_here(self, local: dict) -> dict | None:
        """The search the organization approved on Settings, as an ``[internet]`` table's ``search``, or None."""
        from . import web_access
        own = (local.get("own") or {}).get(web_access.ADDED_SEARCH)
        if own is None:
            return {"provider": "searxng"} if local.get("search") else None
        return {"provider": "searxng", **({"url": own["url"], "public": True} if own.get("url") else {})}

    def tools_held(self, sid: str) -> list[str]:
        """The tools of an added server that are not used, because it says they can change something and they were approved as reading."""
        return (self.db.get_setting("internet_tools_held") or {}).get(sid) or []

    def keep_tools_held(self, sid: str, held: list[str]) -> None:
        if held != self.tools_held(sid):
            self.db.set_setting("internet_tools_held", {**(self.db.get_setting("internet_tools_held") or {}), sid: held})

    # ------------------------------------------------------------------ what a policy owner adds here
    def propose_web_search(self, actor: dict, about: str, url: str = "", note: str = "") -> dict:
        """Propose a web search for the organization's agents: SearXNG at ``url``, or, left empty, at the address this server names
        (``NOVA_SEARCH_URL``). Approved as what a module asks for is; no agent has it by that (``propose_internet_agent``)."""
        from . import web_access
        from .hub import Invalid
        self._may_add(actor)
        url = str(url or "").strip().rstrip("/")
        server = "" if url else web_access.search_url({"search": {"provider": "searxng"}})
        if not url and not server:
            raise Invalid("this server names no search engine: give the address of a SearXNG that answers over https")
        if url:
            self._public_address(url)
        return self._propose_own(actor, {"name": web_access.ADDED_SEARCH, "title": "Search the web", "about": about, "spec": None,
                                         "url": url, "server": server}, note)

    def propose_tool_server(self, actor: dict, title: str, url: str, about: str, reads=(), writes=(), note: str = "") -> dict:
        """Propose an outside tool server (MCP over https) for the organization's agents: its name, its address and which of its tools, those
        that only read (``reads``) and those that change something there (``writes``). No other tool of it is ever given. Nothing is asked of
        the server before it is approved. No key is taken: one whoever runs this server set for the host (``NOVA_TOOL_KEYS``) goes there."""
        from . import internet, web_access
        from .hub import Invalid
        self._may_add(actor)
        title = " ".join(str(title or "").split())[:60]
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:32 - len(web_access.ADDED_ID)].strip("-")
        if not slug:
            raise Invalid("give the tool server a name")
        sid = web_access.ADDED_ID + slug
        url = str(url or "").strip()
        self._public_address(url)
        reads, writes = (sorted({t.strip() for t in x if t.strip()}) for x in (reads, writes))
        if not reads and not writes:
            raise Invalid("name at least one tool of the server: only the tools named here are ever given to an agent")
        bad = [t for t in [*reads, *writes] if not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", t)]
        if bad:
            raise Invalid(f"{bad[0][:64]} is not a tool's name: one name in each line, as the server calls it")
        if both := sorted(set(reads) & set(writes)):
            raise Invalid(f"{', '.join(both)} is in both lists: a tool only reads, or it changes something")
        spec = {"id": sid, "title": title, "transport": "http", "url": url, "tools": sorted([*reads, *writes]),
                "added": {"writes": writes, "keyed": bool(internet.tool_key(url))}}
        return self._propose_own(actor, {"name": f"mcp:{sid}", "title": title, "about": about, "spec": spec}, note)

    def _may_add(self, actor: dict) -> None:
        """Refuses whoever may not add a search or a tool server: a policy owner, a person at a page (never a chat, a token or an agent)."""
        from . import acting
        from .hub import Denied
        self._may_propose(actor, "internet")
        if not acting.is_at_a_page(actor):
            raise Denied("a web search or a tool server is added by a person on Settings, Where data goes, and nowhere else")

    def _public_address(self, url: str) -> None:
        """Refuses an address typed here unless it is https, public as every page an agent reads is held to, and holds nothing that could
        be a key."""
        from . import internet
        from .hub import Invalid
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower()
            port = parts.port or (443 if parts.scheme == "https" else 80)
            if not host or "@" in parts.netloc or parts.query or parts.fragment:
                raise Invalid("give the address as https://host/path, with no user name, password, question mark or #: a key is never "
                              "written here")
            internet.check_url(url, {"allow_domains": [host.rstrip(".")]})
        except (internet.InternetError, ValueError) as exc:
            raise Invalid(f"that address is refused: {exc}") from None
        if parts.scheme != "https" and (host, port) not in internet._TEST_REACHABLE:
            raise Invalid("the address is an https address")

    def _check_own(self, x: dict) -> None:
        """One search at a time, and a name of a tool server is one server's. What was added here under the same name is what the new one
        takes the place of, once it is approved."""
        from . import web_access
        from .hub import Invalid
        pinned = (self.db.get_setting("pack_config") or {}).get("internet") or {}
        local = self.db.get_setting(self.INTERNET_LOCAL) or {}
        if x["spec"] is None:
            if (pinned.get("search") or {}).get("provider", "none") != "none" or local.get("search"):
                raise Invalid("there is a web search here already: end that one first")
            if not x["url"] and x["server"] != web_access.search_url({"search": {"provider": "searxng"}}):
                raise Invalid("this server names another search engine than the one proposed: propose it again")
        else:
            self._public_address(x["spec"]["url"])
        if x.get("url"):
            self._public_address(x["url"])

    def _propose_own(self, actor: dict, x: dict, note: str) -> dict:
        from . import web_access
        from .hub import Invalid
        x = {**x, "about": " ".join(str(x["about"] or "").split())[:300], "by": [web_access.ADDED_HERE], "own": True}
        if not x["about"]:
            raise Invalid("say in a line what the agents are to use it for: whoever approves it reads that")
        self._check_own(x)
        there = ((self.db.get_setting(self.INTERNET_LOCAL) or {}).get("own") or {}).get(x["name"])
        if there and all(there.get(k) == x.get(k) for k in ("title", "about", "spec", "url")):
            raise Invalid("that is how it is: there is nothing to propose")
        words = self.policy_words({"kind": "internet", "key": x["name"], "payload": x})
        return self._policy_propose(actor, "internet", x["name"], x, note, "A change to what agents may reach waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed: {words['title']}. {self.approver_of(OUTSIDE, True)} "
                                    f"approves it, on Settings under Where data goes.", "/settings/data-location")

    def _own_words(self, p: dict) -> dict:
        """What the approval of a search or a tool server added here says: where data goes, what may go there, who gets it, what it can
        change."""
        spec, name = p["spec"], p["name"]
        where = p["url"] or f"the search engine this server names ({p['server']})" if spec is None else spec["url"]
        what = "what agents search for" if spec is None else "what an agent puts in a call to one of the tools"
        region = str(self.organization.get("data_residency") or "").strip()
        lines = [f"For: {p['about']}",
                 f"Goes to: {'a SearXNG web search at ' if spec is None else ''}{where}. Nova sends it {what}.",
                 "What may go there: anything the agent may read in Nova for its work can be in what it sends. What it may read is what "
                 "its groups let it." + (f" The organization says its data stays in: {region}." if region else "")]
        if spec is None:
            lines.append("It changes nothing there. What an agent brings back is a draft a person decides on.")
        else:
            writes = spec["added"]["writes"]
            lines += [f"Tools that only read: {', '.join(t for t in spec['tools'] if t not in writes) or 'none'}.",
                      f"Tools that change something there: {', '.join(writes) or 'none'}.",
                      "Nova cannot check what a tool does: this is what whoever proposed it says. No other tool of the server is given "
                      "to anybody."]
            if spec["added"]["keyed"]:
                lines.append("Whoever runs this server has set a key for this host, and Nova sends it there.")
        there = name in ((self.db.get_setting(self.INTERNET_LOCAL) or {}).get("own") or {})
        has = [self.member_name_of(a) for a in self._agents_named("search" if spec is None else name)]
        if there:
            lines.append("It takes the place of the one in use, which stays until this is approved.")
        lines.append(f"{', '.join(has)} {'has' if there else 'had'} it and may use {'the new one' if there else 'it again'} at once."
                     if has else "Who gets it: nobody yet. Which agent uses it is changed agent by agent, on the same page.")
        verb = "Change" if there else "Add"
        return {"title": f"{verb} the web search" if spec is None else f"{verb} the tool server {p['title']}", "lines": lines}

    # ------------------------------------------------------------------ what actions ask to fetch
    def places_asked(self) -> list[dict]:
        """The places the actions in force fetch from (``nova/fetches.py``), each ``{"name", "title", "about", "by", "spec", "state",
        "said"}``. ``state``: ``approved`` while what was approved is what the action says now, else ``asked``."""
        approved = (self.db.get_setting(self.INTERNET_LOCAL, {}) or {}).get("places") or {}
        out, seen = [], set()
        active = [actionsmod.parse(r["source"]) for r in self.db.action_versions.find({"status": "active"}, sort=[("action_id", 1)])]
        # and what work under way still fetches from after a module's own action was put back, so that it can be stopped
        theirs = [a for aid in sorted(self.pack.actions if self.pack else ()) for a in self.kept_versions(aid)]
        for a in [*active, *theirs]:
            for p, said in zip(a.fetches, a.fetches_in_words()):
                name, spec = f"fetch:{a.id}:{p['id']}", fetches.spec(p)
                if name in seen or a in theirs and approved.get(name) != spec:
                    continue
                seen.add(name)
                out.append({"name": name, "title": f"{a.title}: {p['id']}", "about": p["why"], "by": [a.title], "spec": spec, "said": said,
                            "state": "approved" if approved.get(name) == spec else "asked"})
        return out

    def place_approved(self, aid: str, place: dict) -> bool:
        """Whether the organization approved this place as the action names it. Read at each fetch, so a withdrawal stops the next one."""
        approved = (self.db.get_setting(self.INTERNET_LOCAL, {}) or {}).get("places") or {}
        return approved.get(f"fetch:{aid}:{place['id']}") == fetches.spec(place)

    def keep_places(self, actor: dict, aid: str, called: dict[str, str]) -> list[str]:
        """For an upgrade that makes an action ``aid`` of code that called out by itself: a place of the action in force at a host that code
        already got answers from stays approved, and the history says so. ``called`` is ``{service on the track: the host it is set to call}``.
        A place at another host, a service that never answered and a place somebody ended are left for a policy owner. Returns the names kept."""
        hosts = {host for service, host in called.items() if self.db.events.exists(
            {"action": "outside.called", "subject": f"outside:{service}", "data.status": 200})}
        ended = {e["data"]["name"] for e in self.db.events.find({"action": "internet.asked_ended"})}
        kept = []
        for x in self.places_asked():
            if x["name"].startswith(f"fetch:{aid}:") and x["state"] == "asked" and x["name"] not in ended \
                    and urlsplit(x["spec"]["address"]).netloc in hosts:
                local = dict(self.db.get_setting(self.INTERNET_LOCAL, {}) or {})
                self._internet_local_is({**local, "places": {**(local.get("places") or {}), x["name"]: x["spec"]}})
                self.track.append(actor, "internet.asked_approved", "organization:main", data={
                    "name": x["name"], "spec": x["spec"], "for": x["by"], "approved_by": actor["id"],
                    "why": "the organization was getting answers from this host before the upgrade"})
                kept.append(x["name"])
        return kept

    @staticmethod
    def _place_said(x: dict) -> str:
        return f"The action {' and '.join(x['by'])} fetches from {x['said']}."

    def internet_tools_asked(self) -> list[dict]:
        """What an agent may be given only together with its approval, as ``internet_tools_available`` says a tool. No search while the
        server names no search engine: there is nothing to give."""
        from . import web_access
        return [{"name": x["name"], "label": x["title"] + (" (an outside server)" if x["spec"] else "")} for x in self.internet_asked()
                if x["state"] == "asked" and (x["spec"] or web_access.search_url({"search": {"provider": "searxng"}}) and
                                              web_access.ADDED_SEARCH not in (self.db.get_setting(self.INTERNET_LOCAL) or {}).get("own", {}))]

    def _agents_named(self, name: str) -> list[str]:
        """The agents whose own list of tools, as the organization approved it, names this one, in force or not."""
        agents = (self.db.get_setting(self.INTERNET_LOCAL, {}) or {}).get("agents") or {}
        return sorted(a for a, ch in agents.items() if name in (ch.get("tools") or ()))

    @staticmethod
    def _asked_said(x: dict) -> str:
        from . import web_access
        return (f"{x['title']}, which {' and '.join(x['by'])} asks for: {x['about'].rstrip('.')}. It is reached at "
                f"{web_access.reached_at(x['spec'], x.get('url', ''))}" + (f", for {', '.join(x['spec']['tools'])} and nothing else" if x["spec"] else "") + ".")

    @staticmethod
    def _with_asked(local: dict, xs) -> dict:
        """``local`` with these approved (``internet_asked``'s rows, as a proposal keeps them)."""
        local = dict(local)
        for x in xs:
            if x.get("own"):
                local["own"] = {**(local.get("own") or {}),
                                x["name"]: {k: x[k] for k in ("title", "about", "spec", "url") if k in x}}
                if x["spec"] is None:
                    continue
            if x["name"] == "search":
                local["search"] = True
            else:
                local["servers"] = {**(local.get("servers") or {}), x["spec"]["id"]: x["spec"]}
        return local

    def _still_asked(self, xs) -> list[dict]:
        """Those of these that wait for an approval, as the modules ask for them now. Refused when a module asks for another place than the one
        that was proposed: what is approved is what was read."""
        from . import web_access
        from .hub import Invalid
        now = {x["name"]: x for x in self.internet_asked()}
        for x in xs:
            if x["name"] not in now or (x["spec"] and not web_access.same_server(x["spec"], now[x["name"]]["spec"])):
                raise Invalid(f"what {' and '.join(x['by'])} asks to reach is not what was proposed any more ({x['title']}): propose it again")
        return [x for x in xs if now[x["name"]]["state"] == "asked"]

    def propose_internet_asked(self, actor: dict, name: str, drop: bool = False, note: str = "") -> dict:
        """Propose to approve what a module asks to reach (``name``: ``search`` or ``mcp:<id>``), or to end that (``drop``). A second policy
        owner approves. No agent has it by that: ``propose_internet_agent``."""
        from . import web_access
        from .hub import Invalid
        fetch = name.startswith("fetch:")
        x = next((x for x in (self.places_asked() if fetch else self.internet_asked()) if x["name"] == name), None)
        if x is None:
            raise Invalid("nothing here asks for that: name one of those on the page")
        if x["state"] == "overlay":
            raise Invalid(f"the organization's overlay says {x['title']} itself: it changes there")
        if (x["state"] == "approved") != bool(drop):
            raise Invalid("that is how it is: there is nothing to propose")
        payload = {k: x[k] for k in ("name", "title", "about", "by", "spec", *(("said",) if fetch else ()))} | ({"drop": True} if drop else {})
        payload |= {k: x[k] for k in ("url", "own") if x.get(k)}
        if x["name"] == "search" and not drop and web_access.ADDED_SEARCH in (self.db.get_setting(self.INTERNET_LOCAL) or {}).get("own", {}):
            raise Invalid("there is a web search here already, added on this page: end that one first")
        words = self.policy_words({"kind": "internet", "key": name, "payload": payload})
        return self._policy_propose(actor, "internet", name, payload, note,
                                    f"A change to what {'actions may fetch' if fetch else 'agents may reach'} waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed: {words['title']}. {self.approver_of(OUTSIDE, True)} approves it, on "
                                    f"Settings under Where data goes.", "/settings/data-location")

    def _apply_internet_asked(self, actor: dict, row: dict) -> None:
        p, local = row["payload"], dict(self.db.get_setting(self.INTERNET_LOCAL, {}) or {})
        if p.get("drop"):
            self._asked_ended(actor, [p["name"]], asked_by=row["author"])
            return
        if p["name"].startswith("fetch:"):
            from .hub import Invalid
            if not any(x["name"] == p["name"] and x["spec"] == p["spec"] for x in self.places_asked()):
                raise Invalid(f"what {' and '.join(p['by'])} fetches is not what was proposed any more ({p['title']}): propose it again")
            self._internet_local_is({**local, "places": {**(local.get("places") or {}), p["name"]: p["spec"]}})
            self._asked_approved(actor, [p], row["author"])
            return
        if p.get("own"):   # checked again as when it was proposed: the name may answer differently now, or a search may have come
            self._check_own(p)
            xs = [p]
            if p["spec"]:   # what the server said of the old one's tools says nothing of this one's
                self.keep_tools_held(p["spec"]["id"], [])
        else:
            xs = self._still_asked([p])
        self._internet_local_is(self._with_asked(local, xs))
        self._asked_approved(actor, xs, row["author"])

    def _asked_approved(self, actor: dict, xs: list[dict], asked_by: str) -> None:
        for x in xs:
            self.track.append(actor, "internet.asked_approved", "organization:main",
                              data={"name": x["name"], "spec": x["spec"], "for": x["by"], "asked_by": asked_by, "approved_by": actor["id"]})

    def _asked_ended(self, actor: dict, names, cause: int | None = None, **data) -> None:
        """These are approved no more. An agent whose list names one keeps the name, for when it is approved again, and has no such tool."""
        local = dict(self.db.get_setting(self.INTERNET_LOCAL, {}) or {})
        local["servers"] = {k: v for k, v in (local.get("servers") or {}).items() if f"mcp:{k}" not in names}
        if "own" in local:
            local["own"] = {k: v for k, v in local["own"].items() if k not in names}
        if "search" in names:
            local["search"] = False
        if "places" in local:
            local["places"] = {k: v for k, v in local["places"].items() if k not in names}
        self._internet_local_is(local)
        for name in names:
            self.track.append(actor, "internet.asked_ended", "organization:main", cause=cause, data={"name": name, **data})

    def _internet_local_is(self, local: dict) -> None:
        self.db.set_setting(self.INTERNET_LOCAL, local)
        self.pack.internet = self._internet_with_local((self.db.get_setting("pack_config") or {}).get("internet") or {}, local)

    def keep_asked(self, actor: dict, cause: int) -> None:
        """After a module was upgraded or removed: what was approved and no module asks for any more, or asks for at another place, ends.
        The other place is asked for anew, on the same page."""
        from . import web_access
        local = self.db.get_setting(self.INTERNET_LOCAL, {}) or {}
        now = self._asked_now(local)
        over = [n for sid, s in (local.get("servers") or {}).items()
                if not web_access.same_server(s, (now.get(n := f"mcp:{sid}") or {}).get("spec"))]
        places = {x["name"]: x["spec"] for x in self.places_asked()}
        over += [n for n, spec in (local.get("places") or {}).items() if places.get(n) != spec]
        if over := over + (["search"] if local.get("search") and "search" not in now else []):
            self._asked_ended(actor, over, cause=cause)

    # ------------------------------------------------------------------ internet access, agent by agent
    def internet_tools_available(self, aid: str) -> list[dict]:
        """What an agent may be given to read the internet with, as ``[{"name", "label"}]``: ``search`` (when the overlay
        asks for a search, or the organization approved a module's, and it or the server says where one answers: ``web_access.search_url``),
        ``fetch``, and ``mcp:<id>`` for each outside server the overlay approved for this agent (a server's approval names its agents: a
        policy owner here chooses among what was approved) or the organization approved of what modules ask for (for any agent)."""
        from . import web_access
        cfg, approved = web_access.config(self.pack), [x for x in self.internet_asked() if x["state"] == "approved"]
        ours, out = {x["spec"]["id"] for x in approved if x["spec"]}, []
        here = self._search_here(self.db.get_setting(self.INTERNET_LOCAL, {}) or {})
        if here and (cfg.get("search") or {}).get("provider", "none") == "none":
            cfg["search"] = here
        if web_access.search_url(cfg):
            out.append({"name": "search", "label": "Search the web"})
        out.append({"name": "fetch", "label": "Read a page"})
        out += [{"name": f"mcp:{x['id']}", "label": f"{x.get('title') or x['id']} (an outside server)"}
                for x in cfg.get("mcp") or [] if aid in x["agents"] and x["id"] not in ours]
        return out + [{"name": x["name"], "label": f"{x['title']} (an outside server)"} for x in approved if x["spec"]]

    def internet_agent(self, aid: str) -> dict:
        """What an agent has of the internet in force now: ``{"web": bool, "tools": [names], "available": [{name, label}],
        "comments": bool, "here": bool}``. ``here``: the organization changed it under Settings, so it stands over the
        overlay's own words."""
        from . import web_access
        row = self.db.members.get(aid) or {}
        member = {"id": aid, "kind": row.get("kind", "agent")}
        web = web_access.is_web_agent(self.pack, member)
        available = self.internet_tools_available(aid)
        names = [t["name"] for t in available]
        only = web_access.only_of(self.pack, aid)
        given = {f"mcp:{x['id']}" for x in web_access.config(self.pack).get("mcp") or [] if aid in x["agents"]}
        tools = [] if not web else [n for n in names if (n in only if only is not None else not n.startswith("mcp:") or n in given)]
        here = aid in ((self.db.get_setting(self.INTERNET_LOCAL, {}) or {}).get("agents") or {})
        return {"web": web, "tools": tools, "available": available, "here": here,
                "comments": bool(web and aid in web_access.comment_agents(self.pack))}

    def internet_words(self, aid: str, state: dict | None = None) -> str:
        st = state or self.internet_agent(aid)
        if not st["web"]:
            return "no internet access"
        labels = {t["name"]: t["label"][:1].lower() + t["label"][1:] for t in st["available"]}
        return ("may read the internet with: " + (", ".join(labels.get(n, n) for n in st["tools"]) or "nothing")
                + ("; answers mentions" if st["comments"] else "; does not answer mentions"))

    def _check_internet_table(self, aid: str, table: dict) -> None:
        """Whether this ``[internet]`` table would hold, were it in force: it is the overlay's own checks, run again (the table's
        shape, :func:`web_access.check_pack`, which also reads every workflow that gives a web agent work) and the agent
        holds no role that writes. Refused in words, nothing is changed."""
        from . import web_access
        from .hub import Denied, Invalid
        with self._definitions_apart():   # the organization with this table is this check's alone, and gone after it
            self.pack.internet = table
            try:
                if table:   # read as the overlay's own file is: ``comments`` there is a table, and in memory its list
                    web_access.parse({**table, **({"mcp": [{k: v for k, v in x.items() if k != "added"} for x in table["mcp"]]}
                                                  if table.get("mcp") else {}),
                                      **({"comments": {"agents": table["comments"]}} if table.get("comments") else {})},
                                     "the internet settings", in_force=True)
                own = {m["id"] for part in self.pack.all_parts() for m in part.members}   # the pack's check reads its own members
                self.pack.internet = self._internet_agents_applied(table, {
                    a: {"tools": []} for a in (table.get("agents") or []) if a not in own}) if table else table
                web_access.check_pack(self.pack)
                self.pack.internet = table
            except ValueError as exc:
                raise Invalid(str(exc)) from None
            target = self.db.members.get(aid) or {"id": aid, "kind": "agent"}
            if (target.get("profile") or {}).get("direct_writes") and web_access.is_web_agent(self.pack, target):
                raise Invalid(f"{target.get('name') or aid} changes records directly (its profile's direct_writes), so it "
                              f"cannot have internet access. {web_access.WHY}")
            try:
                self._refuse_web_roles(target, self.roles_of(aid))
            except Denied as exc:
                raise Invalid(str(exc)) from None

    def _internet_candidate(self, aid: str, tools, comments, along=()) -> tuple[dict, dict]:
        """``(local, table)``: what ``internet_local`` would hold, and the ``[internet]`` table it would give, if this
        agent were given ``tools`` (None: as they are) and ``comments`` (None: as they are). ``along``: what is approved with it."""
        local = self._with_asked(self.db.get_setting(self.INTERNET_LOCAL, {}) or {}, along)
        agents = dict(local.get("agents") or {})
        entry = dict(agents.get(aid, {}))
        if tools is not None:
            entry["tools"] = list(tools)
        if comments is not None:
            entry["comments"] = bool(comments)
        agents[aid] = entry
        local["agents"] = agents
        pinned = (self.db.get_setting("pack_config") or {}).get("internet") or {}
        return local, self._internet_with_local(pinned, local)

    def propose_internet_agent(self, actor: dict, agent: str, tools=None, comments=None, note: str = "") -> dict:
        """Propose what an agent reads the internet with (``tools``: some of ``search``, ``fetch``, ``mcp:<server id>``; none
        at all takes its internet access away; None leaves it as it is) and whether it may answer a mention (``comments``;
        None leaves it). A tool a module asks for that nobody approved yet is approved with it, and the proposal says so. A second policy owner approves, and the overlay's checks run again then: an agent that holds a role
        that writes is given no internet access."""
        from .hub import Invalid
        target = self.db.members.get(agent)
        if not target or target["kind"] != "agent" or target.get("status") != "active":
            raise Invalid("name an agent that is switched on")
        now = self.internet_agent(agent)
        asked = {t["name"] for t in self.internet_tools_asked()}
        names = {t["name"] for t in now["available"]} | asked
        if tools is not None:
            tools = sorted({str(t).strip() for t in tools if str(t).strip()})
            bad = [t for t in tools if t not in names]
            if bad:
                raise Invalid(f"{', '.join(bad)} is not something {target['name']} may be given: " + ", ".join(sorted(names)))
        will_web = bool(tools) if tools is not None else now["web"]
        if comments and not will_web:
            raise Invalid(f"{target['name']} may answer mentions only with internet access: give it a tool to read the "
                          f"internet with in the same proposal (any other agent answers mentions already)")
        if (tools is None or tools == now["tools"]) and (comments is None or bool(comments) == now["comments"]):
            raise Invalid("that is how it is: there is nothing to propose")
        if now["web"] and not will_web and now["comments"] and comments is None:
            comments = False
        along = [{k: x[k] for k in ("name", "title", "about", "by", "spec")} for x in self.internet_asked()
                 if x["name"] in asked and x["name"] in (tools or ())]
        payload = {"agent": agent, "tools": tools, "comments": None if comments is None else bool(comments),
                   **({"along": along} if along else {})}
        self._check_internet_table(agent, self._internet_candidate(agent, tools, comments, along)[1])
        words = self.policy_words({"kind": "internet", "key": f"agent:{agent}", "payload": payload})
        return self._policy_propose(actor, "internet", f"agent:{agent}", payload, note,
                                    f"A change to what {target['name']} may read on the internet waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed: {words['title']}. {self.approver_of(OUTSIDE, True)} "
                                    f"approves it, on Settings under Where data goes.", "/settings/data-location")

    def _apply_internet_agent(self, actor: dict, row: dict) -> None:
        from .hub import Invalid, member_ref
        p = row["payload"]
        agent = p["agent"]
        target = self.db.members.get(agent)
        if not target or target["kind"] != "agent":
            raise Invalid(f"{agent} is not an agent now")
        along = self._still_asked(p.get("along") or ())
        if p.get("tools") is not None:
            can = {x["name"] for x in self.internet_tools_available(agent)} | {x["name"] for x in along}
            gone = [t for t in p["tools"] if t not in can]
            if gone:
                raise Invalid(f"{', '.join(gone)} is no longer something {target['name']} may be given: propose it again")
        local, table = self._internet_candidate(agent, p.get("tools"), p.get("comments"), along)
        self._check_internet_table(agent, table)   # the same checks as the overlay's own, run again for what is in force now
        self.db.set_setting(self.INTERNET_LOCAL, local)
        self.pack.internet = table
        self._asked_approved(actor, along, row["author"])
        self.track.append(actor, "internet.agent_changed", member_ref(agent),
                          data={"tools": p.get("tools"), "comments": p.get("comments"), "asked_by": row["author"],
                                "approved_by": actor["id"]})
