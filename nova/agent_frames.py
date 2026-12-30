"""Which Frames an agent is given: the organization's list, for every agent, and each agent's own, in its profile.

A Frame (:mod:`nova.frames`) is context the organization writes in its Frames registry. Its words steer an agent, so a list
changes as a skill does: someone proposes it, and a policy owner other than them approves it having read the words, which
Nova keeps. Taking a Frame away is approved the same way: what is taken away may be a limit the agent was held to.

A list names each Frame at one version, with the digest of its text (:func:`nova.frames.ref_of`), so an approval is of those
words and no others. The organization's list is the setting ``agent_frames`` (a ``frames`` policy change); an agent's own is
``frames`` in its profile. An agent is given the organization's first and then its own, each Frame once: where its own list
names a Frame the organization's names too, the version in its own list is the one it is given.

A Frame gives an agent words and nothing else: no tool, no group, no record and no write come of it, and no list here is read
where Nova decides what an agent may do.

Nothing here reads the registry inside a transaction, or while a page is drawn: what the pages offer is what the last look
found (the ``frames_seen`` setting), and a look is somebody's button or the hourly one.

Mixed into Hub."""

from __future__ import annotations

import difflib

from . import frames, schema
from .db import utcnow
from .setup_flow import AGENTS, second

EVERYONE_KEY = "everyone"   # the one list of the organization, as a policy change's key
NEVER_FROM_AN_OVERLAY = ("an overlay names no Frame for an agent: a Frame is given on the agent's page, or to every agent "
                         "under Settings, and it is approved there")


class FramesMixin:
    AGENT_FRAMES = "agent_frames"
    FRAMES_SEEN = "frames_seen"

    # ------------------------------------------------------------------ what is in force
    def frames_for_all(self) -> list[dict]:
        """The Frames every agent is given, as refs."""
        return list(self.db.get_setting(self.AGENT_FRAMES, []) or [])

    @staticmethod
    def frames_together(everyone: list[dict], own: list[dict]) -> list[dict]:
        """What an agent with its ``own`` list is given: each Frame once, its own version where both lists name it."""
        mine = {r["name"] for r in own}
        return [r for r in everyone if r["name"] not in mine] + list(own)

    def frames_of(self, member: dict | None) -> list[dict]:
        """The Frames in force for this agent, as refs, in the order it is given them. None for a person or a service."""
        if not member or member.get("kind") != "agent":
            return []
        row = self.db.members.get(member["id"]) or {}
        return self.frames_together(self.frames_for_all(), (row.get("profile") or {}).get("frames") or [])

    def frames_offered(self) -> bool:
        """Whether the pages say anything of Frames: this Nova has a registry, or some are in force from when it had one."""
        return frames.is_set() or bool(self.frames_for_all()) or self.db.members.exists({"profile.frames": {"$exists": True}})

    def may_read_frames(self, member: dict | None) -> bool:
        """Whether this person may read the text of a kept Frame: whoever may propose or approve one."""
        if not member or member.get("kind") != "person" or member.get("status") != "active":
            return False
        return (self.is_policy_owner(member) or self.can(member, "member_admin", "organization:main")
                or self.db.members.exists({"kind": "agent", "sponsor": member["id"]}))

    def frame_text(self, actor: dict, sha256: str) -> dict:
        """A kept Frame, whole, for someone who may read it."""
        from .hub import Denied, NotFound
        if not self.may_read_frames(actor):
            raise Denied("the text of a Frame is read by whoever may propose or approve one")
        row = self.db.frame_copies.get(str(sha256))
        if row is None:
            raise NotFound("Nova keeps no such Frame")
        try:
            return frames.kept(self.db, {"name": row["name"], "version": row["version"], "sha256": row["_id"]})
        except frames.Broken as exc:
            raise NotFound(str(exc)) from None

    # ------------------------------------------------------------------ what the registry has
    def frames_seen(self) -> dict:
        """What the last look at the registry found: ``{"at", "error", "frames": [{"name", "version", "description"}], "newer":
        {name: {"version", "sha256" or "error"}}}``, ``{}`` before the first. A look that failed keeps what the one before it
        found. ``newer``: a Frame agents are given that the registry has at another version, whose text Nova keeps to show what
        changed (``error``: why it cannot be given)."""
        return self.db.get_setting(self.FRAMES_SEEN, {}) or {}

    def look_at_frames(self, actor: dict) -> dict:
        """Look at the registry now, and keep what it lists. The registry being away is said, and changes nothing else."""
        if actor.get("kind") == "person" and not self.may_read_frames(actor):
            from .hub import Denied
            raise Denied("Nova looks at the Frames registry for whoever may propose or approve a Frame")
        seen = {**self.frames_seen(), "at": utcnow(), "error": ""}
        told = seen.get("newer") or {}
        try:
            seen["frames"] = frames.look()
        except frames.FramesError as exc:
            seen["error"] = str(exc)
        else:
            seen["newer"] = self._newer_frames(seen["frames"], told)
        with self.db:
            self.db.set_setting(self.FRAMES_SEEN, seen)
            for name, new in (seen.get("newer") or {}).items():
                if (told.get(name) or {}).get("version") != new["version"]:
                    self._tell_of_newer(actor, name, new)
            self._settle_newer()
        return seen

    def _given_at(self) -> dict[str, dict[str, list[str]]]:
        """Every Frame on a list, with the versions it is given at and who has each: "" for the list of every agent, an agent's
        id for its own."""
        out: dict[str, dict[str, list[str]]] = {}
        lists = [("", self.frames_for_all())] + [(m["_id"], (m.get("profile") or {}).get("frames") or [])
                                                 for m in self.db.members.find({"kind": "agent"}, sort="_id")]
        for who, refs in lists:
            for r in refs:
                out.setdefault(r["name"], {}).setdefault(r["version"], []).append(who)
        return out

    def _newer_frames(self, listed: list[dict], told: dict) -> dict:
        """The Frames on a list that the registry has at another version than one of those in force. The text of each is read
        and kept, once, so what changed can be shown; keeping it gives it to nobody."""
        there, out = {f["name"]: f["version"] for f in listed}, {}
        for name, versions in self._given_at().items():
            version, before = there.get(name), told.get(name) or {}
            if version is None or set(versions) == {version}:
                continue
            if before.get("version") == version and before.get("sha256"):
                out[name] = before
                continue
            try:
                out[name] = {"version": version, "sha256": frames.keep(self.db, frames.fetch(name, version), "clock")["sha256"]}
            except frames.FramesError as exc:   # said, and tried again at the next look
                out[name] = {"version": version, "error": str(exc)}
        return out

    def _tell_of_newer(self, actor: dict, name: str, new: dict) -> None:
        """One notice to each policy owner that the registry has another version, once for each version. It changes nothing."""
        given = self._given_at().get(name) or {}
        seq = self.track.append(actor, "frames.newer", f"frame:{name}", data={
            "name": name, "version": new["version"], "given": sorted(given), **({"sha256": new["sha256"]} if new.get("sha256") else {})})
        self._settle_approval(f"frame:{name}")   # the notice of the version before it
        self._tell_approvers(self.engine.CLOCK_ACTOR, seq, set(), f"The Frames registry has {name} at version {new['version']}",
                             f"Agents are given version {', '.join(sorted(given))}, and still are: nothing changes until the new "
                             f"version is proposed and approved. What changed is on Settings under Frames.",
                             "/settings/frames", waits=f"frame:{name}")

    def _settle_newer(self) -> None:
        """The notices of a newer version are answered once no list is behind the registry any more."""
        newer, given = self.frames_seen().get("newer") or {}, self._given_at()
        for row in self.db.items.find({"kind": "notice", "status": {"$in": ["open", "claimed"]},
                                       "output.waits": {"$regex": "^frame:"}}, fields=["output"]):
            name = row["output"]["waits"].removeprefix("frame:")
            if name not in newer or not set(given.get(name) or {}) - {newer[name]["version"]}:
                self._settle_approval(f"frame:{name}")

    def frames_news(self, refs: list[dict]) -> list[dict]:
        """What the last look says of the Frames on a list: ``{"name", "old", "version"}`` for one the registry has at another
        version, with ``change`` (as :meth:`frame_changes` gives it) or ``error``, and ``{"name", "old", "gone": True}`` for one
        it lists no more. Nothing without a registry, or before a look."""
        seen = self.frames_seen() if frames.is_set() else {}
        listed = {f["name"] for f in seen.get("frames") or []}
        newer, out = seen.get("newer") or {}, []
        for r in refs if "frames" in seen else []:
            new = newer.get(r["name"])
            if r["name"] not in listed:
                if len(listed) < frames.MAX_LISTED:   # a list cut at its most says nothing of what is not on it
                    out.append({"name": r["name"], "old": r, "gone": True})
            elif new and new["version"] != r["version"]:
                n = {"name": r["name"], "old": r, "version": new["version"]}
                if new.get("sha256"):
                    n["change"] = self.frame_changes([r], [{"name": r["name"], "version": new["version"], "sha256": new["sha256"]}])[0]
                else:
                    n["error"] = new.get("error") or ""
                out.append(n)
        return out

    # ------------------------------------------------------------------ a list, checked
    def _frames_named(self, raw, actor: dict, now: list[dict]) -> list[dict]:
        """A proposed list as refs whose text Nova keeps. ``raw``: ``name@version`` each. One the list in force (``now``) names
        already stays as it was approved, so a list can be changed while the registry is away; any other is read from the
        registry, here and now."""
        from .hub import Invalid
        if not isinstance(raw, (list, tuple)):
            raise Invalid("frames is a list of Frames, each written name@version")
        if len(raw) > frames.MAX_FRAMES:
            raise Invalid(f"a list names at most {frames.MAX_FRAMES} Frames")
        held = {f"{r['name']}@{r['version']}": r for r in now}
        out = []
        try:
            for x in raw:
                x = f"{x.get('name')}@{x.get('version')}" if isinstance(x, dict) else str(x or "").strip()
                name, version = frames.parse_ref(x)
                out.append(held.get(x) or frames.keep(self.db, frames.fetch(name, version), actor["id"]))
        except frames.FramesError as exc:
            raise Invalid(str(exc)) from None
        return out

    def _check_frames(self, refs) -> list[dict]:
        """A list of refs as it may be kept: each Frame once, each with its text kept whole."""
        from .hub import Invalid
        if refs in (None, []):
            return []
        if not isinstance(refs, list) or not all(isinstance(r, dict) and set(r) == {"name", "version", "sha256"} for r in refs):
            raise Invalid("frames is a list of Frames, each at one version")
        if len(refs) > frames.MAX_FRAMES:
            raise Invalid(f"a list names at most {frames.MAX_FRAMES} Frames")
        twice = sorted({r["name"] for r in refs if sum(x["name"] == r["name"] for x in refs) > 1})
        if twice:
            raise Invalid(f"the list names {', '.join(twice)} more than once: keep one version of it")
        for r in refs:
            try:
                frames.kept(self.db, r)
            except frames.Broken as exc:
                raise Invalid(f"{exc}: take it off the list, or propose it again from the registry") from None
        return refs

    def _frames_fit(self, everyone: list[dict], own: list[dict], who: str) -> None:
        """Refuse, in words, more than an agent is given: every Frame it is given counts whole, and none is ever cut."""
        from .hub import Invalid
        refs = self.frames_together(everyone, own)
        sizes = {r["sha256"]: (self.db.frame_copies.get(r["sha256"]) or {}).get("chars") or 0 for r in refs}
        total = sum(sizes.values())
        if total > frames.MAX_ALL:
            each = "; ".join(f"{frames.ref_words(r)}, {sizes[r['sha256']]:,}" for r in refs)
            raise Invalid(f"{who} would be given {total:,} characters of Frames ({each}), and an agent is given at most "
                          f"{frames.MAX_ALL:,}: leave one out, or shorten one in the registry")

    def _frames_fit_everyone(self, refs: list[dict]) -> None:
        self._frames_fit(refs, [], "every agent")
        for m in self.db.members.find({"kind": "agent"}):
            self._frames_fit(refs, (m.get("profile") or {}).get("frames") or [], m.get("name") or m["_id"])

    # ------------------------------------------------------------------ the organization's list, proposed and approved
    def propose_frames(self, actor: dict, wanted, note: str = "") -> dict:
        """Propose the Frames every agent is given (``name@version`` each; none: no Frame for every agent). In force once
        another policy owner, who has read their text, approves it."""
        from .hub import Invalid
        self.require(actor, "policy_owner", "organization:main", "propose the Frames every agent is given")   # before any look
        now = self.frames_for_all()
        refs = self._check_frames(self._frames_named(wanted, actor, now))
        if refs == now:
            raise Invalid("those are the Frames every agent is given: there is nothing to propose")
        self._frames_fit_everyone(refs)
        return self._policy_propose(actor, "frames", EVERYONE_KEY, {"frames": refs, "was": now}, note,
                                    "A change to the Frames every agent is given waits for your approval",
                                    f"{actor.get('name') or actor['id']} proposed a change to the Frames every agent is given. "
                                    f"{schema.sentence(second(self.ask_rule(AGENTS)[0]))} reads their text and approves it, on Settings under Frames.",
                                    "/settings/frames")

    def _apply_frames(self, actor: dict, row: dict) -> None:
        from .hub import Invalid
        p, now = row["payload"], self.frames_for_all()
        if p.get("was", []) != now:
            raise Invalid("the Frames every agent is given changed after this was proposed: propose it again")
        refs = self._check_frames(p["frames"])
        self._frames_fit_everyone(refs)   # an agent's own list may have grown since
        self.db.set_setting(self.AGENT_FRAMES, refs)
        self._settle_newer()
        self.track.append(actor, "agents.frames_changed", "organization:main",
                          data={"before": now, "after": refs, "asked_by": row["author"]})

    def _frames_words(self, row: dict) -> dict:
        p = row["payload"]
        lines = [self.frame_change_words(c, "Every agent") for c in self.frame_changes(p.get("was") or [], p["frames"])]
        return {"title": "Change the Frames every agent is given",
                "lines": lines or ["The same Frames are given in another order."]}

    # ------------------------------------------------------------------ what a change to a list is, for whoever approves it
    def frame_changes(self, before: list[dict], after: list[dict]) -> list[dict]:
        """What changes between two lists, a Frame at a time: ``{"name", "old", "new"}`` (refs, or None), and for one that is new
        or at another version ``chars``, ``unseen``, ``text`` and, with an old version, ``diff``; ``broken`` instead when Nova's
        copy is not what the ref says."""
        was, now = {r["name"]: r for r in before}, {r["name"]: r for r in after}
        out = []
        for name in [*now, *(n for n in was if n not in now)]:
            old, new = was.get(name), now.get(name)
            if old == new:
                continue
            c = {"name": name, "old": old, "new": new}
            if new:
                try:
                    copy = frames.kept(self.db, new)
                    c.update(chars=copy["chars"], unseen=copy["unseen"], text=copy["text"])
                    if old:
                        c["diff"] = "\n".join(difflib.unified_diff(
                            frames.kept(self.db, old)["text"].splitlines(), copy["text"].splitlines(),
                            f"version {old['version']}", f"version {new['version']}", lineterm=""))
                except frames.Broken as exc:
                    if "text" not in c:
                        c["broken"] = str(exc)
            out.append(c)
        return out

    @staticmethod
    def frame_change_words(c: dict, who: str) -> str:
        if not c["new"]:
            return f"{who} is no longer given {frames.ref_words(c['old'])}."
        size = f" ({c['chars']:,} characters)" if "chars" in c else ""
        return (f"{who} is given {frames.ref_words(c['new'])}{size}"
                + (f" instead of version {c['old']['version']}." if c["old"] else "."))

    def _frames_were_read(self, changes: list[dict], read) -> None:
        """Whoever approves a Frame has had its words in front of them: the page, the command and the API each send back the
        digest of every text they showed (``read``), and one that was not shown is not approved."""
        from .hub import Invalid
        seen = {str(x) for x in ([read] if isinstance(read, str) else read or ())}
        unread = [frames.ref_words(c["new"]) for c in changes if c["new"] and c["new"]["sha256"] not in seen]
        if unread:
            raise Invalid(f"read the text of {', '.join(unread)} before you approve: agents are given it as it is written")
