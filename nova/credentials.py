"""A person's own credential: a passphrase, for signing in to the pages and for every electronic signature.

Tokens stay what agents, services and API clients use. A person sets their passphrase themselves, once signed in, or
with a one-time setup code a member admin gives them (or whoever runs the server does, on its command line). Nobody gives
out a passphrase. A code for somebody who owns policy or manages members does nothing until a second policy owner approves
it (a proposal, ``nova/policy.py``), and the person is told who gave a code and when.

Passphrases are stored salted and hashed with scrypt and compared in constant time; setup codes and sign-in sessions are
stored as hashes only. Failed attempts are counted per member: too many in a short time and that member is locked out for a
while. Every failure, every lock and every change is on the track; no passphrase or code ever is.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from . import clock, notices, schema
from .db import utcnow
from .setup_flow import PEOPLE, second
from .integrations import gateway
from .workflows import acts_only_source

SCRYPT_N, SCRYPT_R, SCRYPT_P = 2 ** 14, 8, 1
MIN_LENGTH = 12
MAX_LENGTH = 1024
MAX_FAILURES = 5                       # failed attempts in WINDOW from one address (or none known) before it locks
MEMBER_MAX_FAILURES = 20               # failed attempts on one member in WINDOW, from several addresses, before the
                                       # member is locked: one place guessing locks itself out, not the member
WINDOW = timedelta(minutes=15)
LOCKOUT = timedelta(minutes=15)
SESSION_LIFETIME = timedelta(hours=12)
SETUP_LIFETIME = timedelta(hours=72)
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I: read aloud or copied by hand
CODE = "code"  # the kind of proposal that a code for whoever decides here is, by their member id (``nova/policy.py``)
THE_SERVER = "whoever runs the server, on its command line"
SIGN_IN = {"id": "sign-in", "kind": "automation", "name": "Sign-in"}  # who records an attempt nobody is signed in for
ACCOUNT_WORKFLOW = "account-notice"  # the home of a notice to a member about their own account
ACCOUNT_SOURCE = acts_only_source(
    ACCOUNT_WORKFLOW, "About your account",
    "Something was done to a member's own account that they should know of at once.",
    "look", "Check that you expected it")


def hash_passphrase(passphrase: str, salt: bytes | None = None, n: int = SCRYPT_N, r: int = SCRYPT_R,
                    p: int = SCRYPT_P) -> str:
    salt = salt if salt is not None else secrets.token_bytes(16)
    dk = hashlib.scrypt(passphrase.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=64 * 1024 * 1024)
    return f"scrypt${n}${r}${p}${salt.hex()}${dk.hex()}"


def check_passphrase(passphrase: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, want = stored.split("$")
        if algo != "scrypt":
            return False
        got = hash_passphrase(passphrase, bytes.fromhex(salt), int(n), int(r), int(p)).split("$")[-1]
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


_DUMMY = None


def _dummy() -> str:
    """A hash to check against when there is none, so an unknown member takes as long as a wrong passphrase."""
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_passphrase(secrets.token_hex(16))
    return _DUMMY


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _norm_code(code: str) -> str:
    return "".join(ch for ch in str(code or "").upper() if ch.isalnum())


def _parse(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def _stamp(t: datetime) -> str:
    return t.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sentence(words: str) -> str:
    return words[:1].upper() + words[1:]


class CredentialsMixin:
    """Passphrases, setup codes and sign-in sessions, mixed into the Hub."""

    # ------------------------------------------------------------------ checks
    def has_passphrase(self, mid: str) -> bool:
        return self.db.passphrases.exists({"_id": mid})

    def _passphrase_problem(self, mid: str, passphrase: str) -> str | None:
        if not isinstance(passphrase, str) or len(passphrase) < MIN_LENGTH:
            return f"a passphrase is at least {MIN_LENGTH} characters: a few words you will remember"
        if len(passphrase) > MAX_LENGTH:
            return "that passphrase is too long"
        if len(set(passphrase)) < 5 or mid.lower() in passphrase.lower():
            return "that passphrase is too easy to guess: use a few words, not your id or one repeated character"
        return None

    def _locked_until(self, mid: str, now: datetime) -> datetime | None:
        row = self.db.signin_failures.get(mid)
        if row and row["locked_until"] and _parse(row["locked_until"]) > now:
            return _parse(row["locked_until"])
        return None

    @staticmethod
    def _client_key(client: str | None) -> str | None:
        """Where failures from one address are counted: never a member id (those have no space)."""
        return f"client {str(client)[:64]}" if client else None

    def _bump_failures(self, key: str, now: datetime, limit: int) -> tuple[int, str | None]:
        row = self.db.signin_failures.get(key)
        count, first = 1, now
        if row and now - _parse(row["first_at"]) < WINDOW:
            count, first = row["count"] + 1, _parse(row["first_at"])
        locked = _stamp(now + LOCKOUT) if count >= limit else None
        self.db.signin_failures.replace({"_id": key, "member": key, "count": count, "first_at": _stamp(first),
                                         "locked_until": locked})
        return count, locked

    def _record_failure(self, mid: str, what: str, actor: dict | None = None, client: str | None = None) -> None:
        """Count a failed attempt for ``mid`` and put it on the track; the count and the event outlive a rollback.
        With the ``client`` address it came from, that address is counted too and locks first (at MAX_FAILURES):
        the member is locked only by failures from several places (MEMBER_MAX_FAILURES), so someone guessing from
        one place cannot lock a colleague out. Without one (signing, the command line) the member locks at
        MAX_FAILURES. A member who is locked is told, by a notice on their work."""
        mid = str(mid)[:64]
        ckey = self._client_key(client)
        limit = MEMBER_MAX_FAILURES if ckey else MAX_FAILURES

        def write():
            now = clock.real()
            extra = {}
            if ckey:
                _, c_locked = self._bump_failures(ckey, now, MAX_FAILURES)
                extra = {"from": str(client)[:64], **({"address_locked_until": c_locked} if c_locked else {})}
            count, locked = self._bump_failures(mid, now, limit)
            seq = self.track.append(actor or SIGN_IN, "signin.failed", f"member:{mid}",
                                    data={"what": what, "attempt": count, **extra,
                                          **({"locked_until": locked} if locked else {})})
            if locked and count == limit:  # just locked: tell them, so a lockout by someone else is noticed
                target = self.db.members.get(mid)
                if target and target.get("kind") == "person" and target.get("status") == "active":
                    self._account_notice(
                        SIGN_IN, target, seq, "Your account is locked for a while after failed attempts",
                        f"There were {count} failed attempts to {what} as you, with a wrong passphrase or setup "
                        f"code, so your account is locked until {self._shown_time(locked)}. If that was not you, "
                        f"tell a policy owner now; if it was, wait, or ask a member admin for a setup code.",
                        {"locked_until": locked}, "account locked")
        self.db.surviving(write)

    def _shown_time(self, stamp: str) -> str:
        """A track time as a person reads it: the hour in the organization's time zone, as every page shows times."""
        from . import clock
        try:
            return clock.shown(stamp, self.engine.zone())[11:16]
        except clock.ZoneError:
            return stamp[11:16] + " UTC"

    def _clear_failures(self, mid: str) -> None:
        self.db.signin_failures.delete({"_id": mid})

    def _check_locked(self, mid: str, what: str, actor: dict | None = None, client: str | None = None) -> None:
        from .hub import Denied
        now = clock.real()
        ckey = self._client_key(client)
        here = self._locked_until(ckey, now) if ckey else None
        until = here or self._locked_until(str(mid)[:64], now)
        if until:
            self.db.surviving(lambda: self.track.append(actor or SIGN_IN, "signin.refused", f"member:{str(mid)[:64]}",
                                                        data={"what": what, "locked_until": _stamp(until),
                                                              **({"from": str(client)[:64]} if client else {})}))
            raise Denied(f"too many failed attempts{' from here' if here else ''}: try again after "
                         f"{self._shown_time(_stamp(until))}, or ask a member admin for a setup code")

    def _verify(self, mid: str, passphrase: str, what: str, actor: dict | None = None,
                client: str | None = None) -> dict:
        """The member, if ``passphrase`` is theirs; else the attempt is counted, recorded and refused."""
        from .hub import Denied, NotFound
        self._check_locked(mid, what, actor, client)
        row = self.db.passphrases.get(str(mid))
        ok = check_passphrase(str(passphrase or ""), row["hash"] if row else _dummy()) and row is not None
        member = None
        if ok:
            try:
                member = self.member(mid)
            except NotFound:
                member = None
        if not member or member["status"] != "active" or member["kind"] != "person":
            self._record_failure(mid, what, actor, client)
            raise Denied("that member id and passphrase do not match an active person")
        self._clear_failures(mid)
        return member

    # ------------------------------------------------------------------ signing in
    def sign_in(self, mid: str, passphrase: str, client: str | None = None) -> dict:
        """A person signs in with their member id and passphrase. Returns the member; raises Denied. ``client``: the
        address the attempt came from, counted (and locked) before the member is."""
        member = self._verify(str(mid or "").strip(), passphrase, "sign in", client=client)
        self.track.append(member, "signin.succeeded", f"member:{member['id']}")
        return member

    def reauthenticate(self, member: dict, passphrase: str, what: str = "sign") -> None:
        """A signature asks for the signer's passphrase again. Agents and services never sign."""
        from .hub import Denied
        if member.get("kind") != "person":
            raise Denied("only a person signs")
        if not passphrase:
            self.db.surviving(lambda: self.track.append(member, "access.denied", f"member:{member['id']}",
                                                        data={"what": f"{what} without giving their passphrase"}))
            raise Denied("to sign, give your passphrase again")
        if not self.has_passphrase(member["id"]):
            raise Denied("set a passphrase first (Your passphrase, from your name at the top of the page): "
                         "a signature asks for it")
        self._verify(member["id"], passphrase, what, actor=member)

    # ------------------------------------------------------------------ setting it
    def set_passphrase(self, actor: dict, mid: str, new: str, current: str | None = None) -> None:
        """A person sets their own passphrase; changing one asks for the current one."""
        from .hub import Denied, Invalid
        if actor.get("id") != mid or actor.get("kind") != "person" or actor.get("status") != "active":
            raise Denied("a passphrase is set by the person it belongs to (a member admin can issue a setup code)")
        if self.has_passphrase(mid):
            self._verify(mid, current or "", "change passphrase", actor=actor)
        problem = self._passphrase_problem(mid, new)
        if problem:
            raise Invalid(problem)
        # a passphrase changed in a session the code's issuer could have opened is still theirs to know: whoever
        # issued the code stays on it (and who approved it), so roles given later that they do not reach still clear it
        prev = self.db.passphrases.get(mid) or {}
        self._store_passphrase(actor, mid, new, how="set by the member", issued_by=prev.get("issued_by"),
                               approved_by=prev.get("approved_by"), own=True)

    def _store_passphrase(self, actor: dict, mid: str, new: str, how: str, cause: int | None = None,
                          issued_by: str | None = None, approved_by: str | None = None, own: bool = False) -> None:
        with self.db:
            self.db.passphrases.replace({"_id": mid, "member": mid, "hash": hash_passphrase(new), "set_at": utcnow(),
                                         "set_by": actor["id"], "issued_by": issued_by, "approved_by": approved_by,
                                         **({"own": True} if own else {})})
            self.db.sessions.update({"member": mid, "revoked": 0}, {"$set": {"revoked": 1}}, many=True)
            self._clear_failures(mid)
            self.track.append(actor, "credential.passphrase_set", f"member:{mid}", cause=cause, data={"how": how})

    # ------------------------------------------------------------------ whose code takes two
    def decides_here(self, target: dict, coming: bool = False) -> bool:
        """Whether ``target``, a person, owns policy or manages members: by a list, as the organization's owner, or with its key. A code for
        them takes two people. ``coming``: or will, once the groups asked for them are approved."""
        if target["kind"] != "person":
            return False
        if any(self.is_listed(target, rel, "organization:main") for rel in ("policy_owner", "member_admin")) or \
                (self.key_holder() or {}).get("id") == target["id"]:
            return True
        return coming and bool(set((self.role_request(target["id"]) or {}).get("roles") or []) & self.privileged_roles())

    def _by_another(self, row: dict) -> bool:
        """Whether the code (a row of ``setup_codes``, or the passphrase set with it) came from another member, who has known it. Whoever runs
        the server is no member."""
        who = row.get("issued_by")
        return bool(who) and who != row["member"] and self.db.members.exists({"_id": who})

    def _by_one(self, row: dict) -> bool:
        """:meth:`_by_another`, and no second person approved it."""
        return self._by_another(row) and not row.get("approved_by")

    def ends_with(self, target: dict, groups) -> bool:
        """Whether the passphrase of ``target`` ends once they are in ``groups`` (``_ends_if_by_one``)."""
        row = self.db.passphrases.get(target["id"])
        return row is not None and self._by_one(row) and bool((set(groups) - set(target["roles"])) & self.privileged_roles())

    def _ends_if_by_one(self, actor: dict, mid: str, old: bool = True) -> bool:
        """For whoever has just come to decide here: a code that one person alone gave them, and the passphrase set with it, end. They get
        another, which a second policy owner approves. True when their passphrase ended. ``old=False``, where it is not known that they have
        just come to: a passphrase kept from before codes were approved says nothing of it, and stays."""
        if not self.decides_here(self.member(mid)):
            return False
        for code in self.db.setup_codes.find({"member": mid, "used_at": None}):
            if self._by_one(code):
                self.db.setup_codes.set(code["code_hash"], {"used_at": "superseded " + utcnow()})
        row = self.db.passphrases.get(mid)
        if row is None or not self._by_one(row) or not old and "approved_by" not in row:
            return False
        self._clear_passphrase(actor, mid, "set with a setup code that one person gave, and they own policy or manage members now: "
                                           f"{second(self.ask_rule(PEOPLE)[0])} approves their next code")
        return True

    # ------------------------------------------------------------------ giving a code
    def issue_setup_code(self, actor: dict, mid: str) -> dict:
        """A one-time code with which a person sets their passphrase (a first one, or a forgotten one). A member admin
        gives it, never to themselves; the CLI gives it as the installer. Only its hash is kept, and any earlier
        unused code for the member stops working. For somebody who decides here (:meth:`decides_here`) it is asked for: it does nothing until a
        second policy owner approves it (``waits`` in what is returned). The member is told (a notice on their work, which their next sign-in
        opens) who gave it and when."""
        with self.reach_memo():  # reach is asked of the issuer and of every policy owner: read it once each
            return self._issue_setup_code(actor, mid)

    def setup_code_refusal(self, actor: dict, mid: str, _who: bool = True) -> dict | None:
        """Why ``actor`` may not issue ``mid`` a setup code, or None when they may. The Team page's card and the
        action both ask this one question, so a button is never shown that is then refused. Returns
        ``{"why", "beyond", "who", "reach"}``: ``reach`` is true when the actor manages members or owns policy but
        the member reaches further (or approves changes); ``who`` names the active people who may issue it."""
        target = self.member(mid)
        if actor.get("kind") == "installer":
            return None
        if actor["id"] == mid:
            return {"why": "a member admin does not issue a setup code to themselves: another member admin does, "
                           "or change your passphrase with your current one", "beyond": [], "who": [], "reach": False}
        admin = self.can(actor, "member_admin", "organization:main")
        if not admin and not self.is_policy_owner(actor):
            return {"why": "issuing a passphrase setup code needs a member admin", "beyond": [], "who": [],
                    "reach": False}
        # whoever issues it can sign in as the member: they must reach as far as the member does. A member admin
        # does for most; for a specialist's account, someone who reads what they read issues it instead
        person = target["kind"] == "person"
        waiting = set((self.role_request(mid) or {}).get("roles") or []) if person else set()
        beyond = self.reach_beyond(actor, mid, set(target["roles"]) | waiting) if person else []
        # a power the member holds that the issuer lacks (a member admin who is not a policy owner may not issue a
        # policy owner a passphrase: they would sign in as someone who approves what they cannot)
        powers = [words for rel, words in (("policy_owner", "approves changes as a policy owner"),
                                           ("member_admin", "manages members"))
                  if person and self.is_listed(target, rel, "organization:main") and not self.can(actor, rel, "organization:main")]
        privileged = bool(set(target["roles"]) & self.privileged_roles())
        if not beyond and not powers and (admin or (person and not privileged)):
            return None
        who = [m["name"] for m in self.members("person") if m["status"] == "active" and m["id"] not in (mid, actor["id"])
               and self.setup_code_refusal(m, mid, _who=False) is None] if _who else []
        if powers:   # what tells most comes first
            more = f", and reaches information {actor['name']} does not ({', '.join(beyond)})" if beyond else ""
            why = (f"{target['name']} {' and '.join(powers)} and {actor['name']} does not{more}: someone who does issues "
                   f"their setup code")
        elif beyond:
            why = (f"{target['name']} reaches information {actor['name']} does not ({', '.join(beyond)}): someone "
                   f"who does issues their setup code")
        else:
            why = f"{target['name']} approves changes or manages members: a member admin issues their setup code"
        why += (f" ({', '.join(who)})" if who else
                f". Nobody on the team may, so the server holder issues it on the computer Nova runs "
                f"on, with `{self.holder_setup_command(mid)}`")
        return {"why": why, "beyond": beyond, "who": who, "reach": True}

    @staticmethod
    def holder_setup_command(mid: str) -> str:
        """How the server holder issues a member's setup code when nobody on the team may (the command line)."""
        return f"nova member passphrase-link {mid} --as {mid}"

    def _issue_setup_code(self, actor: dict, mid: str) -> dict:
        from .hub import Denied, Invalid
        target = self.member(mid)
        refusal = self.setup_code_refusal(actor, mid)
        if refusal:
            if refusal["reach"]:
                self.track.append(actor, "access.denied", f"member:{mid}",
                                  data={"relation": "member_admin", "what": "issue a setup code"})
                raise Denied(refusal["why"])
            if actor["id"] == mid:
                raise Denied(refusal["why"])
            self.require(actor, "member_admin", "organization:main", "issue a passphrase setup code")
        if target["kind"] != "person":
            raise Invalid(f"{target['name']} is not a person: agents and services use tokens")
        if target["status"] != "active":
            raise Invalid(f"{target['name']} is switched off")
        self._codes_used_here()
        raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(20))
        code = "-".join(raw[i:i + 5] for i in range(0, 20, 5))
        server = actor.get("kind") == "installer"
        waits = not server and self.decides_here(target, coming=True)
        expires, now = None if waits else _stamp(clock.real() + SETUP_LIFETIME), utcnow()
        with self.db:
            for old in self.db.policy_changes.find({"kind": CODE, "key": mid, "status": "proposed"}):
                self._withdraw_policy(actor, old, "a newer code replaces it")
                self._settle_approval(f"policy:{CODE}:{mid}")
            self.db.setup_codes.update({"member": mid, "used_at": None}, {"$set": {"used_at": "superseded " + now}}, many=True)
            asked = self._ask_for_code(actor, target) if waits else None
            code_hash = _sha(_norm_code(code))
            self.db.setup_codes.insert({"_id": code_hash, "code_hash": code_hash, "member": mid, "issued_by": actor["id"], "created_at": now,
                                        "expires_at": expires, "used_at": None, "approved_by": None, "waits": asked["_id"] if asked else None})
            if waits:
                seq = self.track.append(actor, "credential.setup_asked", f"member:{mid}", data={"needs_approval": True})
                self._tell_member(actor, target, seq, now, waits=True)
            else:
                seq = self.track.append(actor, "credential.setup_issued", f"member:{mid}",
                                        data={"expires_at": expires, **({"by": THE_SERVER} if server else {})})
                self._tell_member(actor, target, seq, now)
        return {"member": mid, "code": code, "expires_at": expires, "waits": waits}

    @staticmethod
    def _codes_used_here() -> None:
        """Refused where something in front of Nova signs people in: nobody has a passphrase then."""
        from .hub import Invalid
        if by := gateway.signs_people_in():
            raise Invalid(f"{by} signs people in here: nobody sets a passphrase, so there is no setup code to give")

    def _ask_for_code(self, actor: dict, target: dict) -> dict:
        """The proposal a second policy owner approves before the code for ``target`` works."""
        name = notices.who(target)
        return self._policy_propose(actor, CODE, target["id"], {"member": target["id"]}, "", ["A setup code for ", name, " waits for your approval"],
                                    [notices.who(actor), " asked for a code that sets ", name, f"'s passphrase. {schema.sentence(second(self.ask_rule(PEOPLE)[0]))} approves it, or "
                                     "declines it, on ", name, "'s page in the team."], f"/team/{target['id']}", exclude={target["id"]})

    def _code_words(self, row: dict) -> dict:
        """``policy_words`` of a code that waits."""
        name, by = self.member_name_of(row["key"]), self.member_name_of(row["author"])
        return {"title": f"Let a setup code set {name}'s passphrase",
                "lines": [f"{by} has the code and gives it to {name}. It works once, within {int(SETUP_LIFETIME.total_seconds() // 3600)} hours of "
                          f"the approval; until then it does nothing.",
                          f"Whoever uses it can sign in as {name}, who owns policy or manages members (or is to). Ask {name} whether they need it.",
                          f"Once it is used, {name}'s other sessions end and their old passphrase stops working. {name} is told who gave it and "
                          f"who approved it."]}

    def _apply_code(self, actor: dict, row: dict) -> None:
        """A second policy owner approved the code: it works from now on, once and for a while. It is checked against what holds now."""
        from .hub import Denied, Invalid
        self._codes_used_here()
        mid = row["key"]
        target, asker = self.member(mid), self.member(row["author"])
        code = self.db.setup_codes.find_one({"waits": row["_id"], "used_at": None})
        if code is None:
            raise Invalid("that code is not kept here any more: ask for a new one")
        if target["status"] != "active":
            raise Invalid(f"{target['name']} is switched off")
        by_key = asker["status"] == "active" and (self.key_holder() or {}).get("id") == asker["id"]   # (theirs on a page only: it was asked then)
        if not by_key and (asker["status"] != "active" or self.setup_code_refusal(asker, mid, _who=False)):
            raise Denied(f"{asker['name']}, who asked for it, may no longer give {target['name']} a code: somebody who may asks for another")
        expires, now = _stamp(clock.real() + SETUP_LIFETIME), utcnow()
        self.db.setup_codes.set(code["code_hash"], {"waits": None, "approved_by": actor["id"], "expires_at": expires})
        seq = self.track.append(actor, "credential.setup_issued", f"member:{mid}",
                                data={"expires_at": expires, "asked_by": asker["id"], "approved_by": actor["id"]})
        self._tell_member(asker, target, seq, code["created_at"], approved=actor, at=now)

    def _tell_member(self, actor: dict, target: dict, cause: int, given: str, *, waits: bool = False, approved: dict | None = None,
                     at: str = "") -> str:
        """A notice to the member that a setup code for their account was given: by whom and when (``given``), and by whom it was
        ``approved`` (``at``). Whoever holds it can set their passphrase and sign in as them, and it ends their sessions once used. ``waits``:
        it was asked for and does nothing yet; that notice goes when it is decided."""
        who, begins = (THE_SERVER, _sentence(THE_SERVER)) if actor.get("kind") == "installer" else [notices.who(actor)] * 2
        if waits:
            title = ["A setup code for your account was asked for by ", who]
            said = [begins, f" asked for a code that sets your passphrase, on {self._day_and_time(given)}. It does nothing until {second(self.ask_rule(PEOPLE)[0])} "
                    "approves it."]
        else:
            title = ["A setup code for your account was given by ", who]
            by = [] if not approved else [", and approved it alone"] if approved["id"] == actor["id"] else ["; ", notices.who(approved), " approved it"]
            said = [begins, f" gave a code that sets your passphrase, on {self._day_and_time(given)}", *by, f", on {self._day_and_time(at)}" if approved else "",
                    ". Whoever uses it sets your passphrase and can sign in as you; your other sessions end when it is used."]
        return self._account_notice(
            actor, target, cause, title, [*said, " If you did not ask for it, tell a policy owner now."],
            {"issued_by": actor["id"], **({"approved_by": approved["id"]} if approved else {}), **({"waits": f"policy:{CODE}:{target['id']}"} if waits else {})},
            "setup code asked for" if waits else "setup code issued", run_title="A setup code for your account", ctx={"setup_issued": cause})

    def account_notices(self, mid: str) -> list[dict]:
        """What a member has not yet said they read of what was done to their account, the newest first and as they read it: their next sign-in
        opens it."""
        rows = self.db.items.find({"assignee": mid, "kind": "notice", "status": {"$in": ["open", "claimed"]}}, sort=[("n", -1)])
        ours = {r["id"] for r in self.db.runs.find({"_id": {"$in": [i["run_id"] for i in rows]}, "workflow_id": ACCOUNT_WORKFLOW}, fields=["id"])}
        return [self.engine.item_told(self.member(mid), i) for i in rows if i["run_id"] in ours]

    def codes_given(self, mid: str, limit: int = 10) -> list[dict]:
        """The setup codes given for a member's account, the newest first: by whom, when, who approved each and what became of it."""
        return self.db.setup_codes.find({"member": mid}, sort=[("created_at", -1)], limit=limit)

    def _day_and_time(self, stamp: str) -> str:
        try:
            return clock.shown(stamp, self.engine.zone()).replace(" ", " at ")
        except clock.ZoneError:
            return f"{stamp[:16].replace('T', ' at ')} UTC"

    def _account_notice(self, actor: dict, target: dict, cause: int, title, summary, data: dict,
                        what: str, run_title: str = "About your account", ctx: dict | None = None) -> str:
        """An urgent notice, on the member's own work, about their account (a setup code issued, a lockout)."""
        from .engine import _item_doc, _new_id, home_run
        item_id = _new_id("item")
        run_id = home_run(self, ACCOUNT_WORKFLOW, title=run_title, started_by=actor["id"], cause=cause,
                          ctx=ctx or {"account": cause})
        self.db.items.insert(_item_doc(
            self, id=item_id, run_id=run_id, step_id="look", kind="notice", role=None, assignee=target["id"],
            persons_only=1, status="open", cause=cause, priority="urgent",
            output={"member": target["id"], **data}, **notices.kept(title, summary=summary)))
        self.track.append(actor, "credential.member_told", f"member:{target['id']}", cause=cause,
                          data={"item": item_id, "what": what})
        return item_id

    def redeem_setup_code(self, mid: str, code: str, new: str, client: str | None = None) -> dict:
        """Set a passphrase with a setup code. Wrong codes count as failed attempts for the member (and for the
        ``client`` address they came from)."""
        from .hub import Denied, Invalid, NotFound
        mid = str(mid or "").strip()
        self._check_locked(mid, "use a setup code", client=client)
        row = self.db.setup_codes.find_one({"_id": _sha(_norm_code(code)), "member": mid})
        try:
            member = self.member(mid)
        except NotFound:
            member = None
        if row and not row["used_at"] and row.get("waits"):   # (only whoever holds the very code is told)
            self.db.surviving(lambda: self.track.append(SIGN_IN, "signin.refused", f"member:{mid}",
                                                        data={"what": "use a setup code that waits for approval"}))
            two = self.asked_two(self.policy_pending(CODE, mid) or {})[0]
            raise Denied(f"that setup code does nothing yet: it waits for {second(two)} to approve it")
        if (not row or row["used_at"] or _parse(row["expires_at"]) <= clock.real() or not member
                or member["status"] != "active" or member["kind"] != "person"
                or self._by_one(row) and self.decides_here(member)):   # (they came to decide here since)
            self._record_failure(mid, "use a setup code", client=client)
            raise Denied("that setup code is not valid for this member (it may have been used, or expired)")
        problem = self._passphrase_problem(mid, new)
        if problem:
            raise Invalid(problem)
        with self.db:
            self.db.setup_codes.set(row["code_hash"], {"used_at": utcnow()})
            if (before := self.db.passphrases.get(mid)) and self._by_another(before):
                self._revoke_all(member, mid, "made while a passphrase set with somebody else's code was in force")
            self._store_passphrase(member, mid, new, how=f"with a setup code issued by {row['issued_by']}",
                                   issued_by=row["issued_by"], approved_by=row.get("approved_by"))
        return member

    # ------------------------------------------------------------------ sessions (the pages' cookie)
    def start_session(self, member: dict) -> str:
        raw = "novas_" + secrets.token_urlsafe(32)
        h = _sha(raw)
        self.db.sessions.insert({"_id": h, "session_hash": h, "member": member["id"], "created_at": utcnow(),
                                 "expires_at": _stamp(clock.real() + SESSION_LIFETIME), "revoked": 0})
        return raw

    def session_member(self, raw: str) -> dict | None:
        if not raw or not raw.startswith("novas_"):
            return None
        row = self.db.sessions.find_one({"_id": _sha(raw), "revoked": 0})
        if not row or _parse(row["expires_at"]) <= clock.real():
            return None
        try:
            m = self.member(row["member"])
        except Exception:  # noqa: BLE001
            return None
        return m if m["status"] == "active" else None

    def end_session(self, raw: str) -> None:
        if raw:
            self.db.sessions.set(_sha(raw), {"revoked": 1})

    def end_sessions(self, mid: str) -> int:
        return self.db.sessions.update({"member": mid, "revoked": 0}, {"$set": {"revoked": 1}}, many=True)
