"""The Hub: one organization's members, permissions, records, workflows and track, in one object.

Everything a person does in the web shell and everything an agent does over the API goes through these methods, with
the acting member passed in. There is no back door for agents: they call the same API with their own credentials.
"""

from __future__ import annotations

import dataclasses
import difflib
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
import weakref
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import partial
from pathlib import Path

from . import acting
from . import actions as actionsmod
from . import agent_reads
from . import approved
from . import blocks as blockmod
from . import clock
from . import codes
from . import filetext
from . import frames
from . import handover
from . import keylinks
from . import lockout
from . import kinds
from . import protocols
from . import markup
from . import naming
from . import notices
from . import definitions, hooks, remarks, type_keys
from . import schema
from . import person_paths
from . import pictures
from . import ranks
from . import shown as shownmod
from . import visibility
from . import reach as reachmod
from . import connectors
from . import pack as packmod
from . import overlay_diff
from . import overlay_scripts
from . import module_package
from . import module_store
from . import overlay_store
from . import upgrades
from . import workflows as wfmod
from .authz import LIST_RELATIONS, Authorizer, LocalAuthorizer, OLDER_NAMES, SCHEME_RELATIONS, newer
from .contract import TooOldToRun, check_still_runs
from .db import Database, open_database, utcnow
from .integrations import convert
from .store import ASC, DESC, OWN_LOAD, RUNS_NEWEST, Shut, Store, Transient
from .catalog import CatalogMixin, lifecycle_fit
from .credentials import CODE, CredentialsMixin
from .outbox import OutboxMixin
from .move_space import KEYED_BY, MoveSpaceMixin
from .moves import MovesMixin
from .activity import ActivityMixin
from . import gates
from .gates import GatesMixin
from .history import HistoryMixin
from .elsewhere import Elsewhere
from .journey import JourneyMixin
from .order import OrderMixin
from .org_key import OrgKeyMixin
from .owners import OwnersMixin, Package
from .panel import PanelMixin
from .sign_in_groups import SignInGroupsMixin
from .tapas_people import TapasMixin
from .handover import HandOverMixin
from .places import kept_at, kept_where, moves_by_place
from .retype import RetypeMixin
from .type_handover import TypeHandOverMixin, say_new_names
from .agent_frames import NEVER_FROM_AN_OVERLAY, FramesMixin
from .agent_queue import AgentQueueMixin
from .agent_workers import WorkersMixin
from .policy import PolicyMixin
from .drawings import DRAWINGS_OPEN
from . import permission_lines, setup_flow, specifications
from .groups import GROUPS_SEEN, SPONSORS, GroupsMixin
from .people import MEMBERS_SEEN, PeopleMixin, is_member_type
from .permissions import PermissionsMixin
from .why import WhyMixin
from .setup_flow import AGENTS, OUTSIDE, PEOPLE, RULES, SetupFlowMixin
from .setup_space import SETUP_REF, SETUP_SEEN, SETUP_TYPE, SetupSpaceMixin, is_setup_type
from .definition_drafts import DefinitionDraftsMixin
from .definition_records import DefinitionRecordsMixin, is_definition_type
from .module_records import module_types, ModuleRecordsMixin, is_module_type
from .view_files import ViewFilesMixin
from .view_records import ViewRecordsMixin, is_view_type, view_in
from .deletion import DeletionMixin
from .pull_back import PullBackMixin
from .revisions import DropRevisionMixin
from .agent_drafts import AgentDraftsMixin
from .assignees import AssigneesMixin
from .back_to_default import BackToDefaultMixin
from .reporters import ReportersMixin
from .package_history import PackageHistoryMixin
from .under import UnderMixin
from .space_lists import SpaceListsMixin
from .shipped import ShippedRecordsMixin
from .where_used import WhereUsedMixin
from .access_edit import AccessEditMixin
from .space_choice import SpaceChoiceMixin
from .leaveout import LeaveOutMixin
from . import limits as limitsmod
from .limited_work import LimitedWorkMixin
from .limits import LimitsMixin
from .models import default_model
from .records import LocalRecordStore, RecordStore, new_id
from .anchors import SetupError
from .anchors import choose as anchors_for
from .states import leads_back, terminal_states
from .track import Track, hub_secret, with_older
from . import decimals
from . import expr
from . import web_access
from . import who_changes

_ASK = object()  # an argument not given: asked of the hub
RISK_ORDER = {"low": 0, "medium": 1, "high": 2}
THINKING_ORDER = {"low": 0, "medium": 1, "high": 2, "max": 3}  # an agent profile's thinking
APPROVAL_TITLE = "Waiting for a policy owner"
APPROVAL_WORKFLOW = "approval-notice"  # the home of a notice that a change waits for a policy owner's approval
APPROVAL_SOURCE = wfmod.acts_only_source(
    APPROVAL_WORKFLOW, APPROVAL_TITLE,
    "A change someone asked for waits for a second policy owner to approve it.", "look", "Approve or decline it")
# the hub's own actors (a workflow, a module, a pack, a record type, a trigger, the command line): who did the work,
# named as a member is, though no member is kept for them
BUILT_IN_ACTORS = ("workflow:", "module:", "pack:", "type:", "trigger:", "cli:")


@dataclass
class OverlayTarget:
    """An overlay's files as a review, an upgrade or a status looks at them: one snapshot, unpacked and read from there,
    so what is said of it, signed for and put into force are the same bytes."""
    folder: str                            # the overlay's folder name
    files: list                            # [(path, bytes)]
    pack: "packmod.Pack"                   # read from the unpacked files, its code not run
    origin: str                            # "candidate" (reviewed, waiting), "source" or "given" (a folder), "copy" (in force)
    source: str | None = None              # the folder they were read from, where they were read from one

    @property
    def digest(self) -> str:
        return overlay_store.digest_of(self.files)


@dataclass
class OfferedModule:
    """A version of a module that could be put in force, before it is loaded: where to read it, and where it comes from."""
    id: str
    folder: Path
    version: str
    # "nova": it came with this Nova (the modules directory); "package": added as a signed file, waiting; "copy": the one in force
    origin: str = "nova"
    files: list | None = None              # [(path, bytes)], where they were read already (``Hub._module_target``)
    package: dict | None = None            # what the track says of the package (``Hub.waiting_package``)


class HubError(Exception):
    status = 400
    see: tuple[str, str] | None = None   # where what stands in the way is changed: an address and its words, a link under the refusal


class Denied(HubError):
    status = 403


class NotFound(HubError):
    status = 404


class Invalid(HubError):
    status = 422

    def __init__(self, message: str, problems: list[str] | None = None, once: bool = False):
        super().__init__(message)
        self.problems = problems or [message]
        self.once = once  # an agent's answer refused only for what it is told of once (``nova.fields.ONCE``)


class LockOutNeeded(Invalid):
    """A change to what is installed does more to the records than one transaction holds (``upgrades.one_step``): nothing of it was
    done, and it is started again with everyone locked out, by a person who was told so. ``records``: about how many it changes;
    ``why``: in words, more than are changed while people work, or (``late``) not done in the time they can be kept waiting."""

    def __init__(self, records: int, types: list[str], late: bool = False):
        self.records, self.types = records, types
        self.why = "which takes longer here than people can be kept waiting" if late else "more than are changed while people work"
        self.about = f"{'at least' if late else 'about'} {records:,} records" + (f" ({', '.join(types)})" if types else "") if records else \
            "what is installed"
        super().__init__(f"It changes {self.about}, {self.why}, so everyone is locked out of Nova while it "
                         f"runs. Nothing was changed. When that suits, start it again with everyone locked out")


class ProviderMissing(Invalid):
    """A data provider a step reads is not loaded (its module is not running, or nothing provides it)."""


class Conflict(Invalid):
    """The thing changed since the caller read it. ``who``: the name of whoever changed it, where it is known."""
    status = 409

    def __init__(self, message: str, problems: list[str] | None = None, *, who: str = ""):
        super().__init__(message, problems)
        self.who = who


class MoveAsks(Invalid):
    """A move takes a record to another space, and nobody has agreed to that yet: nothing has moved. ``ask``: the question
    (``nova/move_space.py``, ``_move_question``); the same call with ``agreed`` its mark makes the move."""
    status = 409
    kind = "asks"

    def __init__(self, ask: dict):
        super().__init__(f"{ask['title']} Nothing has moved yet.", ask["says"])
        self.ask = ask


def _unique_value(v, f: dict):
    """A value of a unique key as it is compared: text as a search compares it (no case, no accents, no surrounding
    spaces), a reference by the record it names (``Type/id``), whatever else it carries (a display, a pin)."""
    from .records import fold
    if f["type"] == "reference":
        ref = v.get("reference") if isinstance(v, dict) else v
        return ("ref", ref.strip()) if isinstance(ref, str) else ("value", v)
    return ("text", fold(v).strip()) if isinstance(v, str) else ("value", v)


class Unreadable(Invalid):
    """A version of a workflow that does not pass today's rules (one approved before a rule that now refuses it):
    not read, and said so in words wherever it is asked for, until a version that passes is approved."""


class Duplicate(Conflict):
    """Another open run of the workflow already has the value its ``trigger.one_open_per`` names. ``run`` is that run;
    ``allowed``: the trigger lets the starter confirm and start another anyway (``allow_duplicate``)."""

    def __init__(self, message: str, run: dict, allowed: bool):
        super().__init__(message)
        self.run = run
        self.allowed = allowed


EVERYONE = "everyone"  # a group every person holds, and nobody assigns: it may be named in a type's or a workflow's lists, never the organization's


def _group_of(subject: str) -> str | None:
    """The group a tuple's subject names (``group:ethan-s#member``: ``ethan-s``), or None for any other subject."""
    return subject[6:-7] if subject.startswith("group:") and subject.endswith("#member") else None


def _group_set(gid: str) -> str:
    return f"group:{gid}#member"


def initials(name: str) -> str:
    """The initials of a name, at most three, its capitalised words first (Harbour Family Medicine: HFM); PH for none."""
    words = [w for w in re.split(r"[\s,.\-]+", name or "") if w and w[0].isalpha()]
    caps = [w for w in words if w[0].isupper()] or words
    return "".join(w[0].upper() for w in caps[:3]) or "PH"


# a key as someone types it: a type's key (or the organization's code) and a number, ENG-12 or ops-40
KEY_TEXT = re.compile(r"\s*([A-Za-z][A-Za-z0-9]{0,7})-([0-9]{1,9})\s*")


def _signed_comment(data: dict) -> str:
    """The comment a signature was given with: the one it signed (a decision's), else the event's own (a record
    signed), else the decision's output."""
    sg = data.get("signed") or {}
    return str(sg.get("comment") or data.get("comment") or (data.get("output") or {}).get("comment") or "")


def _and(words: list[str]) -> str:
    """"a", "a and b", "a, b and c"."""
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def member_ref(mid: str) -> str:
    return f"member:{mid}"



def hmac_ok(track, kept: dict) -> bool:
    """Whether a kept verify result carries this hub's seal (it was not written into the settings by hand)."""
    import hmac as _hmac
    from .track import canonical
    try:
        want = track.seal("verified:" + canonical({k: x for k, x in kept.items() if k != "mac"}))
        return _hmac.compare_digest(str(kept.get("mac", "")), want) and bool(kept.get("head"))
    except (TypeError, ValueError):
        return False


_SHA256 = re.compile(r"[0-9a-f]{64}")


def _day(v):
    """The day of a date or time value as stored ("2026-03-04", "2026-03-04T09:30:00Z"), or None."""
    try:
        return date.fromisoformat(v[:10]) if isinstance(v, str) else None
    except ValueError:
        return None


def _files_in(value) -> list[dict]:
    """Every attachment in a record that names a file in the hub's file store: ``{blob: <sha256>, ...}``."""
    out, stack = [], [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            if isinstance(v.get("blob"), str) and _SHA256.fullmatch(v["blob"]):
                out.append(v)
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
    return out


def _refs_in(value) -> list[str]:
    """Every "Type/id" string anywhere in a record: what the access report finds a record by, whoever it is about."""
    out: set[str] = set()
    stack = [value]
    while stack:
        v = stack.pop()
        if isinstance(v, dict):
            stack.extend(v.values())
        elif isinstance(v, list):
            stack.extend(v)
        elif isinstance(v, str) and "/" in v and len(v) <= 200:
            out.add(v)
    return sorted(out)


def _counted(got: dict) -> dict:
    """A batch's result for the track: a list by its length (each record it names has an event of its own)."""
    return {k: len(v) if isinstance(v, (list, tuple)) else v for k, v in got.items()}


def _merge_upgrade_results(so_far: dict, got: dict) -> dict:
    """What an upgrade's batches did, together: numbers (and lists, by their length) add up, a yes stays yes."""
    out = dict(so_far)
    for k, v in _counted(got).items():
        old = out.get(k)
        if isinstance(v, bool) or isinstance(old, bool):
            out[k] = bool(old) or bool(v)
        elif isinstance(v, (int, float)) and isinstance(old, (int, float)):
            out[k] = old + v
        else:
            out[k] = v
    return out


def _how(data: dict) -> str:
    """How a record was seen, for an access report: 'export (csv)' when it went out in a file."""
    how = data.get("how", "")
    return f"{how} ({data['format']})" if how == "export" and data.get("format") else how


class _OutsideCalls:
    """What ``Hub.outside`` hands back: a ``nova.outside.Service`` whose calls are on the track as ``outside.called``
    (the service's id, the method, the path without its query, the status, who called, and ``via_proxy`` when it went
    through the deployment's web proxy), never a header, a token or a body. A POST is always written; a GET only when it
    fails or answers with something but 304, so an unchanged poll
    leaves nothing. Written so it stays if the transaction around the call is undone (the service was reached)."""

    def __init__(self, hub, service_id: str, service, actor: dict):
        self.hub, self.service_id, self.service, self.actor = hub, service_id, service, actor

    def get(self, path: str, params: dict | None = None, etag: str | None = None):
        return self._call("GET", path, lambda: self.service.get(path, params, etag))

    def post(self, path: str, body: dict, only: str | None = None):
        return self._call("POST", path, lambda: self.service.post(path, body, only))

    def submit_form(self, page: str, *, fields: dict | None = None, button: tuple | None = None, **more):
        """A declared search form of a public service submitted (``Service.submit_form``): on the track as a POST to
        ``page``, never with the values of its fields, its hidden inputs or any cookie."""
        return self._call("POST", page, lambda: self.service.submit_form(page, fields=fields, button=button, **more))

    def _call(self, method: str, path: str, call):
        from . import outside
        status, error = None, None
        self.service.via_proxy = False  # of this call, not of one before it
        try:
            result = call()
            status = result[0]
            return result
        except outside.Refused as exc:
            status, error = exc.status, "Refused"
            raise
        except Exception as exc:  # noqa: BLE001 - noted by its kind alone, then the caller's
            error = type(exc).__name__
            raise
        finally:
            if method != "GET" or error or status != 304:
                shown = re.sub(r"[\x00-\x1f\x7f]", "", str(path).split("?", 1)[0].split("#", 1)[0])[:200]
                data = {"service": self.service_id, "method": method, "path": shown, "status": status,
                        "actor": self.actor["id"], **({"error": error} if error else {}),
                        **({"via_proxy": True} if self.service.via_proxy else {})}
                self.hub.db.surviving(lambda: self.hub.track.append(
                    self.actor, "outside.called", f"outside:{self.service_id}", data=data))


class Hub(CatalogMixin, CredentialsMixin, OutboxMixin, MovesMixin, ActivityMixin, JourneyMixin, HistoryMixin, OwnersMixin, OrderMixin, PanelMixin,
          RetypeMixin, HandOverMixin, TypeHandOverMixin, TapasMixin, SignInGroupsMixin, PolicyMixin, FramesMixin, LeaveOutMixin, GroupsMixin, PeopleMixin, ViewRecordsMixin, ViewFilesMixin, AccessEditMixin, SpaceChoiceMixin,
          DeletionMixin, MoveSpaceMixin, WorkersMixin, AgentQueueMixin, GatesMixin, DropRevisionMixin, PullBackMixin, AssigneesMixin, AgentDraftsMixin, ReportersMixin, UnderMixin, SpaceListsMixin, ShippedRecordsMixin, WhyMixin,
          upgrades.UpgradesMixin, PackageHistoryMixin, SetupSpaceMixin, DefinitionRecordsMixin, ModuleRecordsMixin, DefinitionDraftsMixin, BackToDefaultMixin, WhereUsedMixin,
          SetupFlowMixin, PermissionsMixin, LimitsMixin, LimitedWorkMixin, OrgKeyMixin):
    def __init__(self, state_dir: Path | str | None, *, pack: str | packmod.Pack | None = None,
                 authorizer: Authorizer | None = None, records: RecordStore | None = None, models=None,
                 keep_overlay: bool = True, overlay_source: str | None = None, database: Store | None = None):
        """``pack``: an overlay to read from where it is (``nova init``, a test); without it the organization's is the copy
        kept in the database. ``keep_overlay``: keep a copy of it, and of each module, for a database that has none yet
        (False for a command that only reads). ``overlay_source``: a folder about to be reviewed, read from if the kept copy
        does not load. ``database``: the store to work on, already open (the copies an upgrade is made on, ``nova/lockout.py``)."""
        self.state_dir = Path(state_dir) if state_dir else None
        # the organization's database (NOVA_DATABASE); a hub with no state directory gets a scratch one
        self.db = database if database is not None else open_database() if self.state_dir else \
            open_database(database=f"nova_{secrets.token_hex(6)}")
        mark = self.db.load_mark()
        if mark and mark.get("token") != OWN_LOAD.get():
            raise SetupError(self.db.unfinished_load())  # half a seed, or one still being loaded
        if said := type_keys.gone_in_force(self.db.type_versions.find({"status": {"$in": ["active", "retired"]}})):
            raise SetupError(said)   # before anything is changed
        # every write reads them: once in a transaction, and kept between transactions and requests (the store's notes)
        self.db.cache(*{t for t, _ in self.KINDS.values()}, "settings", "roles", "data_classes")
        self.db.memoized_gets |= {"records", "runs", "items"}  # a write's checks read the same few records (what owns it, what it sits under) again and again
        self.db.memoized.add("members")  # who is here is asked for each record written (whose it is, whom it names): once for all that a transaction writes
        self.db.on_write.append(self._definition_written)  # a request that writes one reads them afresh from then on
        self.db.before_commit.append(self._definitions_written)  # the records of what it wrote, in the same transaction (nova/definition_records.py)
        self.track = Track(self.db, hub_secret(self.state_dir), anchors_for(self.state_dir))
        self.track.barred = self.web_barred  # the bottom of the isolation of agents with internet access
        self.track.with_key = self.done_with_key  # what was done with the organization's key says so (nova/org_key.py)
        self.authz: Authorizer = authorizer or LocalAuthorizer(self.db)
        self.records: RecordStore = records or LocalRecordStore(self.db)
        self._defs = {}  # what is worked out from the definitions in force (``CatalogMixin``)
        if hasattr(self.records, "renames"):
            self.records.renames = self.type_renames  # a record asked for by the ref it had before its type was renamed
            self.records.split = self.split_types     # or before the kinds under it had types of their own
        self._stored_names_upgraded()
        self._overlay_tmp: Path | None = None  # where copies are unpacked for a hub with no state directory
        self._aliases: dict[str, str] | None = None   # older digests and what they covered (``_digest_aliases``)
        self.overlay_not_kept: str | None = None  # why no copy of the overlay is kept, told to whoever runs Nova
        self.modules_not_kept: dict[str, str] = {}  # the same for a module
        self.upgrade_note: str | None = None  # what this Nova does otherwise for this organization, said at its first start on it
        self._keeps = keep_overlay
        self.pack, self.module_problems, self.connector_problems, self.pack_problem, self.pack_warnings = None, {}, {}, None, []
        self._module_seq, self._modules_seen = {}, None
        # what another process puts into force (the command line) is opened by ``sync_modules``
        self._modules_live = not isinstance(pack, packmod.Pack)
        self._settings_seen: tuple | None = None  # the counter of the settings when they were last found to be so
        if pack is None:
            self._organization_opened(keep_overlay, overlay_source)
        elif pack:
            seen = (self._modules_mark(), {mid: self._module_event_seq(mid) for mid in self.installed_modules()})
            self.pack = pack if isinstance(pack, packmod.Pack) else packmod.load(pack)
            self._modules_seen, self._module_seq = seen
        self._defs_seen = self._definitions_mark(self.db.write_counters())  # before they are read: a change made meanwhile is seen after
        self._defs_reset()
        self._sealed_ok: set = set()
        self.broken_types = {}
        from .restrictions import Restrictions
        self.restrictions = Restrictions(self)  # a subject's limits on who sees what of their file
        self.db.on_begin.append(self._transaction_begun)
        self.db.on_raised.append(self._counters_raised)
        self._subjects()
        if self.pack and pack is None:
            try:
                self._search_ready(self.db.records.distinct("type"))  # a type's classes may have changed while it was down
            except Invalid:
                pass  # a type that is not as it was approved (an unsealed chain) is not read: nothing is served from it
            self._keys_ready()
            try:
                self._scopes_ready()
            except Invalid:
                # definitions that do not verify (a rebuilt or unsealed track): no type can be read anyway, since
                # every read of one fails closed. The hub still starts, the stamp stays unset, and the next start
                # with good definitions gives the rows their scope columns before anything is served.
                pass
        from .models import ModelGateway
        self.models = models or ModelGateway(self)
        from .engine import Engine
        self.engine = Engine(self)
        self.engine.zone()  # an unknown time zone, or no tz data on this machine, fails here: never wrong dates later
        self.mentions_now = threading.local()  # per thread: the mention a web agent is answering (``Mentions.reply``)
        self.agents_wanted = threading.Event()  # set when new work appears; an in-process agent loop waits on it
        self.jobs_wanted = threading.Event()  # set when a block is queued; the job workers wait on it
        if self.pack and pack is None and self._pack_in_force() is not None and not self.db.in_transaction():
            try:  # an organization upgraded before roles were taken away with what defined them is made clean at its next start
                self.retire_undefined_role_assignments(None, "found when Nova opened")
            except Exception as exc:  # noqa: BLE001 - the hub still opens; the next start tries again
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.roles_clean_failed",
                                  f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}",
                                  data={"error": str(exc)[:500]})
        if self.pack and pack is None and self._pack_in_force() is not None and not self.db.in_transaction() \
                and not self.pack_problem:
            try:  # one record for each group: made when the hub opens, for an organization that had none
                self.keep_groups()
                self.carry_views()   # and one for each view, from before views were records
                self.limit_views()   # which groups each of them is for is its limit
                self.upgrade_note = self.tell_of_making()   # and who made records by the Edit list and no longer does
            except Exception as exc:  # noqa: BLE001 - the hub still opens; the next start tries again
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.groups_failed",
                                  f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}",
                                  data={"error": str(exc)[:500]})
        if self.pack and pack is None and self.pack.upgrades and self._pack_in_force() is not None:
            # an upgrade whose definitions were approved before this pack.py was running, or one a restart stopped
            # part way: the hub still opens if it fails, and the track says what did not happen
            self._upgrades_after(None)
        elif self.pack and pack is None and self._pack_in_force() is not None and not self.db.in_transaction():
            try:  # a sweep a restart cut short goes on (each type's is done once per version of its workflow)
                self.walk_unwalked(None)
            except Exception as exc:  # noqa: BLE001 - the hub still opens; each record is picked up when written
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.walk_failed",
                                  f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}",
                                  data={"error": str(exc)[:500]})
            self.shipped_after()   # (``_upgrades_after`` ends so too)

    # What was stored under the word "practice" before Nova said "organization": a setting (and where a setting names
    # one), a key inside the pinned pack settings, the MCP server of the organization's own definitions, and the
    # authorization object ``practice:main``. Opening a hub moves each to its new name (idempotent; what is already
    # under the new name is kept and the old is dropped). The track is never rewritten: its events keep their kinds
    # and targets, and readers take both (``track.OLDER_KINDS``).
    OLDER_SETTINGS = {"practice": "organization", "practice_local": "organization_local",
                      "mcp_request:practice": "mcp_request:organization"}

    def _stored_names_upgraded(self) -> None:
        db = self.db
        if "demo_picks" in db.collections():  # who a viewer picked to act as: the picker is gone (its demo.picked events stay on the track)
            db.db.drop_collection("demo_picks")
        with db:
            for old, new in self.OLDER_SETTINGS.items():
                value = db.get_setting(old)
                if value is not None:
                    if db.get_setting(new) is None:
                        db.set_setting(new, value)
                    db.del_setting(old)
            for key in ("pack_config", "mcp_access"):  # a key of the setting's own value
                held = db.get_setting(key)
                if isinstance(held, dict) and "practice" in held:
                    held = dict(held)
                    value = held.pop("practice")
                    held.setdefault("organization", value)
                    db.set_setting(key, held)
            # a role or access class proposed under Settings and not yet approved: those are no longer changed there
            db.policy_changes.update({"kind": {"$in": ["role", "data_class"]}, "status": "proposed"},
                                     {"$set": {"status": "withdrawn"}}, many=True)
            rename = getattr(self.authz, "rename_object_type", None)
            if rename:  # an OpenFGA store is moved by ``nova openfga init`` (docs/customizing.md), not here
                rename("practice", "organization")
                # what a role and a data class were (``role:x#assignee``, ``data_class:x#writer``) is written again as
                # the group and the scheme they became: the same ids, before anything reads a tuple
                for old, (new, relations) in OLDER_NAMES.items():
                    rename(old, new, relations)

    # ------------------------------------------------------------------ the organization pack, under change control
    # (``roles`` and ``data_classes`` are the groups and the schemes the pack declares, as the database holds them)
    PACK_CONFIG = ("organization", "subjects", "calendar", "events", "record_labels", "roles", "data_classes", "access",
                   "portal", "models", "internet", "connector_settings", "type_numbers", "left_out")

    # A setting an older hub pinned under another name or shape, carried over when the new one is first pinned: the
    # setting, the one it was, and how the old value is read as the new. Only what a policy owner already put into
    # force is carried (never what the files on disk now say), so a hub installed before the change keeps its own.
    PACK_CONFIG_CARRIED = {"subjects": ("subject", packmod.subjects_from_pinned)}

    @classmethod
    def _pack_config(cls, p: packmod.Pack) -> dict:
        return {k: getattr(p, k) for k in cls.PACK_CONFIG}

    def _carry_pinned(self, cfg: dict) -> dict:
        """The pinned settings with each one an older hub pinned in its older form carried into the new (when the new
        is not pinned, or was pinned empty by a hub that did not know the old), and the older form no longer kept."""
        out = dict(cfg)
        for k, (old_key, read) in self.PACK_CONFIG_CARRIED.items():
            if out.get(old_key) and not out.get(k):
                try:
                    out[k] = read(out[old_key])
                except ValueError:
                    continue  # not readable as the new form: left for review and upgrade
            if out.get(k):
                out.pop(old_key, None)
        if out != cfg:
            self.db.set_setting("pack_config", out)
        return out

    def _pack_path(self) -> str | None:
        """The folder the organization's overlay came from: the one recorded (``pack``). Nova runs the copy kept in the
        database (below), so a recorded folder that changed or is gone is no problem there, and it is never looked for
        elsewhere. A database that keeps no copy yet finds its overlay as before: the folder it was installed from, or,
        when that is gone (moved out of the source tree, a checkout elsewhere), the overlay of that name as
        ``packmod.find`` finds it now, remembered. Only the place is looked up again: what the files say is still held to
        the digest put into force."""
        stored = self.db.get_setting("pack")
        if not stored or not isinstance(stored, str):
            return stored
        if stored.startswith(overlay_store.KEPT):
            return None
        if definitions.has_unit_file(Path(stored), "pack") or self._files_named() is not None:
            return stored
        try:
            found = str(packmod.find(Path(stored).name))
        except (FileNotFoundError, ValueError):
            return stored  # loading it names what is wrong
        self.db.set_setting("pack", found)
        return found

    # ------------------------------------------------------------------ the overlay's files, kept in the database
    # ``nova/overlay_store.py``. The signed install and upgrade events name the files digest of the copy put into force
    # (and ``organization.files_kept`` for a database that had none); the hub runs that copy, unpacked under its state
    # directory, and no other.
    FILES_EVENTS = ("organization.installed", "organization.upgraded", "organization.files_kept")

    def _files_named(self) -> dict | None:
        """The data of the newest event that puts files into force, when it names them (``files``: their digest,
        ``folder``: the overlay's folder name); None for a database whose overlay no copy was kept of."""
        rows = self.track.trusted({"action": {"$in": with_older(*self.FILES_EVENTS)}}, sort=[("seq", DESC)], limit=1)
        data = rows[0]["data"] if rows else {}
        return data if data.get("files") else None

    def _unpack(self, folder: str, files: list, store=overlay_store) -> Path:
        """The files unpacked (made or put right) by ``store`` (the overlay's, or ``module_store``): under the state
        directory, else a private folder that goes with the hub."""
        under = "modules" if store is module_store else "overlays"
        if self.state_dir and self._overlay_tmp is None:
            try:
                return store.unpack(self.state_dir / under, folder, files)
            except OSError:
                pass  # a state directory that cannot be written: the copy goes with this process
        if self._overlay_tmp is None:
            self._overlay_tmp = Path(tempfile.mkdtemp(prefix="nova-overlay-"))
            weakref.finalize(self, shutil.rmtree, str(self._overlay_tmp), True)
        return store.unpack(self._overlay_tmp / under, folder, files)

    def _load_overlay(self, where, **kwargs) -> packmod.Pack:
        """An overlay read on the modules this organization has in force (``_modules_at``), whatever this Nova came with. One
        that is not in force yet may list the groups of a module that waits to be installed."""
        if "modules_at" not in kwargs:
            kwargs["modules_at"] = self._modules_at() if self._places is None else self._places
        if not kwargs.get("in_force"):
            here = self.installed_modules()
            kwargs["waiting_at"] = {mid: package.folder for mid in self.packages_waiting()
                                    if mid not in here and (package := self.package_offered(mid)[0]) is not None}
        return packmod.load(str(where), **kwargs)

    def _load_staged(self, where: Path, **kwargs) -> packmod.Pack:
        p = self._load_overlay(where, **kwargs)
        p.folder_name = where.name  # shown by its folder name, not by where it was unpacked
        return p

    def _open_overlay(self, keep: bool, source: str | None) -> tuple[str | None, str | None]:
        """``(the folder to read the organization's overlay from, what is wrong with the kept copy)`` as the hub opens."""
        stored = self.db.get_setting("pack")
        if not stored or not isinstance(stored, str):
            return stored, None
        named = self._files_named()
        if named is None and keep and not self.db.in_transaction():
            self._adopt_overlay()
            named = self._files_named()
        if named is None:
            return self._pack_path(), None
        try:
            doc = overlay_store.find(self.db, self.db.get_setting(overlay_store.IN_FORCE))
            folder, files = overlay_store.contents(doc)
            actual = overlay_store.digest_of(files)
            where = str(self._unpack(folder, files))
        except (overlay_store.Refused, OSError) as exc:
            return self._overlay_fallback(f"the copy of the overlay kept in the database does not read ({exc})", source)
        if not (doc["_id"] == named["files"] == actual and folder == named.get("folder")):
            return where, ("the files of the overlay kept here are not those put into force (they are "
                           f"{actual[:12]}, the track names {str(named['files'])[:12]}), so its code is not run: a policy "
                           "owner reviews them and another upgrades to them (nova overlay review / nova overlay upgrade)")
        return where, None

    def _overlay_fallback(self, why: str, source: str | None) -> tuple[str, str]:
        """Where the organization's definitions are read from when the kept copy cannot be run: the copy itself, the
        folder about to be reviewed, the folder it came from, or the reviewed files waiting; never with their code."""
        def kept(setting):
            doc = overlay_store.find(self.db, self.db.get_setting(setting))
            return str(self._unpack(*overlay_store.contents(doc)))

        for where in (lambda: kept(overlay_store.IN_FORCE), lambda: source, self._source_folder,
                      lambda: kept(overlay_store.CANDIDATE)):
            try:
                got = where()
                if got:
                    self._load_overlay(got, run_code=False, in_force=True)
                    return got, (f"{why}, so its code is not run: a policy owner reviews the overlay and another upgrades "
                                 "to it (nova overlay review <folder> / nova overlay upgrade)")
            except Exception:  # noqa: BLE001 - the next place is tried
                continue
        raise SetupError(f"{why}, and there is no folder here to read the organization from: name one with `nova overlay "
                         "review <folder>`")

    def _organization_opened(self, keep: bool = True, source: str | None = None) -> None:
        """The organization as the database says it is in force: its overlay, its modules and its connectors, each run only as the
        track says it was put there. What a hub opens with, and the one way a running one takes up another version: at the end of an
        upgrade's own change (``_upgrade_pack_in``) and when another process made one (``sync_modules``), so what runs then is
        what would after a restart. A module this process runs already, from the same event, is not run a second time (what it
        keeps in memory, such as who edits which file, goes on)."""
        before, ran, stopped = self.pack, self._module_seq, self.module_problems
        # as they are when it starts to read them: a change another process makes meanwhile is picked up after
        mark, seqs = self._modules_mark(), {mid: self._module_event_seq(mid) for mid in self.installed_modules()}
        self._aliases, self._places = None, self._modules_at()
        self.module_problems, self.connector_problems, self.pack_problem, self.pack_warnings = {}, {}, None, []
        try:
            name, problem = self._open_overlay(keep, source)
            self.pack = p = self._load_open_pack(name, problem, source) if name else None
            if p:
                if self._pack_in_force() is not None:  # a module the pack names but nobody installed is not used
                    for m in [m for m in p.modules if m.id not in seqs]:
                        p.modules.remove(m)
                        self.module_problems[m.id] = "the organization pack names it, but it was never installed"
                same = isinstance(before, packmod.Pack) and before.left_out == p.left_out
                runs = {m.id: m for m in before.modules if m.id not in stopped and ran.get(m.id) == seqs.get(m.id)} if same else {}
                for mid in seqs:  # in the order they were installed
                    self._load_one_module(mid, runs.get(mid))
                say_new_names(p)   # (of a type that a module the overlay does not name handed over, too)
                p.access = self.access_in_force(p.access)   # the lists changed here are the lists
                self._load_installed_connectors()
                self._note_meanings()
                self._asks_the_hub(p)
        finally:
            self._places = None
        self._module_seq, self._modules_seen = seqs, mark

    def _load_open_pack(self, name: str, problem: str | None, source: str | None) -> packmod.Pack:
        """``_load_organization_pack`` as the hub opens. A kept copy that no longer loads (code newer than it) does not
        stop Nova: it opens on definitions with the code not run, so the overlay can be reviewed and upgraded. The same goes
        for the kept copy of a module it names that this Nova no longer reads: the module that came with Nova is read in its
        place, and is not run unless it is the one in force (``_load_one_module``)."""
        try:
            return self._load_organization_pack(name, problem)
        except Exception as exc:  # noqa: BLE001
            if bad := [mid for mid, where in (self._places or {}).items() if not self._module_reads(where)]:
                self._places = {mid: where for mid, where in self._places.items() if mid not in bad}
                return self._load_open_pack(name, problem, source)
            if self._files_named() is None:
                raise
            name, problem = self._overlay_fallback(
                f"the copy of the overlay kept in the database does not load ({exc})", source)
            return self._load_organization_pack(name, problem)

    def _adopt_overlay(self) -> None:
        """A database set up before the overlay's files were kept: when its folder is found and is what was put into
        force, keep a copy of it and say so on the track (``organization.files_kept``). Anything else is left as it was."""
        trusted = self._pack_in_force()
        if not trusted:
            return

        def in_force(p):
            return self._digest_ok(trusted.get("digest"), p) and \
                trusted.get("pack_py_sha256") in (None, p.module_sha256)
        try:
            source = self._load_overlay(self._pack_path(), run_code=False, in_force=True)
            if not in_force(source):
                return
            folder, files = overlay_store.read_folder(source.dir)
            kept = self._load_staged(self._unpack(folder, files), run_code=False, in_force=True)
            if not in_force(kept):  # it changed as it was read
                return
        except overlay_store.Refused as exc:
            self.overlay_not_kept = str(exc)
            return
        except (ValueError, OSError):
            return  # loading the folder says what is wrong

        def work():
            if self._files_named() is not None:  # another process did it first
                return
            digest = overlay_store.keep(self.db, folder, files, kept.version, "hub")
            self.db.set_setting(overlay_store.IN_FORCE, digest)
            self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.files_kept",
                              f"organization:{kept.organization.get('id', kept.id)}",
                              data={"pack": kept.id, "version": kept.version, "files": digest, "folder": folder})
        self.db.atomic(work)

    def _kept_in_force(self) -> tuple[str, list] | None:
        """``(folder, files)`` of the copy put into force, only when it is the one the track names."""
        named = self._files_named()
        if named is None:
            return None
        try:
            folder, files = overlay_store.contents(overlay_store.find(self.db, self.db.get_setting(overlay_store.IN_FORCE)))
        except overlay_store.Refused:
            return None
        if overlay_store.digest_of(files) != named["files"] or folder != named.get("folder"):
            return None
        return folder, files

    def _source_folder(self) -> str | None:
        """The folder the overlay came from, when it holds one now; for a database with no kept copy, where it is found."""
        stored = self._pack_path() if self._files_named() is None else self.db.get_setting("pack")
        if not isinstance(stored, str) or not stored or stored.startswith(overlay_store.KEPT):
            return None
        return stored if definitions.has_unit_file(Path(stored), "pack") else None

    def _overlay_folder_name(self) -> str | None:
        """The name the organization's overlay folder has and keeps: its default id, and the prefix of its scripts' ids."""
        named = self._files_named()
        if named is not None:
            return named.get("folder")
        stored = self.db.get_setting("pack")
        return Path(stored).name if isinstance(stored, str) and stored else None

    def _target(self, folder: str, files: list, origin: str, source: str | None = None,
                in_force: bool = False) -> OverlayTarget:
        # an overlay keeps its folder's name, whatever folder a new version is read from: it is the organization's default
        # id and the prefix of its scripts' ids
        folder = self._overlay_folder_name() or folder
        where = self._unpack(folder, files)
        try:
            pack = self._load_staged(where, run_code=False, in_force=in_force)
        except (FileNotFoundError, ValueError) as exc:
            if waits := self._named_and_waiting(where):
                raise Invalid(f"{exc}: the overlay builds on {', '.join(waits)}, which is not installed here, and a package of "
                              f"it waits: review and install it first, then the overlay") from None
            if absent := self._named_and_absent(where):
                raise Invalid(f"the overlay builds on {', '.join(absent)}, which is not installed here and did not come with this "
                              f"Nova: add its module file first (the Modules page, or nova module add), and install it") from None
            if isinstance(exc, FileNotFoundError):
                raise
            # it is read on the modules in force: it may name what only a newer one brings
            newer = [mid for mid in self.installed_modules() if (self.module_other_version(mid) or {}).get("waits")]
            if not newer:
                raise
            raise Invalid(f"{exc} (it is read on the modules in force, and a newer version of {', '.join(newer)} waits: if it "
                          f"is written for that, upgrade the module first)") from None
        return OverlayTarget(folder, files, pack, origin, source)

    def _named_and_waiting(self, overlay: Path) -> list[str]:
        """The modules an overlay names that are not installed here and wait as a package."""
        try:
            named = packmod.modules_named(overlay)
        except Exception:  # noqa: BLE001 - loading the overlay says what is wrong with it
            return []
        return [mid for mid in named if mid not in self.installed_modules() and self.waiting_package(mid)]

    def _named_and_absent(self, overlay: Path) -> list[str]:
        """The modules an overlay names that are neither installed here nor came with this Nova."""
        try:
            named = packmod.modules_named(overlay)
        except Exception:  # noqa: BLE001 - loading the overlay says what is wrong with it
            return []
        return [mid for mid in named if mid not in self.installed_modules() and self._module_on_disk(mid) is None]

    def overlay_for_review(self, source: str | None = None, *, in_force: bool = False) -> OverlayTarget:
        """What a review looks at: ``source`` (a folder, or an overlay's name), else the folder the overlay came from when
        it differs from the copy in force, else the copy in force itself (Nova's base organization, which its digest also
        covers, may have changed under it)."""
        kept = self._kept_in_force()
        try:
            if source:
                try:
                    where = packmod.find(source)
                except (FileNotFoundError, ValueError) as exc:
                    raise Invalid(str(exc)) from None
                folder, files = overlay_store.read_folder(where)
                return self._target(folder, files, "given", str(where), in_force)
            where = self._source_folder()
            if where:
                where = str(Path(where).resolve())
                folder, files = overlay_store.read_folder(where)
                if kept is None or files != kept[1]:
                    return self._target(folder, files, "source", where, in_force)
        except overlay_store.Refused as exc:
            raise Invalid(str(exc)) from None
        if kept:
            return self._target(*kept, "copy", None, in_force)
        stored = self._pack_path()
        if self._files_named() is None and stored:
            self._load_overlay(stored, run_code=False)  # says what is missing
        raise Invalid("there is no overlay here to review: name its folder (nova overlay review <folder>)")

    def overlay_to_review(self, *, in_force: bool = False) -> OverlayTarget:
        """What an upgrade puts into force, and what status speaks of: the files last reviewed and waiting, else what a
        review would look at (``overlay_for_review``)."""
        digest = self.db.get_setting(overlay_store.CANDIDATE)
        if not digest:
            return self.overlay_for_review(in_force=in_force)
        try:
            doc = overlay_store.find(self.db, digest)
            folder, files = overlay_store.contents(doc)
        except overlay_store.Refused as exc:
            raise Invalid(f"the reviewed files waiting here do not read ({exc}): review the overlay again") from None
        if overlay_store.digest_of(files) != digest:
            raise Invalid("the reviewed files waiting here are not those that were reviewed: review the overlay again")
        source = doc.get("source")
        return self._target(folder, files, "candidate", source if isinstance(source, str) else None, in_force)

    def overlay_state(self) -> dict:
        """For ``nova overlay status``: the copy in force, the folder it came from and whether that differs from it, and
        reviewed files waiting."""
        kept = self._kept_in_force()
        named = self._files_named()
        stored = self.db.get_setting("pack")
        recorded = stored if isinstance(stored, str) and not stored.startswith(overlay_store.KEPT) else None
        out = {"kept": overlay_store.digest_of(kept[1]) if kept else None, "named": (named or {}).get("files"),
               "source": recorded, "source_exists": False, "differs": False, "changed": [], "why": "",
               "candidate": self.db.get_setting(overlay_store.CANDIDATE), "not_kept": self.overlay_not_kept}
        where = self._source_folder()
        if not where or kept is None:
            out["source_exists"] = bool(where)
            return out
        out["source_exists"] = True
        try:
            folder, files = overlay_store.read_folder(where)
            out["differs"] = files != kept[1]
            if out["differs"]:
                cfg, theirs = self.db.get_setting("pack_config") or {}, \
                    self._pack_config(self._load_overlay(where, run_code=False, in_force=True))
                out["changed"] = sorted(k for k in self.PACK_CONFIG if k in cfg and cfg[k] != theirs[k])
        except (ValueError, OSError) as exc:
            out["differs"], out["why"] = True, str(exc)
        return out

    def export_overlay(self, dest: Path) -> dict:
        """Write the copy of the overlay in force into ``dest``, a new or empty folder with the overlay's folder name:
        ``nova init --overlay <dest>`` installs it, with the same digest. The files are as they were reviewed: what the
        organization changed in the web since is not in them."""
        kept = self._kept_in_force()
        if kept is None:
            raise Invalid("no copy of the overlay that was put into force is kept here: there is nothing to export")
        folder, files = kept
        if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
            raise Invalid(f"{dest} is there already and is not an empty folder: export into a new one")
        dest = dest.resolve()
        if dest.name != folder:
            raise Invalid(f"name the folder {folder}: an overlay's folder name is its id and the prefix of its scripts' "
                          f"ids (export into .../{folder})")
        overlay_store.write(dest, files)
        return {"folder": folder, "files": overlay_store.digest_of(files), "count": len(files)}

    # ------------------------------------------------------------------ the modules' files, kept in the database
    # ``nova/module_store.py``, as the overlay's are. The signed install and upgrade of a module name the files digest of the
    # copy put into force (and ``module.files_kept`` for a database that had none); the hub runs that copy, unpacked under its
    # state directory, and no other. A version that comes with Nova, or that a policy owner adds as a signed package, is only
    # offered (``offered_module``): the one in force goes on running until a policy owner reviewed the other and another put it
    # in force.
    def _module_files_named(self, mid: str) -> str | None:
        """The files digest the newest event that puts a module into force names; None for one no copy was kept of, or
        that was removed."""
        rows = self.track.trusted({"action": {"$in": [*self.MODULE_EVENTS, "module.files_kept"]}, "subject": f"module:{mid}"},
                                  sort=[("seq", DESC)], limit=1)
        return (rows[0]["data"].get("files") or None) if rows and rows[0]["action"] != "module.removed" else None

    def _module_copy(self, mid: str) -> tuple[Path | None, str | None]:
        """``(the folder the copy of a module in force is unpacked in, what is wrong with the copy)``: the folder only when
        the copy is the one the track names. ``(None, None)``: the track names none."""
        named = self._module_files_named(mid)
        if named is None:
            return None, None
        try:
            return self._unpack(mid, module_store.contents(self.db, mid, named), module_store), None
        except (module_store.Refused, OSError) as exc:
            return None, f"the copy of the {mid} module kept in the database does not read ({exc})"

    def _modules_at(self) -> dict[str, Path]:
        """Where the modules in force are read from: the kept copy of each installed one that has a good one, unpacked."""
        return {mid: where for mid in self.installed_modules() if (where := self._module_copy(mid)[0]) is not None}

    @staticmethod
    def _module_reads(where: Path) -> bool:
        try:
            packmod.load_module(str(where), run_code=False)
        except Exception:  # noqa: BLE001 - loading it says what is wrong
            return False
        return True

    def _module_on_disk(self, mid: str) -> Path | None:
        """The folder of the module of that name that came with this Nova (``packmod.module_folder``): a name, never a path."""
        return packmod.module_folder(mid) if wfmod.ID.fullmatch(mid or "") else None

    def _adopt_module(self, mid: str) -> Path | None:
        """Keep a copy of an installed module from the files that came with Nova, where they are what was put into force: for
        a database set up before modules were kept, or one whose copy was lost or damaged. Says so on the track
        (``module.files_kept``) unless it names these files already. Returns the folder it is unpacked in; None where
        nothing is kept (a command that only reads keeps nothing), and the module is left as it was."""
        if not self._keeps or self.db.in_transaction():
            return None
        newest, before, source = self._module_newest(mid), self._module_files_named(mid), self._module_on_disk(mid)
        if newest is None or newest["action"] == "module.removed":
            return None
        force = newest["data"]

        def in_force(where):
            m = packmod.load_module(str(where), run_code=False)
            return m if self._digest_ok(force.get("digest"), m) and \
                force.get("pack_py_sha256", "") == m.module_sha256 else None
        try:
            if source is None or not in_force(source):
                return None
            files = module_store.read_folder(source, mid)
            m = in_force(self._unpack(mid, files, module_store))
            if m is None:  # it changed as it was read
                return None
        except module_store.Refused as exc:
            self.modules_not_kept[mid] = str(exc)
            return None
        except (ValueError, OSError):
            return None  # loading the files says what is wrong

        def work():
            if (self._module_newest(mid)["seq"], self._module_files_named(mid)) != (newest["seq"], before):
                return  # another process did it first, or changed the module
            digest = module_store.keep(self.db, mid, files, m.version, "hub")
            if digest != before:
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "module.files_kept", f"module:{mid}",
                                  data={"module": mid, "version": m.version, "files": digest})
        self.db.atomic(work)
        return self._module_copy(mid)[0]

    def _keep_module(self, mid: str, files: list, version: str, by: str, package: dict | None = None) -> dict:
        """Inside the transaction that puts these files of a module into force, before its event: keep them. Returns what the
        event says of them: their digest (``files``) and, of files that came in a package, who signed it (``publisher``) and
        its sha256 (``package``). ``package``: the one they were read from, in this same transaction (``upgrades.one_step``)."""
        digest = module_store.keep(self.db, mid, files, version, by)
        signed = package or (self._module_in_force(mid) if digest == self._module_files_named(mid) else {})
        return {"files": digest, **{k: signed[k] for k in ("publisher", "package") if k in signed}}

    def _prune_module(self, mid: str) -> None:
        """Drop every copy of a module but the one in force, the one before it and the package that waits, as the track names
        them: in the transaction of whatever changed that, after its event."""
        keeping = set()
        for ev in self.track.trusted({"action": {"$in": [*self.MODULE_EVENTS, "module.files_kept"]}, "subject": f"module:{mid}"},
                                     sort=[("seq", DESC)]):
            if ev["action"] == "module.removed" or len(keeping) == 2:
                break
            keeping |= {ev["data"].get("files")} - {None}
        if waiting := self.waiting_package(mid):
            keeping.add(waiting["files"])
        module_store.prune(self.db, mid, keeping)

    # A module's package (``nova/module_package.py``): a policy owner adds it, and it waits, kept beside the copy in force, until
    # it is put in force as a version that came with Nova is, or dropped. Only the signed track says that one waits.
    def waiting_package(self, mid: str) -> dict | None:
        """What the track says of the package of a module that waits here: its ``version``, ``files`` (the files digest),
        ``publisher`` (``{"id", "name", "key"}``), ``package`` (its sha256), ``source`` (the commit, where it says one), and
        the ``seq``, ``by`` and ``at`` of the event. It is the newest one added that was neither dropped nor put into force
        since; None when there is none."""
        if not wfmod.ID.fullmatch(mid or ""):
            return None
        last = self.track.trusted({"action": {"$in": ["module.added", "module.dropped"]}, "subject": f"module:{mid}"},
                                  sort=[("seq", DESC)], limit=1)
        if not last or last[0]["action"] == "module.dropped":
            return None
        ev = last[0]
        if not self._says_a_package(ev["data"]):   # (a seed's track is written by whoever made the seed)
            return None
        if self.track.trusted({"action": {"$in": ["module.installed", "module.upgraded"]}, "subject": f"module:{mid}",
                               "seq": {"$gt": ev["seq"]}, "data.files": ev["data"]["files"]}, limit=1):
            return None
        return {**ev["data"], "seq": ev["seq"], "by": ev["actor"], "at": ev["at"]}

    @staticmethod
    def _says_a_package(data) -> bool:
        """Whether an event says all of the package a module came in (``add_module_package``), each part as it is written."""
        by = data.get("publisher") if isinstance(data, dict) else None
        return isinstance(by, dict) and all(isinstance(x, str) and x for x in (
            data.get("version"), data.get("files"), data.get("package"), by.get("id"), by.get("name"), by.get("key")))

    def packages_waiting(self) -> list[str]:
        """The ids of the modules a package waits for."""
        added = self.db.events.distinct("subject", {"action": "module.added"})
        return sorted(mid for s in added if self.waiting_package(mid := s.partition(":")[2]))

    def package_offered(self, mid: str) -> tuple[OfferedModule | None, str | None]:
        """``(the package of a module that waits, ready to be read, what is wrong with it)``; ``(None, None)``: none waits. Its
        signature is checked again each time: a key this Nova no longer trusts stops what waits."""
        waiting = self.waiting_package(mid)
        if waiting is None:
            return None, None
        try:
            doc = module_store.find(self.db, mid, waiting["files"])
            files = module_store.files_of(doc, mid, waiting["files"])
            module_package.read_kept(doc.get("package"), files)
            where = self._unpack(mid, files, module_store)
            m = packmod.load_module(str(where), run_code=False)
            check_still_runs(f"the module {mid}", m.organization.get("requires_core"))
            return OfferedModule(mid, where, m.version, "package", files, waiting), None
        except (ValueError, OSError) as exc:   # (its copy is gone or damaged, or this Nova, changed since, does not take it)
            return None, str(exc)

    @staticmethod
    def _of_kind(kind: str) -> dict:
        """What an event says of a connector besides its id; a module's says nothing."""
        return {"kind": kind} if kind == "connector" else {}

    def part_kind(self, mid: str) -> str:
        """Whether what is installed, waits or was removed under ``mid`` is a ``"module"`` or a ``"connector"``."""
        for part in [*(self.pack.modules if self.pack else []), *(self.pack.connectors if self.pack else [])]:
            if part.id == mid:
                return part.kind
        last = self.db.events.find_one({"subject": f"module:{mid}", "action": {"$in": [
            *self.MODULE_EVENTS, "module.added", "module.files_kept"]}}, sort=[("seq", DESC)])
        if last is None and mid in (self.db.get_setting("connectors") or []):
            return "connector"
        if last is None and mid in connectors.shipped():
            return "connector"
        return ((last or {}).get("data") or {}).get("kind") or "module"

    def _module_id_taken(self, mid: str) -> str | None:
        """Why a module may not go by this id here, or None: a connector's is one, and the overlay's own begins its scripts'."""
        if mid in {c.id for c in self.pack.connectors} | {*self.connector_problems, *(self.db.get_setting("connectors") or [])}:
            return f"{mid} is the id of a connector here, and a module is not a connector: it cannot be put in under that id"
        if mid in (self._overlay_folder_name(), self.organization.get("id")):
            return f"{mid} is the id of the organization's own overlay: a module cannot be put in under that id"
        return None

    def add_module_package(self, actor: dict, data: bytes) -> dict:
        """A policy owner adds a module as a signed file (``module_package.read``: a trusted publisher's, for this Nova). It is
        kept and waits, in place of one that waited: nothing of it runs until it is reviewed and put in force as any version
        is. The files that are in force are taken only where the copy kept of them is lost (``restored``): they were
        reviewed, and run again at once."""
        if actor.get("kind") != "person":
            raise Denied("a module's package is added by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "add modules")
        try:
            package = module_package.read(data)
        except module_package.Refused as exc:
            raise Invalid(str(exc)) from None
        mid, by = package.folder, package.publisher
        try:  # its files, as a version that came with Nova is read before it is offered; none of its code runs
            with tempfile.TemporaryDirectory(prefix="nova-module-") as tmp:
                overlay_store.write(Path(tmp) / mid, package.files, of=module_package.MODULE)
                m = packmod.load_module(str(Path(tmp) / mid), run_code=False)
                check_still_runs(f"the {m.kind} {mid}", m.organization.get("requires_core"))
        except (ValueError, SyntaxError) as exc:
            kind = "connector" if any(path == module_package.CONNECTOR for path, _ in package.files) else "module"
            raise Invalid(f"the {mid} {kind} in the package does not read, so it is not taken: {exc}") from None
        said = {"module": mid, **self._of_kind(m.kind), "version": m.version, "files": package.digest,
                "publisher": {"id": by.id, "name": by.name, "key": by.key}, "package": package.sha256,
                **({"source": package.manifest["source"]} if "source" in package.manifest else {})}

        def work():
            restores = self._check_package(mid, m, package.digest)
            self.track.append(actor, "module.files_kept" if restores else "module.added", f"module:{mid}", data=said)
            module_store.keep(self.db, mid, package.files, m.version, actor["id"],
                              {"manifest": package.manifest_bytes, "signature": package.signature_bytes, "sha256": package.sha256})
            self._prune_module(mid)
            if restores:
                self._modules_changed(here=False)   # (``sync_modules``, below, opens it here)
            else:
                self._settle_approval(f"module:{mid}")   # who was told of the version reviewed before: it is not what waits now
                self._keep_module_records((mid,))
            return restores
        restored = self.db.atomic(work)
        self.sync_modules()
        return {**said, "restored": restored}

    def _check_package(self, mid: str, m: packmod.Pack, digest: str) -> bool:
        """Within the transaction that adds a package: refuse, in words, one there is nothing to do with here. True when it holds
        what is in force and the copy kept of that is lost."""
        if why := self._module_id_taken(mid):
            raise Invalid(why)
        here = mid in self.installed_modules()
        if (where := self._module_on_disk(mid)) is not None and packmod.unit_kind(where) != m.kind:
            raise Invalid(f"{mid} is the id of a {packmod.unit_kind(where)} Nova comes with, and a {m.kind} cannot be put in "
                          f"under that id")
        if (here or self.waiting_package(mid)) and self.part_kind(mid) != m.kind:
            raise Invalid(f"{mid} is a {self.part_kind(mid)} here, and the package holds a {m.kind}: it cannot take its place")
        if here and self._module_copy(mid)[0] is None:
            force = self._module_in_force(mid)
            if self._digest_ok(force.get("digest"), m) and force.get("pack_py_sha256", "") == m.module_sha256:
                return True
        if here and digest == self._module_files_named(mid):
            raise Invalid(f"version {m.version} of the {mid} module is in force already, with these very files: there is nothing "
                          f"to add")
        if here and str(m.version) == str(self.module_version(mid)):
            raise Invalid(f"version {m.version} of the {mid} module is in force already, and the package holds "
                          f"other files under the same version: ask whoever made it to give it a new one")
        package, _ = self.package_offered(mid)
        if package is not None and digest == package.package["files"]:
            raise Invalid(f"this package of the {mid} module waits here already, added by "
                          f"{self.member_name_of(package.package['by'])}: review it on its page under Modules")
        return False

    def drop_module_package(self, actor: dict, name: str) -> dict:
        """A policy owner takes back the package of a module that waits: what came with Nova is offered again, if anything."""
        if actor.get("kind") != "person":
            raise Denied("a module's package is dropped by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "drop a module's package")

        def work():
            waiting = self.waiting_package(name)
            if waiting is None:
                raise Invalid(f"no package of the module {name} waits here")
            said = {k: waiting[k] for k in ("module", "kind", "version", "files", "publisher", "package") if k in waiting}
            self.track.append(actor, "module.dropped", f"module:{name}", data=said)
            self._settle_approval(f"module:{name}")
            self._prune_module(name)
            self._keep_module_records((name,))
            return said
        return self.db.atomic(work)

    def _differs_from_force(self, mid: str, where: Path) -> bool:
        """Whether the files of a module in ``where`` are other than the copy in force (a remark counts); for a module no
        copy is kept of, other than what was put into force."""
        named = self._module_files_named(mid)
        if named is None:
            return not self._digest_ok(self._module_digest(mid), packmod.load_module(str(where), run_code=False))
        try:
            return module_store.digest_of(module_store.read_folder(where, mid)) != named
        except module_store.Refused:  # not files Nova keeps, so not the ones it keeps
            return True

    def shipped_module(self, mid: str) -> OfferedModule | None:
        """The version of a module that came with this Nova, or None. A ``ValueError`` when its module.json does not read."""
        where = self._module_on_disk(mid)
        return OfferedModule(mid, where, packmod.module_version_in(where)) if where else None

    def offered_module(self, mid: str) -> OfferedModule | None:
        """The version of a module there is to put in force. A package that waits (``waiting_package``) comes before what came
        with this Nova. Else, for a module that is not installed, the one that came with this Nova; for an installed one,
        that one when it differs from the copy in force and is not older, or, whatever it is, when the one in force does not
        run. None when there is nothing to put in force. The one place that says so: a plan, a review, an install and an
        upgrade read what this names (``_module_look``)."""
        package, _ = self.package_offered(mid)
        return package if package is not None else self._offered_shipped(mid)

    def _offered_shipped(self, mid: str) -> OfferedModule | None:
        """``offered_module`` of a module no package waits for."""
        shipped = self.shipped_module(mid)
        if shipped is None or mid not in self.installed_modules() or \
                self.module_status(mid, sync=False)["state"] != "running":
            return shipped
        if packmod.version_key(shipped.version) < packmod.version_key(self.module_version(mid)):
            return None
        return shipped if self._differs_from_force(mid, shipped.folder) else None

    def _module_look(self, mid: str) -> OfferedModule:
        """What a plan, a review or an upgrade of a module looks at: the version offered, else the one in force (what the
        organization declined of it is proposed again by upgrading to it again)."""
        try:
            offered = self.offered_module(mid)
        except ValueError:
            if mid not in self.installed_modules() or self.module_status(mid, sync=False)["state"] != "running":
                raise
            offered = None  # what came with Nova does not read; the one in force runs
        if offered is not None:
            return offered
        if mid in self.installed_modules():
            where = self._module_copy(mid)[0] or self._module_on_disk(mid)
            if where is not None:
                return OfferedModule(mid, where, packmod.module_version_in(where), "copy")
        raise FileNotFoundError(f"no module at {mid}")

    def module_looked_at(self, mid: str) -> packmod.Pack:
        """What ``_module_look`` names, read (what the organization leaves out is left out) and not run."""
        return packmod.load_module(str(self._module_look(mid).folder), run_code=False,
                                   leave_out=self.pack.left_out if self.pack else None)

    def _module_target(self, mid: str) -> tuple[OfferedModule, packmod.Pack]:
        """``(what _module_look names, with its files, the module read from them and not run)``, for an install or an upgrade: one
        snapshot, unpacked and read from there, so what was reviewed, what runs and what is kept are the same bytes."""
        look = self._module_look(mid)
        if look.files is None:   # (a package's were read from the database)
            look.files = module_store.read_folder(look.folder, mid)
        where = self._unpack(mid, look.files, module_store)
        return look, packmod.load_module(str(where), run_code=False, leave_out=self.pack.left_out if self.pack else None)

    @staticmethod
    def _check_seen(m: packmod.Pack, seen: str) -> None:
        """What a page showed (``seen``: its digest) is what is signed for: another may have been added since."""
        if seen and seen != m.digest:
            raise Invalid(f"what waits for the {m.id} module changed since you opened the page: it is version {m.version} now. "
                          f"Read it before you sign")

    def modules_here(self) -> list[str]:
        """The ids of the modules there is something to say of: those that came with this Nova, those installed, and those a
        package waits for."""
        disk = {d.name for d in packmod.MODULES_DIR.iterdir() if definitions.has_unit_file(d, "module")} \
            if packmod.MODULES_DIR.is_dir() else set()
        return sorted(disk | set(packmod.base_requires()) | set(self.installed_modules()) | set(self.packages_waiting()))

    def module_as_in_force(self, mid: str) -> packmod.Pack | None:
        """An installed module as it is in force, read in full (nothing the organization leaves out is left out) and not run:
        its kept copy, else the files that came with Nova when they are what was put into force. None when neither reads."""
        where = self._module_copy(mid)[0]
        try:
            if where is not None:
                return packmod.load_module(str(where), run_code=False)
            where = self._module_on_disk(mid)
            m = packmod.load_module(str(where), run_code=False) if where else None
        except (FileNotFoundError, ValueError):
            return None
        return m if m is not None and self._digest_ok(self._module_digest(mid), m) else None

    def module_read(self, mid: str) -> packmod.Pack:
        """A module, read in full and not run: an installed one as it is in force, else as it came with this Nova; one that is
        not installed as it is offered. Raises when none of them is here or reads."""
        if mid not in self.installed_modules():
            offered = self.offered_module(mid)
            m, where = None, offered.folder if offered is not None else None
        else:
            m, where = self.module_as_in_force(mid), self._module_on_disk(mid)
        if m is None and where is None:
            raise FileNotFoundError(f"no module at {mid}")
        return m or packmod.load_module(str(where), run_code=False)

    def module_other_version(self, mid: str) -> dict | None:
        """What there is to say of a module besides the version in force: the package that waits (of one that is not installed
        too), else what came with this Nova, when it is not that one. ``{"version", "waits", "older", "words"}``, ``waits``
        when it is there to put in force, ``older`` when that would be a step back; None when there is nothing."""
        installed = mid in self.installed_modules()
        have, running = self.module_version(mid) if installed else None, self.module_status(mid, sync=False)["state"] == "running"
        goes_on = f"; version {have}, in force, goes on running until then" if running else ""
        package, wrong = self.package_offered(mid)
        if package is not None:
            return self._package_words(package, have, goes_on)
        other = self._shipped_words(mid, have, running, goes_on) if installed else None
        if wrong is None:
            return other
        lost = f"{self._added_words(self.waiting_package(mid))}, is not offered, for {wrong}: drop it, or add the package again"
        return {"version": None, "waits": False, **(other or {}), "words": "; ".join([lost, *([other["words"]] if other else [])])}

    def _shipped_words(self, mid: str, have: str | None, running: bool, goes_on: str) -> dict | None:
        """``module_other_version`` of an installed module no package waits for: what came with this Nova."""
        try:
            shipped = self.shipped_module(mid)
            if shipped is None:
                return {"version": None, "waits": False,
                        "words": "this Nova does not come with it"
                                 + (": the copy the organization keeps runs" if running else "")}
            offered = self._offered_shipped(mid)
            if offered is None:
                return None if packmod.version_key(shipped.version) >= packmod.version_key(have) else {
                    "version": shipped.version, "waits": False,
                    "words": f"this Nova came with version {shipped.version}, older than the one in force, so it is not offered"}
            m = packmod.load_module(str(offered.folder), run_code=False)
        except (FileNotFoundError, ValueError) as exc:
            return {"version": None, "waits": False, "words": f"the version that came with this Nova is not offered: {exc}"}
        if self._digest_ok(self._module_digest(mid), m):
            return None  # it says what is in force: nothing to review
        what = (f"version {offered.version} came with this Nova" if str(offered.version) != str(have) else
                f"other files of version {offered.version} came with this Nova")
        return {"version": offered.version, "waits": True,
                "words": f"{what} and wait{'s' if str(offered.version) != str(have) else ''} "
                         + ("to be put in force" if self.module_code_reviewers(mid, m) else "for review") + goes_on}

    def _added_words(self, package: dict) -> str:
        return (f"version {package['version']}, added by {self.member_name_of(package['by'])}, "
                f"signed by {package['publisher']['name']}")

    def _package_words(self, offered: OfferedModule, have: str | None, goes_on: str) -> dict:
        """``module_other_version`` of a package that waits; ``have``: the version in force."""
        version, key = offered.version, packmod.version_key
        m = packmod.load_module(str(offered.folder), run_code=False)
        older = have is not None and key(version) < key(have)
        waits = "waits to be put in force" if self.module_code_reviewers(offered.id, m) else "waits for review"
        try:
            shipped = self.shipped_module(offered.id)
        except ValueError:
            shipped = None
        newer = f"; this Nova came with version {shipped.version}, offered once this one is dropped or in force" \
            if shipped is not None and key(shipped.version) > max(key(version), key(have or "0")) else ""
        return {"version": version, "waits": True, "older": older,
                "words": f"{self._added_words(offered.package)}, {'is older than the one in force and ' if older else ''}{waits}"
                         f"{goes_on}{newer}"}

    def modules_waiting(self) -> dict[str, str]:
        """In words, by module id, each version that is there to put in force: of an installed module, or added as a package."""
        return {mid: other["words"] for mid in dict.fromkeys([*self.installed_modules(), *self.packages_waiting()])
                if (other := self.module_other_version(mid)) and other["waits"]}

    NOVA_ITSELF = {"id": "nova", "name": "The Nova project"}   # who a version that came with Nova is by

    def module_other_publisher(self, mid: str) -> str | None:
        """In words, that the version offered is not by whoever made the one it would take the place of (in force, installed here
        before, or the one that came with Nova); None when it is, or there is none."""
        try:
            offered, force = self.offered_module(mid), self._module_in_force(mid)
        except ValueError:   # what came with this Nova does not read, so it is not offered
            return None
        if offered is None or not (force or offered.package and self._module_on_disk(mid)):
            return None
        new = offered.package["publisher"] if offered.package else self.NOVA_ITSELF
        old = force["publisher"] if self._says_a_package(force) else self.NOVA_ITSELF
        if new["id"] == old["id"]:
            return None
        which = f"version {force['version']}, {'in force' if mid in self.installed_modules() else 'installed here before'}," \
            if force else "the one that came with this Nova"
        made = {p["id"]: "Nova's own (nova)" if p["id"] == "nova" else f"signed by {p['name']} ({p['id']})" for p in (new, old)}
        return f"another publisher made this version: it is {made[new['id']]}, and {which} is {made[old['id']]}"

    def _pack_in_force(self) -> dict | None:
        """The organization pack as it was installed or last upgraded, from the signed track: digest and pack.py."""
        rows = self.track.trusted({"action": {"$in": with_older("organization.installed", "organization.upgraded")}},
                                  sort=[("seq", DESC)], limit=1)
        return rows[0]["data"] if rows else None

    def _load_organization_pack(self, name: str, problem: str | None = None) -> packmod.Pack:
        """The organization pack, as reviewed: its code runs only if it is the code put into force, and its settings
        (subject, calendar, events, labels, the organization's own) are the ones put into force, whatever the files say
        now. ``name`` is the unpacked copy kept in the database (or, for a database with none yet, the folder); files that
        are not those put into force wait for ``pack review`` and ``pack upgrade``, by two policy owners. ``problem``:
        the kept copy was already seen not to be the one put into force, so nothing of its code runs."""
        trusted = self._pack_in_force()
        copy = self._files_named() is not None
        load = (lambda **k: self._load_staged(Path(name), **k)) if copy else (lambda **k: self._load_overlay(name, **k))
        changed_here = self.left_out_local()  # what was changed in the browser of the overlay's own leave_out: read with it
        changed_here = changed_here if changed_here["add"] or changed_here["back"] else None
        if problem:  # not the files put into force: its definitions only
            p = load(run_code=False, in_force=True, leave_out_change=changed_here)
            self.pack_problem = problem
            trusted = trusted or {}
        elif trusted is None:  # installed (it is in the settings) with no sealed record of what: fail closed
            p = load(run_code=False, in_force=True, leave_out_change=changed_here)
            self.pack_problem = ("there is no signed record of the organization pack put into force, so its code is not "
                                 "run: a policy owner reviews it and another upgrades to it (pack review / pack upgrade)")
            trusted = {}
        else:
            try:
                p = load(expect_sha256=trusted.get("pack_py_sha256"), run_modules=False, in_force=True,
                         leave_out_change=changed_here)
            except ValueError as exc:
                p = load(run_code=False, in_force=True, leave_out_change=changed_here)  # its definitions only; its code is not run
                self.pack_problem = str(exc)
        cfg = self.db.get_setting("pack_config")
        if cfg is None:
            # Settings are pinned only from exactly the files that were signed into force; otherwise nothing is
            # pinned without a person (pack review / pack upgrade).
            if trusted and self._digest_ok(trusted.get("digest"), p) and not self.pack_problem:
                self.db.set_setting("pack_config", self._pack_config(p))
            elif not self.pack_problem:
                self.pack_problem = ("the organization pack's settings are not pinned and the files differ from those put "
                                     "into force: a policy owner reviews them and another upgrades")
        else:
            signed = bool(trusted) and self._digest_ok(trusted.get("digest"), p) and not self.pack_problem
            if not signed:  # files that differ from those put into force: what this hub pinned stays its own
                cfg = self._carry_pinned(cfg)
            new_keys = [k for k in self.PACK_CONFIG if k not in cfg]
            if new_keys:  # settings put under change control by a newer hub
                disk = self._pack_config(p)
                if signed:
                    pinned = {k: disk[k] for k in new_keys}  # exactly the files signed into force: as they are
                else:
                    # files that differ from those put into force (or no record of them): the new setting starts
                    # empty, and what the files say of it waits for review and upgrade like any other change
                    pinned = {k: type(disk[k])() if isinstance(disk[k], (dict, list)) else None for k in new_keys}
                    if "internet" in pinned:  # empty would free its web agents: they stay web agents, with no tool
                        pinned["internet"] = web_access.first_pin(disk["internet"])
                cfg = {**cfg, **pinned}
                self.db.set_setting("pack_config", cfg)
            changed = sorted(k for k in self.PACK_CONFIG if k in cfg and cfg[k] != self._pack_config(p)[k]
                             and not (k == "left_out" and changed_here))
            for k in self.PACK_CONFIG:
                if k in cfg:
                    setattr(p, k, cfg[k])
            if "left_out" in cfg:  # the overlay's own list, as the organization changed it here
                p.left_out = self.left_out_effective(cfg["left_out"])
            last = trusted.get("digest")
            if last and not self._digest_ok(last, p) and not self.pack_problem:
                self.pack_problem = (("the organization pack is not as it was put into force (Nova's base organization, "
                                      "which it stands on, changed)" if copy else
                                      "the organization pack changed on disk since it was put into force")
                                     + (f" ({', '.join(changed)})" if changed else "")
                                     + ": the change is not used until a policy owner reviews it and another "
                                       "upgrades to it (nova pack review / pack upgrade)")
        p.internet = self._internet_with_local(p.internet)  # the addresses a second policy owner added or took away
        self._no_tools_said(p)
        if self.pack_problem:
            last = self.db.events.find_one({"action": {"$in": with_older("organization.refused")}}, sort=[("seq", DESC)])
            if not last or last["data"].get("problem") != self.pack_problem:
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.refused",
                                  f"organization:{p.organization.get('id', p.id)}", data={"problem": self.pack_problem})
        return p

    def _no_tools_said(self, p: packmod.Pack) -> None:
        """An outside server in force that names no tool (a pack written for an earlier core) gives none. That is a
        warning for owners, not a problem: the pack is in force and runs, so the portal stays open and nothing reads
        as the pack's code not running. It is on the track once (``organization.warned``)."""
        self.pack_warnings = web_access.no_tools(p.internet)
        if self.pack_warnings:
            last = self.db.events.find_one({"action": {"$in": with_older("organization.warned")}}, sort=[("seq", DESC)])
            if not last or last["data"].get("warnings") != self.pack_warnings:
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.warned",
                                  f"organization:{p.organization.get('id', p.id)}", data={"warnings": self.pack_warnings})

    # ------------------------------------------------------------------ digests
    # A unit's digest (``nova/pack.py``) is taken over what its definitions say, so a change of remarks, layout or format
    # alone leaves it as it was. What was recorded before (a hash of every file's bytes) is still honoured: for files
    # that have not changed (``Pack.byte_digest``), and for files that were rewritten with the same meaning, by an
    # alias: ``{the older digest: the digest of what it covered}``, which the hub notes (``*.meaning_noted``) from the files
    # it is looking at while they still match the older digest, and which Nova ships for its own modules
    # (``nova/legacy_digests.json``).
    def _digest_aliases(self) -> dict[str, str]:
        if self._aliases is None:
            out = dict(packmod.legacy_digests())
            for r in self.track.trusted({"action": {"$regex": r"\.meaning_noted$"}}):
                d = r["data"] or {}
                if d.get("digest") and d.get("meaning_digest"):
                    out[d["digest"]] = d["meaning_digest"]
            self._aliases = out
        return self._aliases

    def _definitions_differ(self, p: packmod.Pack) -> bool:
        """Whether a unit on disk has a definition whose text is not the one in force (a new one, or one written otherwise:
        its remarks, its layout, its format): that is put in force even when its digest, the meaning, is the one reviewed."""
        for kind, did, src in self._module_definitions(p):
            row = self._active_row(kind, did)
            if row is None or row["source"] != src:
                return True
        return False

    def _digest_ok(self, recorded: str | None, p: packmod.Pack) -> bool:
        """Whether a digest the track recorded (an install, an upgrade) is the one these files have."""
        return packmod.digest_is(recorded or "", p.digest, p.byte_digest, self._digest_aliases())

    def _digests_of(self, p: packmod.Pack) -> list[str]:
        """Every digest a review of these files may have been recorded under: theirs, their bytes', and any older one that
        is known to have covered what they say."""
        aliases = self._digest_aliases()
        return sorted({p.digest, p.byte_digest, *(old for old, new in aliases.items() if new == p.digest)})

    def _same_digest(self, a: str | None, b: str | None) -> bool:
        aliases = self._digest_aliases()
        return bool(a) and bool(b) and aliases.get(a, a) == aliases.get(b, b)

    def _note_meanings(self) -> None:
        """For each unit in force whose files still are what its recorded digest covered, by bytes (or are the JSON that
        ``nova overlay convert`` made of them, and its sidecar rebuilds that digest), write down the digest
        of what they say, once: so the files may be rewritten with the same meaning (JSON for TOML, other remarks, another
        layout) and what was reviewed still counts. Nothing is trusted that was not read from the files here."""
        units = [("organization", self.pack, self._pack_in_force())] if isinstance(self.pack, packmod.Pack) else []
        units += [("module", m, self._module_in_force(m.id)) for m in (self.pack.modules if self.pack else [])]
        units += [("connector", c, self._connector_in_force(c.id)) for c in (self.pack.connectors if self.pack else [])]
        for kind, part, force in units:
            old = (force or {}).get("digest")
            if not old or old == part.digest or old in self._digest_aliases():
                continue
            if old != part.byte_digest and packmod.digest_before_convert(part.dir) != old:
                continue
            ident = part.organization.get("id", part.id) if kind == "organization" else part.id
            self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, f"{kind}.meaning_noted",
                              f"{kind}:{ident}", data={kind: ident, "digest": old, "meaning_digest": part.digest})
            self._aliases = None

    def pack_reviewers(self, p: packmod.Pack) -> list[str]:
        rows = self.track.trusted({"action": {"$in": with_older("organization.code_approved")},
                                   "data.digest": {"$in": self._digests_of(p)}})
        return sorted({r["actor"] for r in rows})

    def overlay_scripts_status(self) -> dict | None:
        """For ``nova overlay status``: the overlay's scripts/ as they would be reviewed (``overlay_to_review``) against
        the code in force (the files with their hashes, whether the scripts differ from those put into force, whether the
        organization's scripts run). None when the organization is no overlay with scripts, now or when it was put into
        force."""
        p = self.pack
        if not isinstance(p, packmod.Pack) or not p.base:
            return None
        try:
            look = self.overlay_to_review(in_force=True).pack
        except (ValueError, OSError, HubError):
            look = p
        force = (self._pack_in_force() or {}).get("pack_py_sha256")
        st = overlay_scripts.status(look.dir, force)
        if not st["files"] and not force:
            return None
        return {**st, "running": p.scripts is not None, "reviewed_by": self.pack_reviewers(look)}

    def review_pack(self, actor: dict, source: str | None = None, *, target: OverlayTarget | None = None) -> dict:
        """A policy owner signs that they reviewed the organization's overlay (its scripts and settings): ``source`` (a
        folder or an overlay's name), else what ``overlay_for_review`` finds. Files that would change something are kept
        in the database, waiting, and are what an upgrade puts into force. ``target``: that same look, already taken (to
        show it before signing)."""
        if actor.get("kind") != "person":
            raise Denied("the organization pack is reviewed by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "review the organization pack")
        target = target or self.overlay_for_review(source)
        p = target.pack
        data = {"pack": p.id, "version": p.version, "digest": p.digest, "pack_py_sha256": p.module_sha256,
                "files": target.digest, "folder": target.folder}
        named = self._files_named() or {}
        # the very files the track names as in force, and still what they were put into force as
        in_force = (target.digest, target.folder) == (named.get("files"), named.get("folder")) and \
            self._digest_ok((self._pack_in_force() or {}).get("digest"), p)
        if not in_force:
            self._check_shipped(p, self.overlay_records_refused(p)[0])
        with self.db:
            digest = overlay_store.keep(self.db, target.folder, target.files, p.version, actor["id"],
                                        None if in_force else target.source)
            if in_force:  # nothing to upgrade to; a copy that was lost or damaged is written back
                self.db.set_setting(overlay_store.IN_FORCE, digest)
                self.db.del_setting(overlay_store.CANDIDATE)
            else:  # these bytes wait to be upgraded to
                self.db.set_setting(overlay_store.CANDIDATE, digest)
            self.track.append(actor, "organization.code_approved", f"organization:{p.organization.get('id', p.id)}", data=data,
                              signed={**data, "meaning": f"I have reviewed the organization pack {p.id}, version "
                                                         f"{p.version}: its code and its settings"})
        return {**data, "origin": target.origin, "source": target.source}

    @upgrades.one_step
    def upgrade_pack(self, actor: dict, alone: str = "") -> dict:
        """Put the organization's overlay into force, as it was last reviewed (``overlay_to_review``): its scripts and its
        settings. Another policy owner must have reviewed exactly these files. Its record types, workflows and the rest come into force with it
        (``added``, ``changed`` in the result); one the organization changed itself stays, and the overlay's text of it is
        proposed (``proposed``), for a policy owner other than the one upgrading to approve (``nova/upgrades.py``)."""
        if actor.get("kind") != "person":
            raise Denied("the organization pack is upgraded by a person")
        self.require(actor, "policy_owner", "organization:main", "upgrade the organization pack")
        target = self.overlay_to_review()
        p = target.pack
        same = self._digest_ok((self._pack_in_force() or {}).get("digest"), p)
        kept = self._kept_in_force()
        # a database whose copy was lost or damaged takes these files back, though they say what is in force
        lost = kept is None and self._files_named() is not None
        if same and not lost and not self._definitions_differ(p):
            raise Invalid("the organization pack on disk is the one in force")
        # files that say what was reviewed (only remarks, layout or format differ) need no review: they change nothing that runs
        extra = {}
        if not same:
            extra = self._review_alone(actor, self.pack_reviewers(p), alone)
            if extra is None:
                raise Denied("the organization pack as it is on disk has not been reviewed by another policy owner")
        before = self.db.get_setting("pack_config") or {}
        cfg = self._pack_config(p)
        new_grants = {tuple(t) for t in self._grant_tuples(p)}
        # what access the organization's groups hold now, not what a pack object in memory (or on disk) says they should:
        # a list entry the reviewed pack no longer gives is taken away whatever put it there. A group the pack lists is
        # one of them too, whoever defines it: an overlay lists (and later drops) entries for its modules' schemes
        roles = {_group_set(r) for r in [EVERYONE, *(x["id"] for x in p.roles), *packmod.access_groups(p.access),
                                         *(x["id"] for x in (self.pack.roles if self.pack else [])),
                                         *packmod.access_groups(self.pack.access if self.pack else {})]}
        old_grants = {tuple(t) for t in self.authz.read() if t[2] in roles and self._is_grant_tuple(t)} \
            - self.views_open([_group_of(t[2]) for t in new_grants if t[:2] == ("organization:main", "policy_owner")])
        new_roles = [r for r in p.roles if not self.db.roles.exists({"_id": r["id"]})]
        new_classes = [d for d in p.data_classes if not self.db.data_classes.exists({"_id": d["id"]})]
        if old := packmod.too_old(p, {mid: v for mid in self.installed_modules() if (v := self.module_version(mid))}):
            raise Invalid(f"the organization pack {p.version} builds on {', '.join(old)}: upgrade "
                          f"{'it' if len(old) == 1 else 'them'} first, then the organization pack")
        behind = [m.id for m in p.modules if self.types_to_hand_over(m)]   # read by names that are not in force here yet
        if behind:
            raise Invalid(f"the {' and '.join(behind)} module{'s hand' if len(behind) > 1 else ' hands'} a record type over to another module "
                          f"and {'are' if len(behind) > 1 else 'is'} not in force here as Nova has it: upgrade that first, then the organization pack")
        handed = self._hand_over_ready(actor, p, alone)   # definitions of its own that a module has now (nova/handover.py)
        return self._upgrade_pack_in(actor, target, cfg, before, new_grants, old_grants, new_roles, new_classes, extra, handed)

    @upgrades.one_step
    def upgrade_overlay(self, actor: dict, alone: str = "") -> dict:
        """The organization's overlay as it was last reviewed (``upgrade_pack``) and the connectors it attaches as they are on
        disk (``install_connector``, ``upgrade_connector``), whichever of them are not in force yet: together, or none of them.
        A connector that needs a module which isn't installed is no part of it: it waits, as one the overlay only names.
        Returns ``{"overlay": what upgrade_pack says, or None, "connectors": [what each one's says], "waiting": {id: the
        modules it needs}}``."""
        target = self.overlay_to_review(in_force=True).pack
        named = {c.id for c in target.connectors}
        ahead = not self._digest_ok((self._pack_in_force() or {}).get("digest"), target)

        def changed() -> list[dict]:
            return [c for c in self.connector_status() if c["id"] in named and c["changed"] and c.get("digest") and not c.get("waiting")]
        with self._definitions_change():
            out = self.upgrade_pack(actor, alone) if ahead or not changed() else None
            rows = changed()
            waiting = {c["id"]: c["needs"] for c in rows if c.get("needs")}
            if out is None and len(waiting) == len(rows):
                raise Invalid(self.connectors_wait(waiting))
            moved = [(self.upgrade_connector if c.get("installed", True) else self.install_connector)(actor, c["id"], alone)
                     for c in rows if c["id"] not in waiting]
        return {"overlay": out, "connectors": moved, "waiting": waiting}

    @staticmethod
    def connectors_wait(waiting: dict[str, list[str]]) -> str:
        return "; ".join(f"the {cid} connector needs {', '.join(needs)}: install {'it' if len(needs) == 1 else 'them'} first"
                         for cid, needs in waiting.items())

    CODE_TABLES = ("actions", "providers", "standins", "guards", "checks", "gates", "writes", "outside", "unread")

    def _reviewed_code_tables(self, p: packmod.Pack) -> dict:
        """While a pack is upgraded, the definitions it brings are checked against what its reviewed code names (its
        actions, checks and the rest): a new workflow may use an action the code now in force does not have. The
        code is the bytes another policy owner reviewed (the digest was checked), loaded only to read its tables,
        for the length of the upgrade. Nothing where there is no code in force to check against. Code that does not load here is
        refused: it would not run."""
        if not isinstance(self.pack, packmod.Pack) or p.module_sha256 is None:
            return {}
        try:
            new = self._load_staged(p.dir, expect_sha256=p.module_sha256, run_modules=False)
        except Exception as exc:  # noqa: BLE001 - whatever an overlay's scripts raise
            raise Invalid(self._does_not_run(p, str(exc))) from exc
        return {k: getattr(new, k) for k in self.CODE_TABLES}

    def _upgrade_pack_in(self, actor, target: OverlayTarget, cfg, before, new_grants, old_grants, new_roles, new_classes,
                         alone: dict | None = None, handed: handover.HandOver | None = None) -> dict:
        p = target.pack
        code = self._reviewed_code_tables(p)
        shipped = self._texts_of(self.pack, handover.text_swap(handed.names) if handed is not None else str)
        with self._definitions_change():
            self._coming = p
            runs = {k: getattr(self.pack, k) for k in code}
            for k, v in code.items():
                setattr(self.pack, k, {**runs[k], **v})
            previous = self.db.get_setting(overlay_store.IN_FORCE)
            files = overlay_store.keep(self.db, target.folder, target.files, p.version, actor["id"])
            self.db.set_setting(overlay_store.IN_FORCE, files)
            self.db.del_setting(overlay_store.CANDIDATE)
            overlay_store.prune(self.db, {files, previous})
            if target.source:  # where the overlay came from
                self.db.set_setting("pack", target.source)
                if self.db.get_setting("overlay") is not None:
                    self.db.set_setting("overlay", target.source)
            self.db.set_setting("pack_config", cfg)
            self.left_out_settled(cfg["left_out"])  # what the new overlay says the same as a change made here: that change is done
            if isinstance(self.pack, packmod.Pack):
                # the definitions below are checked against the groups and data classes this pack brings, not the ones in
                # force before it (a new workflow may use a new data class)
                for k in self.PACK_CONFIG:
                    setattr(self.pack, k, cfg[k])
                self.pack.left_out = self.left_out_effective(cfg["left_out"])
                self.pack.internet = self._internet_with_local(self.pack.internet)
                self._defs_reset()
            if handed is not None:   # what it hands over takes its new names first: everything below says those
                self._hand_over_names(actor, handed, p)
                swap = handover.value_swap(handed.names)
                before, old_grants = swap(before), {tuple(swap(list(t))) for t in old_grants}
            # what the reviewed settings say about access takes effect now, not only on paper
            for r in new_roles:
                self.db.roles.insert({"_id": r["id"], "id": r["id"], "name": r["name"],
                                      "description": r.get("description", ""), "module": "",
                                      "people_only": 1 if r.get("people_only") else 0,
                                      "agents_only": 1 if r.get("agents_only") else 0, "made_by": None})
            for d in new_classes:
                self.db.data_classes.insert({"_id": d["id"], "id": d["id"], "name": d.get("name", d["id"]),
                                             "description": d.get("description", ""), "module": "", "made_by": None})
            self._sync_people_only(actor, p.roles)
            added = sorted(new_grants - old_grants)
            self._defs.pop(("exit takers",), None)
            if added:
                self.authz.write(added)
            removed = old_grants - new_grants
            others = {tuple(t) for x in self.installed_modules() for t in self._module_grants(x)}
            drop = sorted(t for t in removed if t not in others)
            if drop:
                self.authz.delete(drop)
                self._defs.pop(("exit takers",), None)
            for wid in sorted(set(((before.get("access") or {}).get("workflows") or {}))
                              | set(((cfg.get("access") or {}).get("workflows") or {}))):
                try:   # who may start a workflow is its own starters and the organization's Start list: written again
                    self._sync_starters(self.workflow(wid)[0])
                except NotFound:
                    pass
            # only a pack writes this setting (install, here): what a policy owner changes on the settings page is kept
            # apart (organization_local) and stays on top, so the table is replaced, and a key the pack dropped is dropped
            self.db.set_setting("organization", p.organization)
            root = self.track.append(actor, "organization.upgraded", f"organization:{p.organization.get('id', p.id)}",
                              data={"pack": p.id, "version": p.version, "digest": p.digest, "files": files,
                                    "folder": target.folder,
                                    "pack_py_sha256": p.module_sha256, "unread": web_access.unread_list(self.pack),
                                    "changed": sorted(k for k in cfg if before.get(k) != cfg[k]),
                                    "roles_added": [r["id"] for r in new_roles],
                                    "data_classes_added": [d["id"] for d in new_classes],
                                    "grants_added": [list(t) for t in added], "grants_revoked": [list(t) for t in drop],
                                    **(alone or {})},
                              signed={"pack": p.id, "version": p.version, "digest": p.digest,
                                      "meaning": (self._alone_meaning if alone else str)(
                                          f"I put the organization pack {p.id}, version {p.version}, into force")})
            self._pack_words_upgraded(actor, p, root)  # the overlay's own groups and schemes: their new words
            if handed is not None:
                self._hand_over_modules(actor, handed)
            # its types, workflows, views, skills and the rest come into force with it, what the organization changed itself excepted
            says, over = self._overlay_says(p, shipped)
            defs = self._new_version_in(actor, p, root, says, mid="", name=f"{upgrades.OVERLAY}{p.version}",
                                        new_note=f"Added with the organization pack {p.version}", replaces=over)
            retired = self._retire_left_out(actor, p, root)
            overlay_diff.propose_changes(self, actor, before, cfg)   # what the organization changed here stands; a diff asks
            self._defs_reset()
            self.retire_undefined_role_assignments(actor, f"the organization pack {p.version}")
            self._scopes_ready()
            reach = self.reach_sweep(actor, f"the organization pack {p.version} changed what groups reach")
            unread = web_access.unread_list(self.pack)
            self._runs_as_upgraded(p)
            self.keep_groups()
            for m, *_ in handed.install if handed is not None else []:
                self.keep_shipped(strict=m.id, cause=root)
        if handed is not None:
            defs["proposed"] = [*handed.proposed, *defs["proposed"]]
        return {"pack": p.id, "version": p.version, **defs,
                **({"handed_over": handed.said()} if handed is not None else {}), "retired": [f"{r['kind']} {r['id']}" for r in retired], "in_flight": [
                    r for r in retired if r["runs"] or r["records"]],
                "unread": unread, **reach}

    @classmethod
    def _texts_of(cls, p, word) -> dict[tuple[str, str], str]:
        """The text of each definition an overlay ships, ``word`` over it."""
        if not isinstance(p, packmod.Pack):
            return {}
        return {(kind, did): word(src) for kind, ids in (
            ("screen", p.screen_sources), ("type", p.type_sources), ("skill", p.skills), ("gate", p.gate_sources),
            ("block", p.block_sources), ("action", p.action_sources), ("workflow", p.workflow_sources), ("view", p.view_sources))
            for did in ids if (src := cls._module_text_of(p, kind, did)) is not None}

    def _overlay_says(self, p: packmod.Pack, shipped: dict[tuple[str, str], str]) -> tuple[dict, dict]:
        """``_upgrade_says`` of each definition the overlay ``p`` ships, ``shipped`` being those of the overlay in force, and
        ``{(kind, id): module}`` for a module's definition that it puts its own over for the first time."""
        says, over = {}, {}
        for kind, did, src in self._module_definitions(p):
            owner, was = self._owner_of(kind, did), shipped.get((kind, did))
            if was is None and owner:
                over[kind, did], was = owner, self._text_last_shipped(kind, did, owner)
            row = self._active_row(kind, did)
            says[kind, did] = "same" if row is not None and self._nothing_new(kind, row, src) else self._upgrade_says(kind, did, src, "", was)
        return says, over

    def overlay_plan(self, p: packmod.Pack) -> dict[str, list[str]]:
        """What putting the overlay ``p`` into force does to its definitions, ``"kind id"`` each by what becomes of it (``_upgrade_says``)."""
        out: dict[str, list[str]] = {}
        for (kind, did), what in self._overlay_says(p, self._texts_of(self.pack, str))[0].items():
            out.setdefault(what, []).append(f"{kind} {did}")
        return out

    LEFT_OUT_ORDER = ("workflows", "views", "types")   # a type is retired once the workflows about it are

    def leave_out_plan(self, p: packmod.Pack) -> list[dict]:
        """What putting the organization pack ``p`` into force retires because it leaves it out of the modules it uses
        (``leave_out``): each definition of its list that is in force here (a workflow, then views, then types), as
        ``{"kind", "id", "words", "runs", "records"}``. ``runs`` and ``records``: the runs of a workflow under way and the records
        walked by it, which go on as they are (finishing on the version they started on); nothing is deleted."""
        out = []
        left = self.left_out_effective(p.left_out)   # what was brought back here stays in use whatever the overlay says
        for key in self.LEFT_OUT_ORDER:
            kind, _ = packmod.LEAVE_OUT[key]
            for did in left.get(key, ()):
                if self._active_row(kind, did) is None:
                    continue
                if kind == "view":   # a record: put aside, and restored by using it again
                    out.append({"kind": kind, "id": did, "words": f"put aside view {did}", "runs": 0, "records": 0})
                    continue
                runs = self.db.runs.count({"workflow_id": did, "status": "running"}) if kind == "workflow" else 0
                # the records whose scope chose it go on with it; the others follow their type's once their run is over
                held = self.db.records.count({"type": did} if kind == "type" else {
                    "workflow": did, "type": {"$in": [rt.id for rt in self.from_types()]}}) if kind in ("type", "workflow") else 0
                said = []
                if runs:
                    said.append(f"{runs} run{'' if runs == 1 else 's'} under way")
                if held:
                    said.append(f"{held} record{'' if held == 1 else 's'} " + ("following it" if kind == "workflow" else "of it"))
                words = f"retire {kind} {did}" + (f" ({' and '.join(said)}: kept as they are)" if said else "")
                out.append({"kind": kind, "id": did, "words": words, "runs": runs, "records": held})
        return out

    def _retire_left_out(self, actor: dict, p: packmod.Pack, root: int) -> list[dict]:
        """The upgrade's retirements (``leave_out_plan``): the active version of each definition the organization now
        leaves out, retired at once (the upgrade was reviewed by another policy owner, and it is on the track with the
        reason). Runs under way finish on the version they started on; records and history are kept."""
        plan = self.leave_out_plan(p)
        for r in plan:
            if r["kind"] != "view":   # (``keep_shipped`` puts those aside)
                self._retire_now(actor, r["kind"], r["id"], f"The organization pack {p.version} leaves it out", in_flight=True)
        return plan

    UPGRADE_BATCH = 200       # records a pack upgrade's function converts in one call
    upgrade_state: dict = {}  # the running upgrade's own place, kept with each batch (run_pack_upgrades)

    def _upgrades_after(self, actor: dict | None) -> None:
        if self.db.in_transaction():
            return  # never inside another transaction: they run on their own, at the next call or the next start
        try:
            self.run_pack_upgrades(actor)
        except Exception as exc:  # noqa: BLE001 - what was approved stands; the upgrade goes on at the next start
            self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.upgrade_failed",
                              f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}",
                              data={"error": str(exc)[:500]})
        try:
            self.walk_unwalked(actor)
        except Exception as exc:  # noqa: BLE001 - goes on at the next approval or start; each record when written
            self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "organization.walk_failed",
                              f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}",
                              data={"error": str(exc)[:500]})
        self.shipped_after()   # a record a part ships whose type is in force now

    UPGRADE_PROGRESS = "pack_upgrade_progress"  # setting: {upgrade id: {"batches": n, "state": {...}, "done": {...}}}

    def run_pack_upgrades(self, actor: dict | None = None) -> list[dict]:
        """Run what the organization pack's ``UPGRADES`` (pack.py) do to records an older version left: each once, when it
        can (a function returns None while what it needs is not in force yet, such as a record type still proposed),
        written to the track. Part of the upgrade's own transaction (``upgrades.one_step``); called too when a definition is
        approved and when the hub opens, for one that waited for a type the organization had changed itself.

        Outside an upgrade's transaction it works in batches: a function that returns ``{"more": True, ...}`` did one batch and is called
        again. Each call is a transaction of its own (run again if another writer got in first), and with it the hub
        keeps where the upgrade is (``pack_upgrade_progress``: the batches done, what they did so far, and
        ``hub.upgrade_state``, a dict the function keeps its own place in), so an upgrade stopped part way (a restart, a
        failure) goes on from the last batch that was written, and never runs as one transaction of unbounded size.
        Every batch is an event on the track (``organization.upgrade_progress``); the last is ``organization.upgrade_applied``
        with what all the batches did. A function must leave every record whole after each batch: a record is
        converted, or not yet, never half."""
        ups = dict(self.pack.upgrades) if self.pack else {}
        if self.pack and not self.db.get_setting(self.CHECKS_DONE):
            if self.own_checked_types():   # an organization's own types' checks become gates, once
                ups = {self.CHECKS_UPGRADE: lambda hub, actor: hub.move_own_checks(actor), **ups}
            elif not self.db.in_transaction():
                self.db.set_setting(self.CHECKS_DONE, True)
        if not ups:
            return []
        if self.db.in_transaction() and not self._in_step:
            raise RuntimeError("pack upgrades run in batches, each its own transaction: call this outside one")
        # the hub writes what the upgrade changes (the approver may not write every record it touches); the track says
        # whose approval or upgrade set it off
        by = (actor or {}).get("id")
        actor = {"id": "hub", "kind": "automation", "name": "Nova"}
        organization = f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}"
        out = []
        for uid, fn in ups.items():
            while True:
                def batch():
                    if uid in (self.db.get_setting("pack_upgrades_done") or []):
                        return "done"
                    progress = dict((self.db.get_setting(self.UPGRADE_PROGRESS) or {}).get(uid) or {})
                    self.upgrade_state = dict(progress.get("state") or {})
                    got = fn(self, actor)
                    if got is None:
                        return None
                    got = dict(got)
                    more = bool(got.pop("more", False))
                    so_far = _merge_upgrade_results(progress.get("done") or {}, got)
                    n = int(progress.get("batches") or 0) + 1
                    every = dict(self.db.get_setting(self.UPGRADE_PROGRESS) or {})
                    if more:
                        every[uid] = {"batches": n, "state": self.upgrade_state, "done": so_far}
                        self.db.set_setting(self.UPGRADE_PROGRESS, every)
                        self.track.append(actor, "organization.upgrade_progress", organization,
                                          data={"upgrade": uid, "batch": n, "pack_version": self.pack.version,
                                                "after": by, **_counted(got)})
                        return "more"
                    every.pop(uid, None)
                    self.db.set_setting(self.UPGRADE_PROGRESS, every)
                    self.db.set_setting("pack_upgrades_done", [*(self.db.get_setting("pack_upgrades_done") or []),
                                                               uid])
                    self.track.append(actor, "organization.upgrade_applied", organization,
                                      data={"upgrade": uid, "pack_version": self.pack.version, "after": by,
                                            "batches": n, **so_far})
                    out.append({"upgrade": uid, **so_far})
                    return "done"

                def apart():  # its transaction may be run again: each try has its own, and the reset below comes after the commit
                    with self._definitions_apart():
                        self._upgrading = True
                        return batch()
                try:
                    step = apart() if self._in_step else self.db.atomic(apart)
                finally:
                    self.upgrade_state = {}
                    self._defs_reset()
                if step != "more":
                    break
        return out

    def convert_record(self, actor: dict, ref: str, rtype: str, data: dict, *, into: str | None = None,
                       repoint: bool = True, track_extra: dict | None = None, carry: bool = False) -> dict:
        """Turn a record into one of another type (a pack upgrade that merges two types): a new record with the same
        id, or, with ``into``, the existing record of ``rtype`` it already stood for, rewritten as ``data``. The record
        written is checked as any other, every record that pointed at the old one points at it instead, and the old one
        is gone from the store (its versions stay, for the history). Nothing is left pointing nowhere: open workflow
        runs, work items and queued messages that name it name the new record (``repoint_work``; ``repoint=False``
        leaves that to a caller converting many records, which repoints them all at once).

        A record moved to another type of its family (the same top of the chain: a client become an individual) keeps
        its key, when the new type has the same, and its number, whose series the family shares. Into another
        family, it is given its new type's key, and a numbered record is not moved.

        Links made by hand follow the record, to it and from it. ``carry`` (a change of kind, ``change_kind``): the
        record is whole under its new ref, as it was under the old: its versions (so its history), comments, followers,
        mentions, open editing and finished runs are moved to it, and its history reads on from before the change
        (``refs_of``). Without it (an upgrade merging two types) the old versions stay under the old ref."""
        old_type, rid = ref.split("/", 1)
        rt = self._creatable(rtype)
        if why := self.kept_record_refusal(self.record_type_for_reading(old_type), "turned into another record"):
            raise Denied(why)
        if is_view_type(rt) != is_view_type(self.record_type_for_reading(old_type)):
            raise Invalid("a view stays a view, and nothing else becomes one: make a new one")
        new_id = into.split("/", 1)[1] if into else rid
        new_ref = f"{rtype}/{new_id}"
        with self.db:
            before = self.records.read(old_type, rid)
            if not before:
                raise NotFound(f"there is no {ref}")
            old_rt = self.record_type_for_reading(old_type)
            kin = not into and old_rt is not None and self.root_of(old_rt) == self.root_of(rt)
            numbered = self._number_of(old_type, before)
            if numbered and not kin:  # it would leave its series with a gap, or be given a second number
                raise Invalid(f"{ref} has a number of its own ({numbered}): it keeps its type and is not converted")
            there = self.records.read(rtype, new_id)
            if bool(there) != bool(into):
                raise Invalid(f"there is {schema.a_an(new_ref)} already" if there else f"there is no {new_ref}")
            for r, x in ((before, self.record_type_for_reading(old_type)), (there, rt)):
                st = schema.first(r, x.lifecycle["path"]) if r and x and x.lifecycle else None
                if x and schema.sealed(x, st):  # nothing changes it: not a person, a workflow nor an upgrade
                    raise Invalid(f"{r['resourceType']}/{r['id']} is {schema.mid_sentence(x.state_label(st))}: nothing changes "
                                  f"it, so it keeps its type and is not converted")
            body = schema.exact(rt, limitsmod.not_said_in(rt, {k: v for k, v in data.items() if k not in ("resourceType", "meta")}))
            body = self.references_held(rt, body)
            body["id"] = new_id
            if numbered:  # moved within its family: the same series, so the same number
                body = schema.put(body, rt.number["path"], numbered)
                self._check_number_kept(rt, before, body)
            self._check_record(rt, {"resourceType": rtype, **body}, member=actor)
            if rt.lifecycle:
                was = schema.first(before, old_rt.lifecycle["path"]) if old_rt and old_rt.lifecycle else None
                state = schema.first(body, rt.lifecycle["path"])
                if state is not None and state != was:
                    self._no_model_into_force(rt, was, state)
            key = (before.get("meta") or {}).get("key")
            code = self.scope_code(rt, body) if rt.key_from else rt.key
            kept = key if kin and key and code and key.rsplit("-", 1)[0] == code else None
            if rt.key_from and not into and not kept:  # keyed anew, by the record it now points at
                self._scoped_key(rt, body)
            old_row = self.db.records.get(ref) or {}
            self.db.records.delete({"_id": ref})  # first: what the new record keeps (its id, key, number) is free
            if not into:
                self._check_id_free(rt, new_id, actor)
            follows = self._workflow_as_converted(rt, old_rt, before, {"resourceType": rtype, **body}, into)
            pin = {**({"workflow": follows} if follows else {}),
                   **({"kept": before["meta"]["kept"]} if (before.get("meta") or {}).get("kept") else {}),  # the mark stays
                   **({"assignee": self.assignee_of(before)} if self.assignee_of(before) else {}),
                   **({"reporter": self.reporter_of(before)} if self.reporter_of(before) else {})}
            rank = (before.get("meta") or {}).get("rank")   # and so does its place, where it is still under the same record
            if rank and not into and ranks.under(before, kept_at(rt, body)):
                pin["rank"] = rank
            kept_links = old_row.get("links_kept")
            # a record that carries its history is made at the number after the last it carried, so its version and the
            # history rows count the same (an edit started from a version looks that version up in the history)
            start = 1
            if carry and not into:
                start = 1 + (self.db.record_versions.max("version", {"type": old_type, "id": rid}) or 0)
            rec = self.records.update(rtype, new_id, body, **pin) if into else \
                self.records.create(rtype, body, key=kept, version=start, **pin)
            if carry and not into:
                self._carry_versions(ref, new_ref)  # first: the version written next goes on from them
            if self.deleted_mark(before) and not into:   # an upgrade's: one that was deleted stays so
                self.records.set_deleted(rtype, new_id, self.deleted_mark(before))
                rec = self.records.read(rtype, new_id)
                if kept_links:
                    self.db.records.set(new_ref, {"links_kept": [{k: new_ref if x == ref else x for k, x in link.items()} for link in kept_links]})
            self._write_version(rt, rec, actor, None, limits=False)

            def swap(v):
                if isinstance(v, str):
                    return new_ref if v == ref else v
                if isinstance(v, dict):
                    return {k: swap(x) for k, x in v.items()}
                if isinstance(v, list):
                    return [swap(x) for x in v]
                return v
            self.db.records.update({ranks.IN: ref}, {"$set": {ranks.IN: new_ref}}, many=True)   # the order of what is under it
            for row in self.db.links.find({"to_ref": ref}):
                ft, fid = row["from_ref"].split("/", 1)
                other = self.records.read(ft, fid)
                if not other or ft == old_type and fid == rid:
                    continue
                fixed = swap({k: v for k, v in other.items() if k != "meta"})
                if fixed != {k: v for k, v in other.items() if k != "meta"}:
                    ort = self.record_type_for_reading(ft)
                    upd = self.records.update(ft, fid, fixed)
                    if ort is not None:
                        self._write_version(ort, upd, actor, None)
            others_open = self._limits_carried(ref, old_row, new_ref)
            self._keys.pop(ref, None)  # the ref is gone: the new record has its key under its own
            self._repoint_hand_links(ref, new_ref)
            self.db.links.delete({"from_ref": ref})
            self.db.mention_names.delete({"from_ref": ref})
            self.db.titles.delete({"_id": ref})
            if carry and not into:
                self._carry_over(ref, new_ref)
            if repoint:
                self.repoint_work({ref: new_ref})
            keys = {"key": (rec.get("meta") or {}).get("key"), "from_key": key if key != kept else None}
            seq = self.track.append(actor, "record.converted", new_ref,
                                    data={"from": ref, "subject": self.subject_of(rec), "summary": self.title_for_the_record(rec),
                                          **{k: v for k, v in keys.items() if v}, **(track_extra or {})})
            self.work_goes_back(actor, others_open, cause=seq)
            self.limit_as_said(actor, rec, cause=seq)   # (what it carried over is its limit, but where its own fields say who may see it)
        if (track_extra or {}).get("kind_change"):
            self._forget_kind_changes()  # committed: the track names where this record came from now
        return rec

    def _carry_versions(self, ref: str, new_ref: str) -> None:
        """A record's versions go to its new ref, numbered as they were (its history is one)."""
        old_type, rid = ref.split("/", 1)
        new_type = new_ref.split("/", 1)[0]
        for v in self.db.record_versions.find({"type": old_type, "id": rid}, sort=[("version", ASC)]):
            self.db.record_versions.delete({"_id": v["_id"]})
            data = v.get("data")
            if isinstance(data, dict) and data.get("resourceType"):  # a version reads as the kind the record is now
                data = {**data, "resourceType": new_type}
            self.db.record_versions.insert({**v, "_id": f"{new_ref}@{v['version']}", "type": new_type, "data": data})

    def _repoint_hand_links(self, ref: str, new_ref: str) -> None:
        """The links people made by hand, to the record and from it, are the new ref's: they are in ``links`` alone, not
        in any record's data, so nothing else would move them."""
        swap = lambda x: new_ref if x == ref else x  # noqa: E731
        rows = {r["_id"]: r for r in [*self.db.links.find({"from_ref": ref, "hand": True}),
                                      *self.db.links.find({"to_ref": ref, "hand": True})]}
        for row in rows.values():
            self.db.links.delete({"_id": row["_id"]})
            fixed = {**row, "from_ref": swap(row["from_ref"]), "to_ref": swap(row["to_ref"])}
            fixed["_id"] = f"{fixed['from_ref']}|{fixed['rel']}|{fixed['to_ref']}"
            self.db.links.replace(fixed)

    def _carry_over(self, ref: str, new_ref: str) -> None:
        """What is kept about a record by its ref, but is not its data, goes to its new ref: who follows it, the
        comments on it and what they mention, a live editing session and the files being edited, the documents read
        for an agent's sources, and the runs that finished on it."""
        swap = lambda x: x.replace(ref, new_ref, 1) if isinstance(x, str) and (x == ref or x.startswith(ref + "#")  # noqa: E731
                                                                              or x.startswith(ref + "|")) else x
        db = self.db
        for row in db.follows.find({"ref": ref}):
            db.follows.delete({"_id": row["_id"]})
            db.follows.replace({**row, "_id": row["_id"].replace(ref, new_ref), "ref": new_ref})
        for coll in ("mentions", "live_comments", "office_drafts"):
            for row in db[coll].find({"ref": ref}):
                db[coll].set(row["_id"], {"ref": new_ref})
        for row in db.file_comments.find({"ref": ref}):  # the ref is in its id: the comments sent stay sent
            db.file_comments.delete({"_id": row["_id"]})
            db.file_comments.insert({**row, "_id": swap(row["_id"]), "ref": new_ref})
        for row in db.live_sessions.find({"ref": ref}):
            db.live_sessions.delete({"_id": row["_id"]})
            db.live_sessions.replace({**row, "_id": swap(row["_id"]), "ref": new_ref})
            for op in db.live_ops.find({"session": row["_id"]}):
                db.live_ops.set(op["_id"], {"session": swap(row["_id"])})
            ended = db.live_ended.get(row["_id"])
            if ended:
                db.live_ended.delete({"_id": row["_id"]})
                db.live_ended.replace({**ended, "_id": swap(row["_id"])})
        for row in db.source_docs.find({"ref": ref}):
            db.source_docs.delete({"_id": row["_id"]})
            db.source_docs.replace({**row, "_id": swap(row["_id"]), "ref": new_ref})
            for p in db.source_passages.find({"doc": row["_id"]}):
                db.source_passages.delete({"_id": p["_id"]})
                db.source_passages.replace({**p, "_id": swap(p["_id"]), "doc": swap(row["_id"]), "ref": new_ref})
        for row in db.runs.find({"record": ref}):  # finished work (what is under way was repointed)
            db.runs.set(row["_id"], {"record": new_ref, **({"refs": [swap(x) for x in row["refs"]]}
                                                          if row.get("refs") else {})})

    def kinds_for_change(self, member: dict, ref: str) -> list[dict]:
        """The kinds a person or agent may change the record to: the other concrete types of its family (not abstract,
        not made only by a workflow, ones the member may write), each with ``needs``, the required fields it adds
        that the record has no value for, and ``drops``, the record's fields it has no place for. Who may change the kind
        is ``change_kind``'s to say (``change_kind_by``), whichever way it is asked: this only lists."""
        rtype, rid = ref.split("/", 1)
        before = self.records.read(rtype, rid)
        old = self.record_type_for_reading(rtype)
        if not before or old is None:
            raise NotFound(f"there is no {ref}")
        out = []
        for tid in self.concrete([self.root_of(old)]):
            rt = self.record_type(tid)
            if tid == rtype or rt is None or self.root_of(rt) != self.root_of(old) or not self.may(member, "edit", tid, at=before) \
                    or schema.made_only_by_workflow(rt) or not self._same_lifecycle(old, rt):
                continue
            top = rt.top_keys()
            out.append({"id": tid, "label": rt.label,
                        "needs": [f["path"] for f in rt.fields if f.get("required") and "." not in f["path"]
                                  and before.get(f["path"]) in (None, "", [])],
                        "drops": sorted(k for k in before if k not in top and k not in ("id", "meta", "resourceType"))})
        return out

    @staticmethod
    def _same_lifecycle(a: schema.RecordType, b: schema.RecordType) -> bool:
        """Two kinds go through the same stages: the same state field, states and first state (neither, or both)."""
        la, lb = a.lifecycle, b.lifecycle
        if not la or not lb:
            return not la and not lb
        return all(la.get(k) == lb.get(k) for k in ("path", "states", "initial"))

    def kind_change_refusal(self, member: dict, rt: schema.RecordType, ref: str, before: dict) -> Denied | Invalid | None:
        """Why ``member`` may not change the kind of the record ``before`` (of type ``rt``), in words, or None: only the
        people its type names (``change_kind_by``: a member a field of the record names, a role) may, when it names any;
        and never while work is still under way on it (a workflow's run), which names the record and would be left
        on a record that is another kind. Nova's own automation is not limited by who."""
        by = rt.change_kind_by
        if by and member.get("kind") != "automation":
            named = {str(x).removeprefix("member:") for n in by["fields"] if rt.field(n)
                     for v in schema.get(before, rt.field(n)["path"]) for x in (v if isinstance(v, list) else [v]) if x}
            if member.get("id") not in named and not set(by["roles"]) & set(self.roles_of(member["id"])) and not self.key_for(member, by["roles"]):
                who = [rt.field(n)["label"].lower() for n in by["fields"] if rt.field(n)] + [
                    self.group_words(r) + " group" for r in by["roles"]]
                return Denied(f"{member.get('name') or member['id']} may not change the kind of this "
                              f"{schema.mid_sentence(rt.label)}: only the {' or the '.join(who)} may")
        run = self.db.runs.find_one({"record": ref, "status": self.OPEN_RUN}, fields=["title"])
        if run:
            what = str(run.get("title") or "").split(": ", 1)[0]
            return Invalid(f"{schema.a_an(schema.mid_sentence(rt.label)).capitalize()} with work still under way"
                           f"{f' ({what})' if what else ''} keeps its kind: finish or stop that work first")
        return None

    def change_kind(self, member: dict, ref: str, rtype: str, data: dict | None = None, *,
                    comment: str | None = None) -> dict:
        """A person or an outside agent changes a record to another concrete type of its family (a story to a bug):
        it keeps its id, number, links and, where the new type's key is the same, its key (``convert_record``). The
        member needs the write grant on both types and reach to the record, and the record must be one they may edit
        (not sealed, not in a locked state). Where its type says who changes a kind (``change_kind_by``) only they do;
        no run may be open on the record; and the two kinds must go through the same stages. The record is given the
        new type's key, and the old key still opens it. Its comments, followers, history and links go with it
        (``convert_record``, ``carry``). ``data``: values for the fields the new kind adds that are required; a
        required field left without a value refuses the change and nothing is changed. Fields the new kind has no
        place for leave the record and are kept in the track entry (``dropped``), as is ``comment``."""
        old_type, rid = ref.split("/", 1)
        old = self._type(old_type)
        new = self._creatable(rtype)  # refused: abstract, or not a type of this organization
        if old_type == rtype:
            raise Invalid(f"{ref} is {schema.a_an(schema.mid_sentence(new.label))} already")
        if self.root_of(old) != self.root_of(new):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(old.label))} changes only to a kind of its own family: "
                          f"{new.label} is of another")
        if schema.made_only_by_workflow(new):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(new.label))} is made only by a workflow")
        if not self._same_lifecycle(old, new):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(old.label))} and {schema.a_an(schema.mid_sentence(new.label))} "
                          f"go through different stages ({', '.join(old.state_label(x) for x in old.states()) or 'none'} "
                          f"and {', '.join(new.state_label(x) for x in new.states()) or 'none'}): a record does not "
                          f"change between them")
        if member.get("kind") != "automation":
            self.require_writer(member, ref, f"change {self.records_words(old_type)}")
            self.require_writer(member, rtype, f"write {self.records_words(rtype)}", at=ref)   # as another kind, where it is kept
        with self.db:
            before = self.records.read(old_type, rid)
            if not before:
                raise NotFound(f"there is no {ref}")
            self._check_reach_before(member, old, ref, before)
            self.refuse_deleted(before)
            old = self.type_for(old, before)
            why = self.kind_change_refusal(member, old, ref, before)
            if why is not None:
                raise why
            if old.lifecycle:
                st = schema.first(before, old.lifecycle["path"])
                if st in old.lifecycle.get("locked", []):
                    raise Invalid(f"{schema.a_an(schema.mid_sentence(old.label))} that is {schema.mid_sentence(old.state_label(st))} is not edited, and "
                                  f"keeps its kind")
            top = new.top_keys()
            dropped = {k: v for k, v in before.items() if k not in top and k not in ("id", "meta", "resourceType")}
            body = {k: v for k, v in before.items() if k in top and k not in ("id", "meta", "resourceType")}
            body.update({k: v for k, v in (data or {}).items() if k not in ("resourceType", "id", "meta")})
            body = {k: v for k, v in body.items() if v is not None}
            if old.lifecycle and schema.first(body, new.lifecycle["path"]) != st:   # no way round what a move asks
                raise Invalid(f"changing the kind of {schema.with_article(schema.mid_sentence(old.label))} does not move it: move it "
                              f"before or after")
            return self.convert_record(member, ref, rtype, body, carry=True, track_extra={
                "kind_change": True, **({"dropped": dropped} if dropped else {}),
                **({"comment": comment} if comment else {})})

    # work still under way, whatever stage it is at: a run that has not finished (completed or cancelled), an item that
    # is open, claimed, held or waiting, a message not delivered yet (queued, sending, failed, for a retry, or held)
    OPEN_RUN = {"$nin": ["completed", "cancelled"]}
    REPOINT = (("runs", {"status": OPEN_RUN}),
               ("items", {"status": {"$in": ["open", "claimed", "held", "waiting"]}}),
               ("outbox", {"status": {"$in": ["queued", "sending", "failed", "held"]}}))

    def repoint_work(self, refs: dict[str, str]) -> int:
        """Work still under way that names a record by a ref in ``refs`` (a run's record and context, an item's
        output, a queued message) names its new ref instead: after a conversion, a run goes on with the new record
        rather than failing on one that is gone. Finished work keeps what it named, as the track does."""
        if not refs:
            return 0

        def swap(v):
            if isinstance(v, str):
                return refs.get(v, v)
            if isinstance(v, dict):
                return {k: swap(x) for k, x in v.items()}
            if isinstance(v, list):
                return [swap(x) for x in v]
            return v
        n = 0
        with self.db:
            for coll, flt in self.REPOINT:
                for row in self.db[coll].find(flt):
                    fixed = swap(row)
                    if fixed != row:
                        self.db[coll].replace(fixed)
                        n += 1
        return n

    # ------------------------------------------------------------------ modules
    def installed_modules(self) -> list[str]:
        """Module ids, in install order."""
        return list(self.db.get_setting("modules", []) or [])

    def _modules_in_order(self, new: packmod.Pack) -> None:
        """Keep the installed modules so that each comes after what it builds on (they are loaded in that order), when a new version
        of one builds on a module installed after it."""
        mods, out, begun = self.installed_modules(), [], set()
        needs = {mid: new.requires if mid == new.id else self.module_requires(mid) for mid in mods}

        def put(mid):
            if mid in needs and mid not in begun:
                begun.add(mid)
                for r in needs[mid]:
                    put(r)
                out.append(mid)
        for mid in mods:
            put(mid)
        if out != mods:
            self.db.set_setting("modules", out)

    def _module_code_sha(self, mid: str) -> str | None:
        """The pack.py a policy owner installed or upgraded to last, from the signed track."""
        force = self._module_in_force(mid)
        return force.get("pack_py_sha256", "") if force else None

    def _run_module(self, mid: str, left_out: dict) -> packmod.Pack:
        """An installed module, its code run: the copy kept in the database, else the files that came with Nova, and either only
        as its newest sealed install or upgrade put it into force: pack.py by its hash, and every file (its definitions and
        any other code) by the digest a second policy owner reviewed. Raises, in words, when neither is."""
        newest = self._module_newest(mid)
        if newest is None:
            raise ValueError(f"the module {mid} has no signed install on the track: it is not run")
        if newest["action"] == "module.removed":
            raise ValueError(f"the module {mid} was removed, as the track says: it is not run")
        force = newest["data"]

        def run(where):
            return packmod.load_module(str(where), expect_sha256=force.get("pack_py_sha256", ""),
                                       expect_digest=force.get("digest") or None, aliases=self._digest_aliases(),
                                       leave_out=left_out, in_force=True)
        copy, why = self._module_copy(mid)
        if copy is not None:
            try:
                return run(copy)
            except (TooOldToRun, packmod.LibraryMissing):
                raise
            except Exception as exc:  # noqa: BLE001 - whatever a module's code raises
                why = f"the copy of the {mid} module kept in the database does not load ({exc})"
        source = self._module_on_disk(mid)
        if source is None:
            raise ValueError(f"{why}, and this Nova does not come with the module" if why else
                             f"this Nova does not come with the {mid} module, and no copy of it is kept in the database")
        if copy is not None and not self._differs_from_force(mid, source):
            raise ValueError(why)  # the same files: they would do the same
        try:
            return run(self._adopt_module(mid) or source)
        except (TooOldToRun, packmod.LibraryMissing):
            raise
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"{why}; {exc}" if why else str(exc)) from exc

    def _load_one_module(self, mid: str, running: packmod.Pack | None = None) -> None:
        """Load one installed module into the organization being opened, as it was signed in: only the files its newest install or
        upgrade sealed (``_run_module``), or ``running``, which is those already. One that is not there as it was signed in is left
        out (its definitions stay; its actions do not run) and named in ``module_problems``, for the modules page; the
        organization still starts."""
        pack = self.pack
        listed = next((i for i, x in enumerate(pack.modules) if x.id == mid), None)
        old = pack.modules[listed] if listed is not None else None
        try:
            if old is not None and not old.module_sha256 and not self._module_code_sha(mid):
                read = mid in (self._places or {})
                if read or self._module_files_named(mid) is None:  # listed by the pack, read, and it has no code to run
                    if not read:
                        self._adopt_module(mid)
                    return
            m = running or self._run_module(mid, pack.left_out)
            if listed is not None:  # a module the pack lists was read without its code: run it now it is checked
                pack.modules[listed] = m
            try:
                packmod.add_module(pack, m)
                self._settings_to(pack, m)
            except Exception:
                if listed is not None:
                    pack.modules[listed] = old
                raise
        except Exception as exc:  # noqa: BLE001 - one broken module never stops the organization starting
            self.module_problems[mid] = str(exc)
            last = self.db.events.find_one({"action": "module.refused", "subject": f"module:{mid}"},
                                           sort=[("seq", DESC)])
            if not last or last["data"].get("problem") != str(exc):
                self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "module.refused",
                                  f"module:{mid}", data={"module": mid, "problem": str(exc)})

    def _load_installed_connectors(self) -> None:
        """Run each connector the overlay attaches, only if its files are the ones signed in at install: its pack.py by
        hash and every file by digest. One that was never installed, or changed on disk since, is left out (its
        definitions stay, its code does not run) and named in ``connector_problems``; the organization still starts."""
        if not self.pack.connectors:
            return
        have = set(self.db.get_setting("connectors", []) or [])
        for c in list(self.pack.connectors):
            try:
                if c.id not in have:
                    raise ValueError(f"the overlay attaches the connector {c.id}, but it was never installed")
                rows = self.track.trusted({"action": {"$in": list(self.CONNECTOR_EVENTS)}, "subject": f"connector:{c.id}"},
                                          sort=[("seq", DESC)], limit=1)
                if not rows:
                    raise ValueError(f"the connector {c.id} has no signed install on the track: it is not run")
                new = connectors.load_connector(c.dir, expect_sha256=rows[0]["data"].get("pack_py_sha256"),
                                                expect_digest=rows[0]["data"].get("digest") or None,
                                                aliases=self._digest_aliases())
                self.pack.connectors[self.pack.connectors.index(c)] = new
                connectors.add_connector(self.pack, new)
            except Exception as exc:  # noqa: BLE001 - one broken connector never stops the organization starting
                self.connector_problems[c.id] = str(exc)
                if c.id not in have:  # not installed: not part of the organization
                    connectors.remove_connector(self.pack, c)
                last = self.db.events.find_one({"action": "connector.refused", "subject": f"connector:{c.id}"},
                                               sort=[("seq", DESC)])
                if not last or last["data"].get("problem") != str(exc):
                    self.track.append({"id": "hub", "kind": "automation", "name": "Nova"}, "connector.refused",
                                      f"connector:{c.id}", data={"connector": c.id, "problem": str(exc)})

    def _runs_as_upgraded(self, p: packmod.Pack) -> None:
        """At the end of an overlay's upgrade, in its change: the organization is opened as a restart would open it, and that is what
        every thread goes on with once the upgrade is committed. When the overlay does not run so, or a module that ran before
        it, the upgrade is refused. (A connector whose files are no longer those in force has an upgrade of its own.)"""
        before, installed = self.module_problems, self.installed_modules()
        self._organization_opened()
        wrong = [self.pack_problem, *(why for mid, why in self.module_problems.items() if mid in installed and mid not in before)]
        try:
            self.engine.zone_in_force()
        except clock.ZoneError as exc:
            wrong.append(str(exc))
        if wrong := [w for w in wrong if w]:
            raise Invalid(self._does_not_run(p, "; ".join(wrong)))

    @staticmethod
    def _does_not_run(p: packmod.Pack, why: str) -> str:
        return f"the organization pack {p.version} does not run here, so nothing of it was put into force: {why}"

    MODULE_EVENTS = ("module.installed", "module.upgraded", "module.removed")

    def _module_newest(self, mid: str) -> dict | None:
        """The newest sealed install, upgrade or removal of a module."""
        rows = self.track.trusted({"action": {"$in": list(self.MODULE_EVENTS)}, "subject": f"module:{mid}"},
                                  sort=[("seq", DESC)], limit=1)
        return rows[0] if rows else None

    def _module_event_seq(self, mid: str) -> int | None:
        """Which event the loaded code must have come from: that one, or a later one that put its lost copy back from the
        package it came in (``add_module_package``), so a process that could not run it tries again."""
        rows = self.track.trusted({"subject": f"module:{mid}", "$or": [
            {"action": {"$in": list(self.MODULE_EVENTS)}},
            {"action": "module.files_kept", "data.package": {"$exists": True}}]}, sort=[("seq", DESC)], limit=1)
        return rows[0]["seq"] if rows else None

    def _modules_mark(self) -> tuple:
        """Two settings rows: the installed modules, and a mark that every change of what runs here changes (in whichever process it
        happens)."""
        return tuple(self.installed_modules()), self.db.get_setting("modules_rev")

    def _modules_changed(self, here: bool = True) -> None:
        """Inside the transaction of a change of what runs here (``_told_what_runs``): the other processes on this database open the
        organization anew. This one has it, unless another process had changed it before and it has not looked yet, or only the
        database was changed (``here`` is False: files put back that this process does not run yet): then it opens it anew too."""
        before = self.db.get_setting("modules_rev")
        self.db.set_setting("modules_rev", secrets.token_hex(8))
        if here and (self._modules_seen is None or self._modules_seen[1] == before):
            self._modules_seen = self._modules_mark()

    def _modules_noted(self, *mids: str) -> None:
        """This process loaded (or took out) these modules as the track now says; with none, all that is in force."""
        for mid in (mids or self.installed_modules()):
            if mid in self.installed_modules():
                self._module_seq[mid] = self._module_event_seq(mid)
            else:
                self._module_seq.pop(mid, None)
        if not mids:
            self._modules_seen = self._modules_mark()

    def _what_runs(self) -> dict:
        """Which version of each part of the organization runs in this process."""
        p = self.pack
        return {"overlay": p.digest if isinstance(p, packmod.Pack) and not self.pack_problem else None,
                "modules": {mid: seq for mid, seq in self._module_seq.items() if mid not in self.module_problems},
                "connectors": {c.id: c.digest for c in (p.connectors if p else []) if c.id not in self.connector_problems}}

    def sync_modules(self) -> bool:
        """Bring the running hub in line with the database, where a unit of work begins (a request, a tick of the clock, a
        job, an agent's round, an MCP call). What it worked out from the definitions in force is worked out anew when another
        process changed one (``_definitions_followed``). And the organization as it runs: when another process put something of it
        into force (an overlay, a connector, a module that came, changed or went, a list of who may do what), it is opened anew from
        the database, off to the side, and put in place at once (``_organization_opened``); code only as the track sealed it (its
        review a second policy owner signed). Cheap when nothing changed: one small read, the store's counters, and the two
        settings rows of what runs only when a setting was written. In the middle of a change, or of a request, it does
        nothing: that one goes on with what it has. True if another version of something runs now."""
        if self._keeps_its_own():
            return False
        settings = self._definitions_followed().get("settings")
        if not self.pack or not self._modules_live:
            return False
        if settings is not None and settings == self._settings_seen:
            return False
        if len(hooks.editors(self.pack)) > 1:   # (another may have been chosen in another process)
            hooks.editor_follows(self)
        if self._modules_mark() == self._modules_seen:
            self._settings_seen = settings
            return False
        with self.db.lock:  # a change made here is whole, with what it put in place (``_definitions_change``)
            mark, before = self._modules_mark(), self._what_runs()
            if mark == self._modules_seen:
                return False
            nova = {"id": "hub", "kind": "automation", "name": "Nova"}
            try:
                with self.db, self._definitions_apart() as own:
                    self._organization_opened()
                    now = self._what_runs()
                    if now != before:
                        self.track.append(nova, "modules.reloaded", "organization:main", data={
                            "modules": [m.id for m in self.pack.modules], "not_running": sorted(self.module_problems)})
            except (Transient, Shut):
                raise
            except Exception as exc:  # noqa: BLE001 - what ran here goes on; it is not tried again until the next change
                logging.getLogger(__name__).exception("what is in force was not opened here")
                self._modules_seen = mark
                self.pack_problem = (f"what another process put into force does not open here ({exc}): Nova goes on with what it "
                                     f"ran before, until it is started again")
                # who may do what is the tuples', which are the database's own. The lists they were written from come along all the
                # same, for a workflow approved here is given its Start list anew from them (``_sync_starters``), and so does what
                # agents may read of the internet, which is asked of the organization that runs
                p, cfg = packmod.forked(self.pack), self.db.get_setting("pack_config") or {}
                p.access, p.internet = self.access_in_force(cfg.get("access")), self._internet_with_local(cfg.get("internet", p.internet))
                self.pack = p
                self._defs_reset()
                self.track.append(nova, "organization.refused", "organization:main", data={"problem": self.pack_problem})
                return False
            self._takes_the_place(own)
            self.engine.zone_changed()
            return now != before

    def upgrades_seen(self) -> tuple | None:
        """The counter of the upgrades made with everyone locked out (``nova/lockout.py``), as ``sync_modules`` last read it."""
        return self._defs_seen.get(lockout.UPGRADES)

    def module_status(self, mid: str, *, sync: bool = True) -> dict:
        """One module's state as every page shows it: installed or not, running or not, and what to do."""
        if sync:
            self.sync_modules()
        installed = mid in self.installed_modules()
        running = any(m.id == mid for m in self.pack.modules) if self.pack else False
        problem = self.module_problems.get(mid)
        if installed and running and not problem:
            return {"state": "running", "installed": True, "running": True, "why": "", "next": ""}
        if installed:
            return {"state": "not_running", "installed": True, "running": False,
                    "why": problem or "its code is not loaded in this server",
                    "next": ("restart Nova to load it" if not problem else
                             "it runs again by itself on that image" if packmod.ASK_FOR_IMAGE in problem else
                             "review and upgrade it on its modules page" if self.waiting_package(mid) else
                             "review and upgrade it on its modules page, or restart Nova after fixing the files"
                             if self._module_on_disk(mid) else
                             "add its package again on the Modules page, remove it on its modules page, or run a Nova that comes "
                             "with it")}
        return {"state": "available", "installed": False, "running": False, "why": "", "next": ""}

    def modules_not_running(self) -> dict[str, dict]:
        """The installed modules this server does not run (their code is not loaded, or changed after it was reviewed):
        module id -> ``{"why", "next"}``, in words. What the home page and a module's record pages say."""
        out = {}
        for mid in self.installed_modules():
            st = self.module_status(mid, sync=False)
            if st["state"] == "not_running":
                out[mid] = {"why": st["why"], "next": st["next"]}
        return out

    def module_installed_by(self, mid: str) -> dict | None:
        """Who put the module in force and when (its newest ``module.installed``, unless it was removed after), and the
        version now: ``{"by", "at", "version"}``; None when it never was."""
        rows = self.track.trusted({"action": {"$in": ["module.installed", "module.removed"]}, "subject": f"module:{mid}"},
                                  sort=[("seq", DESC)], limit=1)
        if rows and rows[0]["action"] == "module.installed":
            return {"by": rows[0]["actor"], "at": rows[0]["at"], "version": self.module_version(mid)}
        return None

    def module_roles_unheld(self, mid: str, offered: list | None = None) -> list[dict]:
        """The roles a module offers (``offered``: its own list, for one not installed yet; else the roles it brought) that no
        active member holds: ``[{"id", "name"}]``. A role with no one in it does nothing the module meant."""
        rows = offered if offered is not None else self.db.roles.find({"module": mid}, sort=[("id", ASC)])
        out = []
        for r in rows:
            holders = [s.split(":", 1)[1] for (_, _, s) in self.authz.read(obj=f"group:{r['id']}", relation="member")
                       if s.startswith("member:")]
            if not any((self.db.members.get(h) or {}).get("status") == "active" for h in holders):
                out.append({"id": r["id"], "name": r.get("name") or r["id"]})
        return out

    def module_needs(self, mid: str, requires: list | None = None) -> list[dict]:
        """What a module builds on, from its files (``requires``: a version of it already read), and whether each is running
        here: ``[{"module", "state"}]`` with the state ``running``, ``not_running`` (installed, its code not loaded) or
        ``available`` (not installed: install it first)."""
        return [{"module": r, "state": self.module_status(r, sync=False)["state"]}
                for r in (self.module_requires(mid) if requires is None else requires)]

    def outside(self, service_id: str, *, base: str, read_env: str | None = None, write_env: str | None = None,
                public: bool = False, forms: tuple | list | None = None, actor=None):
        """A credentialed client for the outside service ``service_id`` (``nova.outside.Service``: ``get`` and ``post``
        of JSON under ``base``, the bearer the value of the environment variable NAMED by ``read_env`` or
        ``write_env``), each call on the track as ``outside.called``. ``public=True`` is a keyless, read only client for
        a public JSON service (a statistics API, say): no variable is named, a GET carries no Authorization header and
        a POST is refused. A public service may also name ``forms`` (paths such as ``("/search",)``): the client then
        has ``submit_form(page, fields=..., button=...)``, which submits the HTML search form on one of those pages
        (its hidden inputs kept; a CSV or any file comes back as bytes), and nothing else is ever posted. For reviewed
        module code (ACTIONS, TICKS, PROVIDERS) only: an agent that only answers (a web agent) is refused, and nothing in the web agent's tools or MCP
        calls it. ``actor`` (a member row or an automation actor) is who the track names;
        the hub's own automation when not given."""
        from .outside import Service
        actor = actor or {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
        if actor.get("kind") == "agent" and self.is_web_agent(actor):
            raise Denied("an agent that only answers does not call an outside service")
        return _OutsideCalls(self, str(service_id), Service(base, read_env, write_env, public=public, forms=forms), actor)

    def read_page(self, url: str, *, actor=None) -> dict:
        """Read one outside web page as readable text, for a record that watches it (``nova.internet.fetch``: public
        addresses only, every redirect checked again, scripts, styles, menus and forms left out). The address comes
        from a person's record, so no list of hosts applies; it must be https (an http one is reached only by a test's
        own local server, through ``internet._TEST_REACHABLE``). Returns ``{url, status, content_type, title, text,
        truncated, fingerprint}``, the fingerprint being ``pagewatch.readable_fingerprint(text)``. Raises
        ``internet.Blocked`` (an address that is refused, at the start or at a redirect), ``internet.Failed`` (a
        request that did not work, or an answer that is not text: an image, an archive, a PDF with no text layer) and
        ``Denied`` for an agent that only answers. Only https is followed, at every redirect too. An answer with a
        status of 400 or more is returned like any other: a caller treats it as a failed read. Every read is on the track as ``outside.called`` (service ``page``,
        method GET, the host and path without the query, any ``;params`` or any user name, the status, the error kind and who),
        whether it worked or not, and it stays if the transaction around it is undone. ``actor`` (a member row or an
        automation actor) is who the track names; the hub's own automation when not given. Reached from reviewed code
        (a module's TICKS or ACTIONS), never from an agent's tools."""
        from urllib.parse import urlsplit
        from . import internet, pagewatch
        actor = actor or {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
        if actor.get("kind") == "agent" and self.is_web_agent(actor):
            raise Denied("an agent that only answers does not read a page")
        status, error, went = None, None, {}
        try:
            try:
                parts = urlsplit(str(url or "").strip())
                host, port = parts.hostname, parts.port
            except ValueError:
                raise internet.Blocked("the address is not a plain web address") from None
            if parts.scheme != "https" and not (parts.scheme == "http" and (host, port) in internet._TEST_REACHABLE):
                raise internet.Blocked("a watched page must be an https address")
            got = internet.fetch(str(url).strip(), {}, https_only=True, went=went)
            status = got["status"]
            if got.get("unread"):  # its text only says why it was not read
                error = "NotText"
                raise internet.Failed(f"the page did not answer with text ({got['text'].strip('[]')[:120]})")
            return {**got, "fingerprint": pagewatch.readable_fingerprint(got["text"])}
        except Exception as exc:  # noqa: BLE001 - noted by its kind alone, then the caller's
            error = error or type(exc).__name__
            raise
        finally:
            try:
                p = urlsplit(str(url or "").strip())
                shown = ((p.hostname or "") + (f":{p.port}" if p.port else "") + p.path.split(";", 1)[0]
                         if p.scheme in ("http", "https") and p.hostname else "")
            except ValueError:
                shown = ""
            shown = re.sub(r"[\x00-\x1f\x7f]", "", shown)[:200]
            data = {"service": "page", "method": "GET", "path": shown, "status": status, "actor": actor["id"],
                    **({"error": error} if error else {}), **went}
            self.db.surviving(lambda: self.track.append(actor, "outside.called", "outside:page", data=data))

    def module_version(self, mid: str) -> str | None:
        """The version of a module installed here: as loaded, else (one that does not run: what is loaded may be only what
        came with this Nova, read) as its last install or upgrade signed it."""
        m = next((x for x in (self.pack.modules if self.pack else []) if x.id == mid), None)
        if m is not None and mid not in self.module_problems:
            return m.version
        version = self._module_in_force(mid).get("version")
        return str(version) if version is not None else m.version if m is not None else None

    def _check_builds_on(self, m: packmod.Pack, verb: str) -> None:
        """What a module builds on is installed here at the version it needs (``requires = ["dms>=24"]``), and it has no record
        type that is another here since (an older version of a module that renamed or handed it over)."""
        self._not_renamed_away([t for t in m.type_sources if t not in m.replaces_types])
        old = packmod.too_old(m, {r: self.module_version(r) for r in m.requires_version if r in self.installed_modules()})
        if old:
            raise Invalid(f"the {m.id} module builds on {', '.join(old)}: upgrade "
                          f"{'it' if len(old) == 1 else 'them'} first, then {verb} {m.id}")

    def _waiting_from(self, mid: str) -> list[str]:
        """What an upgrade of module ``mid`` proposed and no policy owner has approved or declined yet, as ``kind id``."""
        mark = "^" + re.escape(f"The {mid} module ") + r"\d"
        return sorted(f"{kind} {row[col]}" for kind, (table, col) in self.KINDS.items()
                      for row in self.db[table].find({"status": "proposed", "note": {"$regex": mark}}))

    def _check_upgrade_keeps(self, m: packmod.Pack, plan: dict) -> None:
        """An upgrade that drops a record type still holding records, or a workflow with work under way, is refused:
        an upgrade retires what the new version no longer ships, and records of a retired type, or runs of a
        retired workflow, would be stranded. Removing the module and installing it again keeps them readable. A
        workflow the new version names as one it ``replaces`` (``[module] replaces``: it does that work another way,
        and its ``UPGRADES`` carry the records on) is no reason to refuse: its runs are stopped, with the reason, as
        the upgrade retires it (``upgrade_module``)."""
        problems = []
        running = None
        for label in plan["removed"]:
            kind, did = label.split(" ", 1)
            if kind == "type" and did in m.replaces_types.values():
                continue  # renamed: its records become the new type's (``replaces_types``)
            if kind == "type" and self.records.search(did, limit=1, aside=True):
                problems.append(f"it no longer has the record type {did}, and there are {did} records")
            elif kind == "workflow" and did not in (m.organization.get("replaces") or []):
                if running is None:
                    running = [r for r in self.engine.runs(status="running", limit=10000) if not r.get("resting")]
                n = sum(1 for r in running if r["workflow_id"] == did)
                if n:
                    problems.append(f"it no longer has the workflow {did}, and {n} of its runs are under way")
        for new, old in m.replaces_types.items():  # a rename takes the records of its own old type, nobody else's
            owner = self._owner_of("type", old)
            if owner not in (None, m.id):
                problems.append(f"it renames {old} to {new}, and {old} belongs to {owner or 'the organization'}")
            elif self.records.search(new, limit=1, aside=True):
                problems.append(f"it renames {old} to {new}, and there are {new} records already: a type's records "
                                f"are kept under one id")
        users = [f"{x} (needs {m.id} {want} or later)" for x in self.installed_modules() if x != m.id
                 for want in [self._requires_version(x).get(m.id)]
                 if want and packmod.version_key(m.version) < packmod.version_key(want)]
        problems += [f"{u} builds on it" for u in users]
        if problems:
            raise Invalid(f"the {m.id} module {m.version} cannot be put in place over this one: remove the module "
                          f"(its records stay readable) and install it again, after finishing the work under way",
                          problems)

    def _module_unloaded(self, mid: str) -> packmod.Pack | None:
        """A module that is not loaded (``module_read``), or None."""
        try:
            return self.module_read(mid)
        except (FileNotFoundError, ValueError):
            return None

    def _requires_version(self, mid: str) -> dict:
        m = next((x for x in (self.pack.modules if self.pack else []) if x.id == mid), None) or self._module_unloaded(mid)
        return dict(m.requires_version) if m is not None else {}

    def module_requires(self, mid: str) -> list[str]:
        """What a module builds on, from its module.json: the loaded one, else the one in force, else as it came with Nova."""
        m = next((x for x in (self.pack.modules + self.pack.connectors if self.pack else []) if x.id == mid), None) or \
            self._module_unloaded(mid)
        return list(m.requires) if m is not None else []

    def wake_agents(self) -> None:
        """New work: an agent loop running in this process (``serve --agents``) picks it up now, not at its next
        poll. Agents still take only what ``Engine.eligibility`` allows."""
        self.agents_wanted.set()

    # Whether block automations are queued for a worker (``Engine.jobs``) or run where they become ready. Set by
    # whatever starts workers in this process (``cli.start_job_loop``, for ``nova serve``); a command or a
    # test has none, and runs them in place.
    jobs_async = False

    def wake_jobs(self) -> None:
        """A job is in the queue: a worker in this process takes it now, not at its next look."""
        self.jobs_wanted.set()

    # ------------------------------------------------------------------ setup
    def _subjects(self) -> None:
        """Wire the pack to this hub: its checks see the organization's current skills and types, and the record store
        learns what each record is about from the organization's record types."""
        if self.pack:
            self._asks_the_hub(self.pack)
        if hasattr(self.records, "subject_fn"):
            self.records.subject_fn = self.subject_of
        if hasattr(self.records, "parts_fn"):
            self.records.parts_fn = self._search_parts
            self.records.searched_fn = self.searched
        if hasattr(self.records, "key_fn"):
            self.records.key_fn = self._type_key
        if hasattr(self.records, "number_fn"):
            self.records.number_fn = self._numbered
        if hasattr(self.records, "scope_fn"):
            self.records.scope_fn = self._scope_columns
            self.records.limit_fn = partial(limitsmod.of_new, self)
        if hasattr(self.records, "assignee_fn"):
            self.records.assignee_fn = self.named_assignee
        self._indexed_types: dict[str, str] = {}
        self._keys: dict[str, str] = {}  # record ref -> its key, once read: only a type's own, which never changes

    def _asks_the_hub(self, pack: packmod.Pack) -> None:
        pack.skills_fn = self.skills_now
        pack.actions_fn = self.own_action_keys
        pack.own_params_fn = self.own_action_params
        pack.types_fn = self.type_ids
        pack.made_fn = self._made_rows

    def _type_key(self, rtype: str, rec: dict | None = None) -> str | None:
        """The key of a type's records (ENG), for the record store to number them by: the type's own, or for a type
        keyed from a record (``key = { from = ... }``) the code of the record ``rec`` points at (WEB). None: the type
        keys none, or ``rec`` points at no record that has a code."""
        rt = self.record_type_for_reading(rtype)
        if rt is None:
            return None
        return (self.scope_code(rt, rec) if rec else None) if rt.key_from else rt.key

    def scope_code(self, rt: schema.RecordType, rec: dict) -> str | None:
        """The code of the record a type keyed from one (``key = { from = "client.code" }``) points at, as ``rec``
        names it: what starts its key. None: it points at no record, or the record holds no code. A type keyed from its
        owner (``key = { from = "owner" }``) takes the code of the nearest owner up the chain that has one: the root's."""
        if rt.key_from.get("owner"):
            found = self.owner_scope(rec, rt.key_from.get("code"), rt)
            if found is None:
                return None
            _, scope, srt = found
            code = schema.first(scope, (srt.field(rt.key_from["code"]) if rt.key_from.get("code") else srt.code_field)["path"])
            return code if isinstance(code, str) and code else None
        ref = self.resolve_ref(schema.ref_of(schema.first(rec, rt.key_from["path"])))
        scope = self.records.read(*ref.split("/", 1)) if ref else None
        srt = self.record_type_for_reading(ref.split("/", 1)[0]) if ref else None
        field = srt.code_field if srt is not None else None
        code = schema.first(scope, field["path"]) if scope and field else None
        return code if isinstance(code, str) and code else None

    def _scoped_key(self, rt: schema.RecordType, rec: dict) -> None:
        """A record of a type keyed from a record is refused when the one it points at holds no code to key it by, and has none
        made for it (``_give_code``)."""
        if rt.key_from and not self.scope_code(rt, rec) and not self._give_code(rt, rec):
            f = rt.field(rt.key_from["field"])
            raise Invalid(f"{f['label']} has no code yet, so {schema.a_an(schema.mid_sentence(rt.label))} cannot be keyed by it: give it one "
                          f"first", [f"{f['label']}: it has no code to key {schema.a_an(schema.mid_sentence(rt.label))} by"])

    def _number_of(self, rtype: str, rec: dict) -> str | None:
        """A record's own number ([number]: INV-2026-0012), or None: its type numbers none, or it has none yet."""
        rt = self.record_type_for_reading(rtype)
        n = (rt.number if rt is not None else None) or {}
        v = schema.first(rec, n["path"]) if n else None
        return v if isinstance(v, str) and v else None

    def _numbered(self, rtype: str, rec: dict) -> tuple[str, str] | None:
        """A record's own number and the series it is in: the type that numbers (``[number]`` is fixed, so it is the
        top of the record's chain; the types under it number in its series), and for a scoped series the record that
        scopes it (``Account|Book/7f3a``). A number is unique within its series."""
        v = self._number_of(rtype, rec)
        if not v:
            return None
        rt = self.record_type_for_reading(rtype)
        scope = self._number_scope(rt, rec)
        return v, self.root_of(rt) + (f"|{scope}" if scope else "")

    def _number_scope(self, rt, rec: dict | None) -> str | None:
        """The record whose series a record of a scoped type (``[number] scope``) is numbered in, as ``Type/id`` of
        its own type, so the forms naming it by a type above it share one series. None: the type is not scoped, or
        the record names none."""
        n = (rt.number if rt is not None else None) or {}
        ref = schema.ref_of(schema.first(rec, n["scope_path"])) if n.get("scope") and rec else None
        return (self.resolve_ref(ref) or ref) if ref else None

    def _keys_ready(self) -> None:
        """Records made before records had keys are given theirs, once, oldest first; numbered records kept before
        numbers were kept with their series are given theirs."""
        if hasattr(self.records, "give_keys") and not self.db.get_setting("records_keyed"):
            with self.db:
                self.records.give_keys()
                self.db.set_setting("records_keyed", 1)
        if hasattr(self.records, "give_series") and not self.db.get_setting("records_series"):
            with self.db:
                self.records.give_series()
                self.db.set_setting("records_series", 1)

    def _scopes_ready(self) -> None:
        """Every row of a scoped type has its scope columns before anyone is served from them. A list is filtered on
        the ``scope`` column (``Reach.filter``), and a row that lacks it reads as open, so a type put in force by any
        way that does not go through ``approve`` (a module installed or upgraded, a pack upgrade, a start after the
        types changed under a stopped hub) must have its rows given theirs first: ``give_scopes``, in the caller's
        transaction. The plan the columns were last written for is kept (``records_scoped``), so this is one setting
        read when nothing changed. Who has each record and who asked for it are looked at with it (``_assignees_ready``,
        ``_reporters_ready``)."""
        self._assignees_ready()
        self._reporters_ready()
        if not hasattr(self.records, "give_scopes"):
            return
        self._limits_as_said()   # (first: what is limited by its own fields has its mark given with the others)
        self._limits_ready()
        kept, stamp = self.db.get_setting("records_scoped") or "", reachmod.plan_stamp(self)
        if kept == stamp:
            return
        with self.db:
            if kept != reachmod.stamp_before(self):
                self.records.give_scopes()
            older = self.db.records.update({"type": {"$in": sorted(reachmod.plan_of(self).scopes)}, "scope_closed": {"$exists": True}},
                                           {"$unset": dict.fromkeys(reachmod.BEFORE, "")}, many=True)
            self.db.set_setting("records_scoped", stamp)
        if older and not self.db.in_transaction():
            self.db.drop_indexes("records", "scope_members", "scope_roles")

    def resolve_ref(self, ref: str | None) -> str | None:
        """The record a reference names, as ``Type/id`` of its own type: one naming a type above it (``Party/7f3a``
        for a person) finds the record of that id in the type's family. None: there is none."""
        return self.resolve_record(ref)[0]

    def resolve_record(self, ref: str | None) -> tuple[str | None, dict | None]:
        """``resolve_ref`` and the record it found, so a caller that reads it next does not read it twice: ``(ref, record)``,
        or ``(None, None)`` when there is none."""
        if not isinstance(ref, str) or "/" not in ref:
            return None, None
        t, rid = ref.split("/", 1)
        if (rec := self.records.read(t, rid)) is not None:   # almost always: only one that isn't there needs the types under it
            return f"{rec['resourceType']}/{rid}" if t in self.split_types() else ref, rec
        for k in self.family(t):
            rec = self.records.read(k, rid) if k != t else None
            if rec is not None:
                return f"{k}/{rid}", rec
        return None, None

    @property
    def given(self):
        """Which records are with whom, and the notice that tells a person one was given to them (``nova/given.py``)."""
        from .given import given_of
        return given_of(self)

    @property
    def following(self):
        """Who follows which record, and the notices that tell them (``nova/following.py``)."""
        from .following import following_of
        return following_of(self)

    def key_of(self, ref: str | None) -> str | None:
        """A record's key (ENG-12): its type's key and its number among that type's records. None: there is no such
        record, or its store keeps no keys."""
        if not ref:
            return None
        key = self._keys.get(ref)
        if key is None:
            row = self.db.records.find_one({"_id": ref}, fields=["key"])
            key = (row or {}).get("key")
            rt = self.record_type_for_reading(ref.split("/", 1)[0]) if key else None
            if key and rt is not None and not rt.key_from:  # a key from a record changes when it moves to another
                if len(self._keys) > 50000:
                    self._keys.clear()
                self._keys[ref] = key
        return key

    def organization_code(self) -> str:
        """The organization's short code: its mark, and the start of the key of work on no record (HFM-12). A policy owner
        may set it on the organization settings page; else the initials of its name."""
        p = self.organization
        return p.get("code") or initials(p.get("name", ""))

    def item_key(self, iid: str, member: dict | None = None, reach=None) -> str:
        """A work item's key: the key of the record it is about (ENG-12, the same for every piece of work on that
        return), or, for work on no record, the organization's code and the item's number (HFM-12). So too, for ``member``, work on one that they
        may not open: a record's key says what kind of record it is."""
        row = self.db.items.get(iid)   # by id: a page that lists many reads each once (``Store.reads_once``)
        if not row:
            return f"{self.organization_code()}-?"
        run = self.db.runs.get(row["run_id"]) if row.get("run_id") else None
        return self.key_of(self.ref_told(member, (run or {}).get("record"), reach)) or f"{self.organization_code()}-{row['n']}"

    def type_keys(self) -> dict[str, str]:
        """Every key a type has or had: {key: the type's label}. A key once given to a type's records is that type's
        for good, even once the type is retired."""
        out = {k: "" for k in (str(i)[4:] for i in self.db.counters.distinct("_id") if str(i).startswith("key:"))}
        for rt in self.record_types().values():
            if rt.key:  # none: its keys are its scope records' codes, which are claimed with them
                out[rt.key] = rt.label
        return out

    def find_listed(self, member: dict | None, text: str) -> dict | None:
        """What :meth:`find_key` finds, for a search or a picker: nothing for a record that is put aside (``is_gone``), whose key
        opens it at its own address only."""
        got = self.find_key(member, text)
        return None if got and got.get("ref") and self.gone_among([got["ref"]]) else got

    def find_key(self, member: dict | None, text: str, *, reach=None) -> dict | None:
        """What a key names, for a member who may see it: ``{"key", "ref"}`` for a record (ENG-12, in any case, with
        or without spaces around it; the key a record had before it was converted into another type, or moved to
        another scope that keys it otherwise, finds the record it became), ``{"key", "ref", "number"}`` for a record by its own number (``[number]``: INV-2026-0012),
        ``{"key", "item"}`` for work on no record, or on one the member may not open, by the organization's code and its number (HFM-40). None: the text names
        nothing, or the member may not see what it names (told no more than that nothing has it: a record out of their
        reach under scopes is answered exactly as a key nothing has). ``member`` None: the hub's own lookup, unchecked.
        ``reach``: the member's reach, when the caller looks up several."""
        m = KEY_TEXT.fullmatch(text or "")
        reach = reach if reach is not None or member is None else self.reach(member)
        if m:
            asked = key = f"{m.group(1).upper()}-{int(m.group(2))}"
            seen = set()
            while key not in seen and len(seen) < 64:  # converted or moved, and again: each names the key it gave
                seen.add(key)
                row = self.db.records.find_one({"key": key}, fields=["_id"])
                if row:
                    if not self._may_find(member, row["_id"].split("/", 1)[0], ref=row["_id"], reach=reach):
                        return None
                    return {"key": key, "ref": row["_id"], **({"was": asked} if key != asked else {})}
                ev = self.db.events.find_one({"action": {"$in": list(KEYED_BY)}, "data.from_key": key}, sort=[("seq", -1)])
                if not ev or not (ev.get("data") or {}).get("key"):
                    break
                key = ev["data"]["key"]
        number = (text or "").strip()
        if 0 < len(number) <= 60 and schema.NUMBER_TEXT.fullmatch(number) and any(c.isdigit() for c in number):
            for row in self.there_among(self.db.records.find({"number": {"$in": sorted({number, number.upper()})}},
                                                             sort=[("type", ASC)], limit=10, fields=["_id", "key", "number"])):
                rtype = row["_id"].split("/", 1)[0]
                rt = self.record_type_for_reading(rtype)
                # a scoped type's number names one record only within its scope: its key finds it, not that
                if rt is not None and rt.number and not rt.number.get("scope") \
                        and self._may_find(member, rtype, rt.field(rt.number["field"]), ref=row["_id"], reach=reach):
                    return {"key": row.get("key") or row["number"], "ref": row["_id"], "number": row["number"]}
            got = self._find_identifier(member, number, reach=reach)
            if got:
                return got
        if not m or m.group(1).upper() != self.organization_code():
            return None
        item = self.db.items.find_one({"n": int(m.group(2))})
        run = self.db.runs.find_one({"_id": item["run_id"]}) if item and item.get("run_id") else None
        if not item or not run or self.ref_told(member, run.get("record"), reach):  # work on a record goes by the record's key, not this one
            return None
        if member is not None and not visibility.may_see_item(self, member, item, run):
            return None
        return {"key": asked, "item": item["id"]}

    def _find_identifier(self, member: dict | None, text: str, *, reach=None) -> dict | None:
        """``{"key", "ref", "identifier"}`` for the record a field marked ``identifier`` names (a document's number,
        SOP-014, in any case): of several (a number used again once its document was withdrawn), the one changed last
        that the member may find. None: no such record they may find."""
        fields = [(rt.id, f) for rt in self.record_types().values() for f in rt.fields if f.get("identifier")]
        if not fields:
            return None
        said = sorted({text, text.upper()})
        rows = self.db.records.find({"$or": [{"type": t, f"data.{f['path']}": {"$in": said}} for t, f in fields]},
                                    sort=[("updated_at", -1)], limit=20,
                                    fields=["_id", "key", "type", *sorted({f"data.{f['path']}" for _, f in fields})])
        for row in self.there_among(rows):
            for t, f in fields:
                v = schema.first(row.get("data") or {}, f["path"])
                if t == row.get("type") and v in said and self._may_find(member, t, f, ref=row["_id"], reach=reach):
                    return {"key": row.get("key") or v, "ref": row["_id"], "identifier": v}
        return None

    def names_starting(self, member: dict | None, text: str, limit: int = 10) -> list[dict]:
        """The records named by a key, an own number or an identifier that starts with ``text`` (SOP-11 for SOP-110,
        WI-2 for WI-210; in any case), for a member who may be told what each names: ``[{"name", "key", "ref"}]``, the
        shortest name first, then in their order (WI-21 before WI-210, SOP-110 before SOP-115), at most ``limit``. Each
        is what :meth:`find_key` makes of that name, so it names the record ``[[name]]`` links, and only what that would
        tell the member. Words (no digit or hyphen in them, or a space) start no name here: they are searched for."""
        said = (text or "").strip()
        if not (0 < len(said) <= 60 and schema.NUMBER_TEXT.fullmatch(said) and re.search(r"[0-9-]", said)):
            return []
        start = re.escape(said)
        types = self.record_types()
        reach = self.reach(member) if member is not None else None
        keyed = sorted(t for t in types if self._may_find(member, t))
        numbered = sorted(t for t, rt in types.items() if rt.number and not rt.number.get("scope")
                          and self._may_find(member, t, rt.field(rt.number["field"])))
        named = [(t, f) for t, rt in types.items() for f in rt.fields
                 if f.get("identifier") and "*" not in f["path"] and self._may_find(member, t, f)]
        names: set[str] = set()
        frag = self.there_filter(member, None)  # only the names of records they may reach, and none put aside

        def shortest(flt: dict, field: str) -> None:  # the first ``limit`` by length, then as written
            n = f"${field}"
            flt = {"$and": [flt, frag]}
            names.update(r["n"] for r in self.db.records.aggregate([
                {"$match": flt},
                {"$project": {"n": n, "len": {"$cond": [{"$eq": [{"$type": n}, "string"]}, {"$strLenCP": n}, 999]}}},
                {"$sort": {"len": 1, "n": 1}}, {"$limit": limit}]) if isinstance(r.get("n"), str))
        if keyed:  # a key is written in capitals (ENG-12): its index finds those that start so
            shortest({"key": {"$regex": "^" + re.escape(said.upper())}, "type": {"$in": keyed}}, "key")
        if numbered:
            shortest({"number": {"$regex": "^" + start, "$options": "i"}, "type": {"$in": numbered}}, "number")
        for t, f in named:  # as find_key reads it: the field's first value
            shortest({"type": t, f"data.{f['path']}": {"$regex": "^" + start, "$options": "i"}}, f"data.{f['path']}")
        out, refs = [], set()
        for name in sorted(names, key=lambda n: (len(n), n.upper(), n)):
            got = self.find_key(member, name, reach=reach)
            if got and got.get("ref") and got["ref"] not in refs:
                refs.add(got["ref"])
                out.append({"name": name, "key": got["key"], "ref": got["ref"]})
                if len(out) >= limit:
                    break
        return out

    def names_of(self, rt: schema.RecordType, rec: dict) -> list[str]:
        """What people name a record by, besides its title: its key (ENG-12), its own number (``[number]``) and its
        identifier fields' values (a document's number). ``[[...]]`` with any of them links it."""
        out = [(rec.get("meta") or {}).get("key")]
        nf = rt.field(rt.number["field"]) if rt.number else None
        if nf:
            out.append(schema.first(rec, nf["path"]))
        out += [v for f in rt.fields if f.get("identifier") for v in schema.get(rec, f["path"])]
        return [str(v).strip() for v in out if isinstance(v, str) and v.strip()]

    def _may_find(self, member: dict | None, rtype: str, field: dict | None = None, *, ref: str | None = None,
                  reach=None) -> bool:
        """Whether a member may be told which record a key or a number names: they read records of its type (and the
        field the number is in, when that has a class of its own) and, of the record ``ref`` a lookup found, it is in
        their reach under scopes (without ``ref``: of the type's records at large, as a name's start asks)."""
        if member is None:
            return True
        if not self.allowed(member, "view", ("type", rtype)):
            return False
        if ref is not None and (reach if reach is not None else self.reach(member)).keeps_from(ref):
            return False
        return not (field or {}).get("data_class") or self.allowed(member, "view", ("scheme", field['data_class']))

    SEARCH_INDEX = "w1"  # bump when the words a record is found by are built differently: every record is redone

    def _search_stamp(self, rt) -> str:
        """What a record's search words were built from: the index's version, its type's classed fields and those no search looks in
        (a type with none of the second has the stamp it had before there were any: its records are not redone)."""
        import hashlib
        classed = sorted((f["path"], f["data_class"]) for f in (rt.classed_fields if rt is not None else []))
        silent = sorted(f["path"] for f in (rt.unsearched if rt is not None else []))
        of = [classed, silent] if silent else classed
        return self.SEARCH_INDEX + ":" + (hashlib.sha1(json.dumps(of, default=decimals.jsonable).encode()).hexdigest()[:12] if of else "")

    def searched(self, rec: dict) -> dict:
        """What of a record a search looks in: the record without the fields of its type that say ``"search": false``."""
        rt = self.record_type_for_reading(rec.get("resourceType") or "")
        return visibility.strip(rec, rt.unsearched) if rt is not None else rec

    def _search_parts(self, rec: dict):
        """A record as each reader sees it, for its search words (``LocalRecordStore.parts_fn``)."""
        rt = self.record_type_for_reading(rec.get("resourceType") or "")
        classed = rt.classed_fields if rt is not None else []
        if not classed:
            return [], self._search_stamp(rt)
        parts = [("_", visibility.strip(rec, classed))]
        for dc in sorted({f["data_class"] for f in classed}):
            parts.append((dc, visibility.strip(rec, [f for f in classed if f["data_class"] != dc])))
        return parts, self._search_stamp(rt)

    def _search_ready(self, types) -> None:
        """Before a search: the records of these types are indexed by their type as it is now (a type whose fields' classes changed
        since, or what it keeps out of a search, has its records' words rewritten, once)."""
        if not hasattr(self.records, "reindex"):
            return
        for t in types:
            stamp = self._search_stamp(self.record_type_for_reading(t))
            if self._indexed_types.get(t) != stamp:
                self.records.reindex(t, stamp)
                self._indexed_types[t] = stamp

    def install(self, pack_name: str) -> None:
        """Install an organization pack into an empty hub: roles, data classes, grants, members, and the first version of
        every definition (record types, views, skills, blocks, workflows), its own and its modules'."""
        if self.db.get_setting("pack"):
            raise HubError("this database already has an organization installed")
        # one snapshot of the folder: what is loaded here, installed, named on the track and kept is the same bytes
        source = packmod.find(pack_name)
        try:
            folder, files = overlay_store.read_folder(source)
        except overlay_store.Refused as exc:
            raise Invalid(str(exc)) from None
        where = self._unpack(folder, files)
        taken = self._modules_taken(where)
        self.pack = self._load_staged(where, modules_at={mid: at for mid, (_, at) in taken.items()})
        if strange := [m.id for m in self.pack.modules if m.id not in taken]:  # (never found by a path: only by its name)
            raise Invalid(f"this Nova does not come with the module{'s' if len(strange) > 1 else ''} {', '.join(strange)}")
        if old := packmod.too_old(self.pack, {m.id: m.version for m in self.pack.modules}):
            raise Invalid(f"the organization pack {self.pack.id} builds on {', '.join(old)}")
        self._defs_reset()
        self._subjects()
        p = self.pack
        installer = {"id": f"pack:{p.id}", "kind": "installer"}
        with self._definitions_change():
            self.db.set_setting("pack", str(source))  # where the overlay came from
            kept = overlay_store.keep(self.db, folder, files, p.version, installer["id"])
            self.db.set_setting(overlay_store.IN_FORCE, kept)
            self.db.del_setting(overlay_store.CANDIDATE)
            self.db.set_setting("organization", p.organization)
            if "blank_kinds" not in p.organization:   # a new organization starts on the OpenDocument blanks; an older one
                local = self.db.get_setting("organization_local", {}) or {}   # without the key keeps reading office_format
                self.db.set_setting("organization_local", {**local, "blank_kinds": list(self.BLANK_DEFAULTS["opendocument"])})
            self.db.set_setting("pack_config", self._pack_config(p))
            root = self.track.append(installer, "organization.installed", f"organization:{p.organization['id']}",
                                     data={"pack": p.id, "name": p.organization.get("name"), "version": p.version,
                                           "pack_py_sha256": p.module_sha256, "digest": p.digest, "files": kept,
                                           "folder": folder,
                                           "unread": web_access.unread_list(p),
                                           "modules": [m.id for m in p.modules]})
            self.db.set_setting("modules", [m.id for m in p.modules])  # installed with the organization: they are its
            self.db.set_setting("connectors", [c.id for c in p.connectors])  # attached by the overlay, from outside
            # an organization that starts on this version has nothing an older one left: its upgrades are done
            self.db.set_setting("pack_upgrades_done", list(p.upgrades))
            self.db.set_setting(self.MAKING_TOLD, {"at": utcnow(), "types": []})
            # the load order: the modules, each after the ones it builds on (``requires``), then the connectors the
            # overlay attaches, then the organization (the base organization with its overlay) last, so it may replace a
            # module's definition by id
            ordered = self._after_what_they_build_on(p.modules)
            mroots, croots = {}, {}
            for m in ordered:
                mroot = mroots[m.id] = self.track.append(installer, "module.installed", f"module:{m.id}", cause=root,
                                          data={"module": m.id, "version": m.version,
                                                "pack_py_sha256": m.module_sha256, "digest": m.digest,
                                                **self._keep_module(m.id, taken[m.id][0], m.version, installer["id"]),
                                                "unread": web_access.unread_list(m)})
                self._install_part(installer, m, m.id, mroot)
            for c in p.connectors:  # a connector's files are digested as a module's are: they run only as reviewed
                croot = croots[c.id] = self.track.append(installer, "connector.installed", f"connector:{c.id}",
                                                         cause=root, data={"connector": c.id, "version": c.version,
                                                                           "pack_py_sha256": c.module_sha256,
                                                                           "digest": c.digest,
                                                                           "unread": web_access.unread_list(c)})
                self._install_part(installer, c, c.id, croot)
            self._install_part(installer, p, "", root, views=True)
            if not (p.requires_by or p.access):   # an overlay that brings no module and no lists: it says nothing of what every organization has
                for m in ordered:
                    self._start_with(installer, m, mroots[m.id])
            self.keep_sponsors_group()
            for m in sorted(p.members, key=lambda m: m.get("kind", "person") != "person"):
                if m.get("sponsor") == self.FIRST_OWNER:   # made with the first owner (``make_first_owner``)
                    continue
                if m.get("owner"):   # in it from the start, as a first owner is
                    m = {**m, "roles": list(dict.fromkeys([*m.get("roles", []), SPONSORS]))}
                self._create_member(installer, m, cause=root)
                if m.get("owner"):
                    self.authz.write([("organization:main", "owner", member_ref(m["id"]))])
            # every part's types first: a part's type may extend another's, and each is checked with all in
            self._install_types(installer, [*((m, m.id) for m in ordered), *((c, c.id) for c in p.connectors),
                                            (p, "")], root)
            for m in ordered:
                self._install_definitions(installer, m, m.id, root, types=False)
            for c in p.connectors:  # after the modules they work on
                self._install_definitions(installer, c, c.id, root, types=False)
            self._install_definitions(installer, p, "", root, types=False)
            # what the modules add to types, views and workflows they do not own, as ``install_module`` puts it in for
            # one installed alone: after every part's own definitions (what each adds to is then in), each module after
            # the ones it builds on, under its own install event
            self._defs_reset()
            for m in ordered:
                self._install_extensions(installer, m, mroots[m.id])
            for c in p.connectors:
                self._install_extensions(installer, c, croots[c.id])
            self._defs_reset()
            self._check_codes([*ordered, *p.connectors, p])
            self._modules_changed()
            if self._view_type_ready():
                self.db.set_setting(self.VIEWS_CARRIED, {"at": utcnow(), "views": 0, "waiting": {}})   # none from before
            self.keep_groups()   # one record for each group the organization and its modules define, and what else Nova keeps itself
            self.keep_shipped(strict=True, cause=root)   # then the records its files and its modules' ship, which may point at those
        self._modules_noted()

    def _modules_taken(self, overlay: Path) -> dict[str, tuple[list, Path]]:
        """One snapshot of each module an overlay names, for its installation: ``{id: (its files, where they are unpacked)}``.
        One that did not come with this Nova is left out, for loading the overlay to say so."""
        try:
            named = packmod.modules_named(overlay)
        except Exception:  # noqa: BLE001 - loading the overlay says what is wrong
            return {}
        out = {}
        for mid in named:
            try:
                source = self._module_on_disk(mid)
                if source is not None:
                    files = module_store.read_folder(source, mid)
                    out[mid] = files, self._unpack(mid, files, module_store)
            except (ValueError, OSError) as exc:
                raise Invalid(str(exc)) from None
        return out

    def brought_with(self, m: packmod.Pack) -> tuple[OfferedModule, packmod.Pack] | None:
        """The connector an upgrade to ``m`` installs with it, so that nobody loses editing, as ``(what is offered of it, it)``,
        read and not run: ``m`` needs an editor (``editor_for``) and the version in force said no such thing (it edited by
        itself), nothing else installed edits, and a connector that comes with Nova edits those files and names a variable of
        the server, set here, as the sign that its service is in use (``editor.in_use_env``). None otherwise."""
        need = set(m.organization.get("editor_for") or [])
        old = next((x for x in self.pack.modules if x.id == m.id), None)
        if m.kind != "module" or not need or old is None or old.organization.get("editor_for"):
            return None
        if any(hooks.part_of(key) != m.id for key, _ in hooks.editors(self.pack)):
            return None
        for cid in connectors.shipped():
            if cid in self.installed_modules() or self._module_id_taken(cid):
                continue
            try:
                offered, c = self._module_target(cid)
            except (FileNotFoundError, ValueError):
                continue
            editor = c.organization.get("editor") or {}
            if need & set(editor.get("extensions") or []) and os.environ.get(editor.get("in_use_env") or "", "").strip():
                return offered, c
        return None

    def approve_module_code(self, actor: dict, name: str, seen: str = "") -> dict:
        """A policy owner signs that they reviewed the version of a module there is to put in force (``offered_module``; else the
        one in force): its code (pack.py runs in the hub, with the hub's powers) and its definitions, by one hash over every
        file. A module is installed or upgraded only by a second policy owner, after this review: no one person brings code or
        definitions into force alone. ``seen``: the digest of what they were shown."""
        if actor.get("kind") != "person":
            raise Denied("module code is reviewed by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "review module code")
        if not wfmod.ID.fullmatch(name or ""):
            raise Invalid("name a module in the modules directory (letters, digits and dashes), not a path")
        try:
            m = packmod.load_module(str(self._module_look(name).folder), run_code=False)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        self._check_seen(m, seen)
        self._check_shipped(m, self.module_plan(name, m)["records_refused"])
        brought = self.brought_with(m)
        with self.db:
            if brought:   # one review covers what one approval puts into force
                c = brought[1]
                also = {"module": c.id, "version": c.version, "digest": c.digest, "pack_py_sha256": c.module_sha256}
                self.track.append(actor, "module.code_approved", f"module:{c.id}", data={**also, "with": m.id},
                                  signed={**also, "meaning": f"I have reviewed the {c.organization.get('name', c.id)} "
                                                             f"connector, version {c.version}, installed with the {m.id} "
                                                             f"module: its code and its definitions"})
            data = {"module": m.id, "version": m.version, "digest": m.digest, "pack_py_sha256": m.module_sha256}
            seq = self.track.append(actor, "module.code_approved", f"module:{m.id}", data=data,
                                    signed={**data, "meaning": f"I have reviewed the {m.organization.get('name', m.id)} "
                                                               f"{m.kind}, version {m.version}: its code and its "
                                                               f"definitions"})
            if not self._digest_ok(self._module_digest(m.id), m):
                name = m.organization.get("name", m.id)
                self._tell_approvers(actor, seq, set(self.module_code_reviewers(m.id, m)),
                                     f"The {name} {m.kind} waits for a second policy owner",
                                     [notices.who(actor), f" reviewed the {name} {m.kind}, version {m.version}. A policy owner who did not review it "
                                      "puts it into force (or leaves it) on its page under Modules."], f"/modules/{m.id}", waits=f"module:{m.id}")
        return {"module": m.id, "version": m.version, "digest": m.digest}

    # ------------------------------------------------------------------ connectors
    # What the overlay attaches from outside (``nova/connectors.py``). Installed with the organization; its files then run
    # only as signed in. A change on disk is reviewed by one policy owner and put into force by another, as a module's
    # is (``nova overlay status|review|upgrade`` do it for the overlay and each connector it attaches).
    CONNECTOR_EVENTS = ("connector.installed", "connector.upgraded")

    def _connector_in_force(self, cid: str) -> dict:
        """What the newest sealed install or upgrade of a connector signed: version, digest, pack_py_sha256."""
        rows = self.track.trusted({"action": {"$in": list(self.CONNECTOR_EVENTS)}, "subject": f"connector:{cid}"},
                                  sort=[("seq", DESC)], limit=1)
        return dict(rows[0]["data"]) if rows else {}

    def connector_code_reviewers(self, cid: str, p: packmod.Pack) -> list[str]:
        rows = self.track.trusted({"action": "connector.code_approved", "subject": f"connector:{cid}",
                                   "data.digest": {"$in": self._digests_of(p)}})
        return sorted({r["actor"] for r in rows})

    def _never_installed(self) -> list[str]:
        """The connectors the overlay names that were never installed here (they are left out until one is)."""
        have = set(self.db.get_setting("connectors", []) or [])
        return [cid for cid in self.connector_problems if cid not in have]

    def _named_waiting(self) -> list[str]:
        """The connectors the overlay reviewed or waiting (``overlay_to_review``) names that the one in force does not:
        reviewed along with it, and installed once it is in force."""
        if not isinstance(self.pack, packmod.Pack) or self._files_named() is None:
            return []
        try:
            look = self.overlay_to_review(in_force=True).pack
        except (ValueError, OSError, HubError):
            return []
        have = {c.id for c in self.pack.connectors} | set(self._never_installed()) | \
            set(self.db.get_setting("connectors", []) or [])
        return [c.id for c in look.connectors if c.id not in have]

    def connector_status(self) -> list[dict]:
        """For ``nova overlay status``: each connector the overlay attaches, as it is on disk against what was put into
        force (version, digests, whether it changed, whether it runs, who reviewed the files on disk)."""
        out = []
        waiting = self._named_waiting()
        for cid in sorted([*self._never_installed(), *waiting]):  # named by the overlay, nobody put it into force yet
            try:
                disk = connectors.load_connector(cid, run_code=False)
            except (FileNotFoundError, ValueError) as exc:
                out.append({"id": cid, "problem": str(exc), "changed": True, "running": False, "reviewed_by": [],
                            "installed": False, "waiting": cid in waiting})
                continue
            out.append({"id": cid, "version": disk.version, "digest": disk.digest, "in_force": None, "changed": True,
                        "running": False, "installed": False, "waiting": cid in waiting,
                        "needs": [r for r in disk.requires if r not in self.installed_modules()],
                        "problem": self.connector_problems.get(cid) or
                        ("named by the overlay waiting to be put into force" if cid in waiting else None),
                        "reviewed_by": self.connector_code_reviewers(cid, disk)})
        for c in list(self.pack.connectors if self.pack else []):
            force = self._connector_in_force(c.id)
            try:
                disk = connectors.load_connector(c.dir, run_code=False)
            except (FileNotFoundError, ValueError) as exc:
                out.append({"id": c.id, "problem": str(exc), "changed": True, "running": False, "reviewed_by": []})
                continue
            out.append({"id": c.id, "version": disk.version, "in_force_version": force.get("version"),
                        "digest": disk.digest, "in_force": force.get("digest"),
                        "changed": not self._digest_ok(force.get("digest"), disk),
                        "running": c.id not in self.connector_problems,
                        "problem": self.connector_problems.get(c.id),
                        "reviewed_by": self.connector_code_reviewers(c.id, disk)})
        return out

    def approve_connector_code(self, actor: dict, cid: str) -> dict:
        """A policy owner signs that they reviewed a connector as it is on disk: its code and its definitions, by one
        hash over every file. It is put into force only by a second policy owner."""
        if actor.get("kind") != "person":
            raise Denied("connector code is reviewed by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "review connector code")
        c = next((x for x in (self.pack.connectors if self.pack else []) if x.id == cid), None)
        if c is None and cid not in self._never_installed() and cid not in self._named_waiting():
            raise Invalid(f"the overlay does not attach a connector {cid}")
        try:
            disk = connectors.load_connector(c.dir if c is not None else cid, run_code=False)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        data = {"connector": disk.id, "version": disk.version, "digest": disk.digest,
                "pack_py_sha256": disk.module_sha256}
        self._check_shipped(disk, self.shipped_refused(disk, list(self._module_definitions(disk)))[0])
        with self.db:
            self.track.append(actor, "connector.code_approved", f"connector:{disk.id}", data=data,
                              signed={**data, "meaning": f"I have reviewed the {disk.organization.get('name', disk.id)} "
                                                         f"connector, version {disk.version}: its code and its "
                                                         f"definitions"})
        return data

    @upgrades.one_step
    def install_connector(self, actor: dict, cid: str, alone: str = "") -> dict:
        """Put a connector the overlay names, and nobody installed here, into force: another policy owner must have
        reviewed exactly its files, and the modules it needs must be installed. Its definitions arrive active, signed
        by the person installing it, as with the organization."""
        if actor.get("kind") != "person":
            raise Denied("a connector is installed by a person")
        self.require(actor, "policy_owner", "organization:main", "install connectors")
        if cid not in self._never_installed():
            raise Invalid(f"the overlay names no connector {cid} that is waiting to be installed")
        try:
            read = connectors.load_connector(cid, run_code=False)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        absent = [r for r in read.requires if r not in self.installed_modules()]
        if absent:
            raise Invalid(self.connectors_wait({cid: absent}))
        extra = self._review_alone(actor, self.connector_code_reviewers(cid, read), alone)
        if extra is None:
            raise Denied(f"the {cid} connector as it is on disk has not been reviewed by another policy owner: one "
                         f"of them reviews it first (nova overlay review)")
        try:
            new = connectors.load_connector(cid, expect_sha256=read.module_sha256, expect_digest=read.digest)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        with self._definitions_change():
            self._attach(new)
            self.db.set_setting("connectors", [*(self.db.get_setting("connectors", []) or []), cid])
            root = self.track.append(actor, "connector.installed", f"connector:{cid}",
                                     data={"connector": cid, "version": new.version,
                                           "pack_py_sha256": new.module_sha256, "digest": new.digest,
                                           "unread": web_access.unread_list(new), **extra},
                                     signed={"connector": cid, "version": new.version,
                                             "meaning": (self._alone_meaning if extra else str)(
                                                 f"I install the {new.organization.get('name', cid)} connector"),
                                             "pack_py_sha256": new.module_sha256})
            self._install_part(actor, new, cid, root)
            self._install_types(actor, [(new, cid)], root, joins=True)
            self._install_definitions(actor, new, cid, root, types=False)
            self._defs_reset()
            self._install_extensions(actor, new, root)
            self._defs_reset()
            self._check_codes([new])
            self._scopes_ready()
            reach = self.reach_sweep(actor, f"the {cid} connector was installed")
            self.connector_problems.pop(cid, None)
            self.keep_groups()   # the groups it brings
        return {"connector": cid, "version": new.version, "unread": web_access.unread_list(new), **reach}

    def _attach(self, c: packmod.Pack) -> None:
        """A connector goes into the organization as this change has it; refused in words where it does not fit."""
        try:
            connectors.add_connector(self.pack, c)
        except ValueError as exc:
            raise Invalid(str(exc)) from None

    @upgrades.one_step
    def upgrade_connector(self, actor: dict, cid: str, alone: str = "") -> dict:
        """Put a connector as it is on disk into force: another policy owner must have reviewed exactly these files.
        Its code runs from now on and its definitions are in force, what the organization changed itself excepted
        (``nova/upgrades.py``); a new role or data class is added and its grants given."""
        if actor.get("kind") != "person":
            raise Denied("a connector is upgraded by a person")
        self.require(actor, "policy_owner", "organization:main", "upgrade connectors")
        old = next((x for x in (self.pack.connectors if self.pack else []) if x.id == cid), None)
        if old is None:
            raise Invalid(f"the overlay does not attach a connector {cid}")
        try:
            read = connectors.load_connector(old.dir, run_code=False)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        force = self._connector_in_force(cid)
        same = self._digest_ok(force.get("digest"), read)
        if same and cid not in self.connector_problems and not self._definitions_differ(read):
            raise Invalid(f"the {cid} connector on disk is the one in force")
        extra = {}
        if not same:
            extra = self._review_alone(actor, self.connector_code_reviewers(cid, read), alone)
            if extra is None:
                raise Denied(f"the {cid} connector as it is on disk has not been reviewed by another policy owner: one "
                             f"of them reviews it first (nova overlay review)")
        try:
            new = connectors.load_connector(old.dir, expect_sha256=read.module_sha256, expect_digest=read.digest)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        have_roles = set(self.db.roles.distinct("_id"))
        have_dcs = set(self.db.data_classes.distinct("_id"))
        part = packmod.Pack(**{**new.__dict__, "roles": [r for r in new.roles if r["id"] not in have_roles],
                               "data_classes": [d for d in new.data_classes if d["id"] not in have_dcs]})
        held = {tuple(t) for t in self.authz.read()}
        with self._definitions_change():
            connectors.remove_connector(self.pack, old)
            self._attach(new)
            root = self.track.append(actor, "connector.upgraded", f"connector:{cid}",
                                     data={"connector": cid, "version": new.version,
                                           "pack_py_sha256": new.module_sha256, "digest": new.digest,
                                           "unread": web_access.unread_list(new), **extra},
                                     signed={"connector": cid, "version": new.version,
                                             "meaning": (self._alone_meaning if extra else str)(
                                                 f"I upgrade the {new.organization.get('name', cid)} "
                                                 f"connector to version {new.version}"),
                                             "pack_py_sha256": new.module_sha256})
            self._install_part(actor, part, cid, root)
            fresh = [t for t in self._grant_tuples(new) if tuple(t) not in held]
            if fresh:
                self.authz.write(fresh)
                self.track.append(actor, "grants.installed", f"module:{cid}", cause=root,
                                  data={"tuples": [list(t) for t in fresh]})
            self._defs_reset()
            says = {(kind, did): self._upgrade_says(kind, did, src, cid, self._text_last_shipped(kind, did, cid),
                                                    extends=(kind, did) in new.extensions)
                    for kind, did, src in self._module_definitions(new)}
            defs = self._new_version_in(actor, new, root, says, mid=cid, name=upgrades.CONNECTOR.format(cid) + new.version,
                                        new_note=f"Installed with the {cid} connector {new.version}")
            retyped = self._retype_upgrade(actor, new, root) if new.replaces_types else {}
            self.connector_problems.pop(cid, None)
            self._defs_reset()
            self._scopes_ready()
            reach = self.reach_sweep(actor, f"the {cid} connector was upgraded")
            self.keep_groups()
            self.keep_shipped(cause=root)   # after what Nova keeps itself, which these may point at
        return {"connector": cid, "version": new.version, **defs,
                **({"retyped": retyped} if retyped else {}), "unread": web_access.unread_list(new), **reach}

    def module_code_reviewers(self, mid: str, p: packmod.Pack) -> list[str]:
        rows = self.track.trusted({"action": "module.code_approved", "subject": f"module:{mid}",
                                   "data.digest": {"$in": self._digests_of(p)}})
        return sorted({r["actor"] for r in rows})

    def _reviewers_of_digest(self, mid: str, digest: str) -> list[str]:
        """Who reviewed the module under this digest (or one known to cover the same)."""
        aliases = self._digest_aliases()
        same = sorted({digest, aliases.get(digest, digest), *(o for o, n in aliases.items()
                                                              if n == aliases.get(digest, digest))})
        rows = self.track.trusted({"action": "module.code_approved", "subject": f"module:{mid}", "data.digest": {"$in": same}})
        return sorted({r["actor"] for r in rows})

    def _module_in_force(self, mid: str) -> dict:
        rows = self.track.trusted({"action": {"$in": ["module.installed", "module.upgraded"]}, "subject": f"module:{mid}"},
                                  sort=[("seq", DESC)], limit=1)
        return dict(rows[0]["data"]) if rows else {}

    def _module_digest(self, mid: str) -> str | None:
        """The module as last put into force, from sealed events only: an unsealed row is never a review."""
        rows = self.track.trusted({"action": {"$in": ["module.installed", "module.upgraded"]},
                                   "subject": f"module:{mid}"}, sort=[("seq", DESC)], limit=1)
        return rows[0]["data"].get("digest") if rows else None

    def _require_code_review(self, actor: dict, m: packmod.Pack, running: str | None, alone: str = "") -> dict:
        """A module as it is on disk (code and definitions) needs a review signed by a policy owner other than
        whoever puts it into force, or the organization's owner's own review, put into force alone with a reason. The
        installer (setting up a new organization from its pack) is exempt. Returns what the event carries (alone, or {})."""
        if actor.get("kind") != "person" or self._digest_ok(running, m):
            return {}
        extra = self._review_alone(actor, self.module_code_reviewers(m.id, m), alone)
        if extra is None:
            raise Denied(f"the {m.id} {m.kind} as it is on disk has not been reviewed by another policy owner: one of "
                         f"them reviews it first (Review on its modules page, or module review {m.id})")
        return extra

    @staticmethod
    def _load_reviewed(read: packmod.Pack, leave_out: dict | None = None) -> packmod.Pack:
        """Run the code of a module read from its snapshot (``_module_target``), only if the files are still the ones whose
        review was just checked, and it is not too old to be run once it is in force."""
        try:
            check_still_runs(f"the module {read.id}", read.organization.get("requires_core"))
            return packmod.load_module(str(read.dir), expect_sha256=read.module_sha256, expect_digest=read.digest,
                                       leave_out=leave_out)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None

    @upgrades.one_step
    def install_module(self, actor: dict, name: str, alone: str = "", seen: str = "", settings_seen: str | None = None) -> dict:
        """Add a module (document control, quality, product lifecycle...) to a running organization. An owner or policy
        owner does it; its definitions arrive active, signed by the person who installed it."""
        if actor.get("kind") not in ("person", "installer"):
            raise Denied("a module is installed by a person")
        if actor.get("kind") == "person":
            self.require(actor, "policy_owner", "organization:main", "install modules")
        if not wfmod.ID.fullmatch(name or ""):
            raise Invalid("name a module in the modules directory (letters, digits and dashes), not a path")
        self.sync_modules()
        if name in self.installed_modules():
            raise Invalid(f"the module {name} is already installed: upgrade it instead")
        try:  # read it, check the review, and only then run the code that was reviewed
            offered, m = self._module_target(name)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        self._check_seen(m, seen)
        if any(x.id == m.id for x in self.pack.modules):
            raise Invalid(f"the module {m.id} is already installed")
        # (a group it needs that is not here is made with it: ``_start_with``)
        missing = packmod.groups_missing(self.pack, {**{g["id"]: g for g in m.needs_groups}, **{r["id"]: r for r in self.db.roles.find({})}}, [m])
        if missing:
            raise Invalid(f"the {m.id} module needs groups of another kind than this organization has", missing)
        self._module_ready(m)
        self._settings_ready(m)
        extra = self._require_code_review(actor, m, None, alone)
        m = self._load_reviewed(m, self.pack.left_out)
        with self._definitions_change():
            self._check_settings_seen(m, settings_seen)
            root, reach = self._put_module_in(actor, m, offered, extra)
            self.module_problems.pop(m.id, None)   # (the organization's pack named it already, and nobody had installed it)
            self._modules_noted(m.id)
            self.keep_groups()   # the groups it brings
            self.keep_shipped(strict=m.id, cause=root)
        return {"module": m.id, "version": m.version, "unread": web_access.unread_list(m), **reach}

    def _module_ready(self, m: packmod.Pack) -> None:
        """Whether what a module builds on is here, running, at the version it needs, and with nothing waiting, and its id is free;
        refused in words."""
        if why := self._module_id_taken(m.id):
            raise Invalid(why)
        have = self.installed_modules()
        absent = [r for r in m.requires if r not in have]
        if absent:
            raise Invalid(f"the {m.id} {m.kind} {'needs' if m.kind == 'connector' else 'builds on'} {', '.join(absent)}: install "
                          f"{'it' if len(absent) == 1 else 'them'} first")
        stopped = [r for r in m.requires if self.module_status(r)["state"] != "running"]
        if stopped:
            raise Invalid(f"the {m.id} {m.kind} builds on {', '.join(stopped)}, which "
                          f"{'is' if len(stopped) == 1 else 'are'} installed but not running here ("
                          + "; ".join(self.module_status(r)["why"] for r in stopped) + "): fix that first")
        self._check_builds_on(m, "install")
        waiting = {r: w for r in m.requires if (w := self._waiting_from(r))}
        if waiting:  # what it adds would go on top of the version in force, and the proposal could then not be approved
            raise Invalid(f"the {m.id} module builds on {', '.join(waiting)}, whose upgrade has changes waiting for a "
                          f"policy owner to approve ("
                          + "; ".join(f"{r}: {', '.join(w)}" for r, w in waiting.items())
                          + f"): approve them first, then install {m.id}")

    def _put_module_in(self, actor: dict, m: packmod.Pack, offered: OfferedModule, extra: dict) -> tuple[int, dict]:
        """A module, read, reviewed and its code run, goes in, with the files it was read from (``offered``) kept: within the
        caller's change (``install_module``, or the upgrade of an overlay that hands definitions over to it), which then has the
        records it ships written (``keep_shipped``). Returns the event it came in with, and what ``reach_sweep`` says."""
        self._module_goes_in(m)
        mods = list(self.db.get_setting("modules", []) or [])
        self.db.set_setting("modules", mods + [m.id])
        if m.upgrades and self._handing is None:   # records an earlier install left may be there: its upgrades run again (each is
            # idempotent); what the organization's own overlay did to them before it handed them over is done
            done = list(self.db.get_setting("pack_upgrades_done") or [])
            self.db.set_setting("pack_upgrades_done", [u for u in done if u not in m.upgrades])
            again = dict(self.db.get_setting(self.UPGRADE_PROGRESS) or {})
            if any(u in again for u in m.upgrades):
                self.db.set_setting(self.UPGRADE_PROGRESS, {k: v for k, v in again.items() if k not in m.upgrades})
        root = self.track.append(actor, "module.installed", f"module:{m.id}",
                                 data={"module": m.id, **self._of_kind(m.kind), "version": m.version, "pack_py_sha256": m.module_sha256,
                                       "digest": m.digest, **self._settings_signed(m),
                                       **self._keep_module(m.id, offered.files, m.version, actor["id"], offered.package),
                                       "unread": web_access.unread_list(m), **extra},
                                 signed={"module": m.id, "version": m.version, **self._settings_signed(m),
                                         "meaning": (self._alone_meaning if extra else str)(
                                             f"I install the {m.organization.get('name', m.id)} {m.kind}"),
                                         "pack_py_sha256": m.module_sha256})
        self._prune_module(m.id)
        self._settle_approval(f"module:{m.id}")
        self._install_part(actor, m, m.id, root)
        if self._handing is None:   # (an overlay that hands over its definitions has the groups and the lists)
            self._start_with(actor, m, root)
        self._defs_reset()
        self._give_back_roles(actor, m, root)
        self._install_definitions(actor, m, m.id, root)
        self._install_extensions(actor, m, root)
        self._defs_reset()
        self._check_codes([m])
        self._scopes_ready()
        self._modules_changed()
        return root, self.reach_sweep(actor, f"the {m.id} module was installed")

    def _module_goes_in(self, m: packmod.Pack) -> None:
        """A module's code runs in the organization as this change has it; refused in words where it does not fit."""
        try:
            packmod.add_module(self.pack, m)
        except ValueError as exc:
            raise Invalid(str(exc)) from None
        self._settings_to(self.pack, m)

    def _extended_source(self, src: str, mid: str, fragment: str | None) -> str:
        """``src`` with module ``mid``'s additions replaced by ``fragment`` (or taken out, for None): the definition's
        data with each table the module added marked ``added_by`` (``nova/definitions.py``), written as JSON."""
        return definitions.extend(src, mid, None if fragment is None else remarks.raw(fragment))

    def _own_text(self, src: str, mid: str) -> str:
        """A definition's text without what modules other than ``mid`` added to it."""
        return definitions.own_without_others(src, mid).strip()

    def _with_others_additions(self, kind: str, did: str, src: str, mid: str) -> str:
        """A module's own text for a definition, with what other modules added to the one in force kept on: an upgrade
        of the owner never drops another module's fields, columns or steps."""
        row = self._active_row(kind, did)
        return definitions.keep_others(src, row["source"], mid) if row else src

    def _put_version(self, actor: dict, kind: str, did: str, source: str, note: str, module: str, cause: int,
                     action: str) -> int:
        """A new active version, in place of the active one, installed with a module (and signed by its root
        event)."""
        table, col = self.KINDS[kind]
        version = (self.db[table].max("version", {col: did}) or 0) + 1
        self.db[table].update({col: did, "status": "active"}, {"$set": {"status": "retired"}}, many=True)
        self.db[table].insert({"_id": f"{did}@{version}", col: did, "version": version, "status": "active",
                               "source": source, "author": actor["id"], "note": note, "created_at": utcnow(),
                               "approved_by": actor["id"], "approved_at": utcnow(), "module": module})
        self.track.append(actor, action, f"{kind}:{did}", cause=cause,
                          data={"version": version, "module": module, "note": note,
                                "source_sha256": hashlib.sha256(source.encode()).hexdigest()})
        self._defs_reset()
        return version

    def _remarked(self, actor: dict, kind: str, did: str, source: str, note: str, row: dict, cause: int | None) -> int:
        """A definition whose new text differs from the one in force only in its remarks or its layout (it says the same
        data): the new text is put in force as a version of its own, with no proposal and no approval, for nothing it
        does is changed. It is an event of the track (``<kind>.remarked``, sealed as the other versions are), so the
        history has every text that was in force."""
        return self._put_version(actor, kind, did, source, note[:1].upper() + note[1:], row.get("module") or "", cause,
                                 f"{kind}.remarked")

    def _active_row(self, kind: str, did: str) -> dict | None:
        if kind == "view":
            return self._view_row(did)
        table, col = self.KINDS[kind]
        return self.db[table].find_one({col: did, "status": "active"})

    def code_not_running(self, kind: str, did: str) -> str | None:
        """Why the code that came with a definition is not running, or None when it is. A skill's or block's guard
        (a hard rule on its answers) lives in the pack.py of the part that brought it: the organization pack or a
        module. That code runs only as reviewed, so while it waits for review (it changed on disk, there is no
        signed record of it, the module was left out or removed) its guards are not loaded. Whoever would take an
        answer unchecked asks this first."""
        if not self.pack:
            return None
        owner = self._owner_of(kind, did)
        if owner is None:
            return None
        if owner == "":
            part = self.pack
            if part.module is None and part.scripts is None and part.module_sha256:  # an overlay's code is its scripts
                return self.pack_problem or "the organization pack's code is not running"
            return None
        part = next((m for m in self.pack.modules if m.id == owner), None)
        if part is None:
            part = next((c for c in self.pack.connectors if c.id == owner), None)
            if part is not None and part.module is None and part.module_sha256:
                return self.connector_problems.get(owner) or f"the connector {owner} is not running"
        if part is None or (part.module is None and part.module_sha256):
            return self.module_problems.get(owner) or f"the module {owner} is not running"
        return None

    def provider_missing(self, name: str) -> str:
        """In words, why a data provider a definition names is not loaded: a module whose code is not running (named
        with its reason: changed since it was reviewed, never installed), the organization pack's own code not running,
        or no installed part that has it."""
        mods = {**self.module_problems, **self.connector_problems}
        near = [m for m in mods if name == m or name.startswith(m + "-")] or list(mods)
        if near:
            return (f"data provider {name!r} is not loaded: " + "; ".join(f"the {m} {'connector' if m in self.connector_problems else 'module'} is not running ({mods[m]})"
                    for m in near))
        if self.pack_problem and self.pack and self.pack.module is None and self.pack.scripts is None \
                and self.pack.module_sha256:
            return f"data provider {name!r} is not loaded: the organization pack's code is not running ({self.pack_problem})"
        have = sorted(self.pack.providers) if self.pack else []
        return (f"data provider {name!r} is not loaded: no installed module or pack provides it (is its module "
                f"installed? it has: {', '.join(have) or 'none'})")

    def _owner_of(self, kind: str, did: str) -> str | None:
        """Who brought a definition in: a module's id, or '' for the organization. None if it was never defined."""
        if kind == "view":
            return self._view_brought_by(did)
        table, col = self.KINDS[kind]
        row = self.db[table].find_one({col: did}, sort=[("version", ASC)])
        return None if row is None else (row["module"] or "")

    def _check_source(self, kind: str, did: str, source: str) -> None:
        try:
            self.check_definition(kind, source, legacy=True)
        except wfmod.DefinitionError as exc:
            raise Invalid(f"the {kind} {did} would have problems", exc.problems) from None

    def _install_extensions(self, actor: dict, m: packmod.Pack, root: int) -> None:
        """What a module adds to types and views it does not own: a new version of each, the organization's own text
        followed by the module's additions, marked so an upgrade or removal finds them again."""
        held = [p for kind, did in m.extensions for p in self._workflows_broken_by(kind, did)]  # already wrong: not its to answer for
        for (kind, did), fragment in m.extensions.items():
            if kind == "view" and any(did in part.view_sources for _, part in self._shipping_parts()):
                continue   # a record: ``keep_shipped`` puts it in
            row = self._active_row(kind, did)
            if not row or kind == "view":
                raise Invalid(f"the module {m.id} adds to the {kind} {did}, which this organization does not have")
            if kind == "workflow":
                from .states import extension_problems
                redefined = extension_problems(remarks.loads(self._extended_source(row["source"], m.id, None)),
                                               remarks.loads(fragment))
                if redefined:
                    raise Invalid(f"the module {m.id} would change the workflow {did}, not only add to it", redefined)
            src = self._extended_source(row["source"], m.id, fragment)
            self._check_source(kind, did, src)
            self._put_version(actor, kind, did, src, f"Extended by the {m.id} {m.kind}", m.id, root, f"{kind}.extended")
        broken = [p for kind, did in m.extensions for p in self._workflows_broken_by(kind, did) if p not in held]
        if broken:
            raise Invalid(f"the module {m.id}'s additions would break workflows the organization runs", broken)

    OVERRIDES = "overlay_overrides"  # setting: "kind:id" -> what the overlay replaced, and the module text it was written against

    # ------------------------------------------------------------------ an installed connector's settings
    # What connector.json declares (``connectors.declared``), kept in the database and read by the connector's code
    # (``connectors.settings``). A secret is in Nova's environment and nowhere here. Before the connector is in force any
    # policy owner gives them, after its review, and whoever installs it signs for them; in force, a change of an address it
    # reaches takes a second policy owner, as bringing the address in did.
    def connector_values(self, cid: str) -> dict:
        return dict(self.db.get_setting(f"connector_values:{cid}") or {})

    def connector_values_asked(self, cid: str) -> dict | None:
        """The change of its settings that waits for a second policy owner: ``{"by", "values", "at"}``."""
        return self.db.get_setting(f"connector_settings_request:{cid}")

    def _settings_to(self, pack: packmod.Pack, m: packmod.Pack) -> None:
        if m.kind == "connector":
            pack.connector_settings = {**pack.connector_settings, m.id: self.connector_values(m.id)}

    def _settings_ready(self, m: packmod.Pack) -> None:
        if m.kind == "connector" and (missing := connectors.missing_settings(m, self.connector_values(m.id))):
            raise Invalid(f"the {m.id} connector needs its settings first: {', '.join(missing)}. Give them on its page")

    def _settings_signed(self, m: packmod.Pack) -> dict:
        names = {s["name"] for s in m.asked_settings if not s["secret"]}
        return {"settings": {k: v for k, v in self.connector_values(m.id).items() if k in names}} if names else {}

    SETTINGS_CHANGED = "The settings have changed since you opened this page: read them again"

    @staticmethod
    def values_digest(values: dict) -> str:
        """What stands for settings as a page showed them."""
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()

    def settings_digest(self, m: packmod.Pack) -> str:
        """What stands for the settings that are signed for when ``m`` is put into force; "" where it signs none."""
        signed = self._settings_signed(m)
        return self.values_digest(signed["settings"]) if signed else ""

    def _check_settings_seen(self, m: packmod.Pack, seen: str | None) -> None:
        """``seen``: what the page showed (``settings_digest``), "" where it said nothing; None where no page asked."""
        if seen is not None and (now := self.settings_digest(m)) and seen != now:
            raise Invalid(self.SETTINGS_CHANGED)

    def set_connector_settings(self, actor: dict, name: str, raw: dict) -> dict:
        """A policy owner gives an installed (or reviewed, waiting) connector its settings. Returns ``{"waits": bool}``:
        in force, a change of an address it reaches waits for a second policy owner."""
        if actor.get("kind") != "person" or acting.is_model(actor):
            raise Denied("a connector's settings are given by a person")
        self.require(actor, "policy_owner", "organization:main", "set a connector's settings")
        self.sync_modules()
        installed = name in self.installed_modules()
        try:
            c = next((x for x in self.pack.modules if x.id == name), None) if installed else \
                packmod.load_module(str(self._module_look(name).folder), run_code=False)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        if c is None or c.kind != "connector":
            raise Invalid(f"there is no connector {name} here whose settings can be given")
        if not installed and not self.module_code_reviewers(name, c):
            raise Invalid(f"the settings of the {name} connector are given once a policy owner has reviewed it")
        try:
            values = connectors.values_given(c, raw)
        except ValueError as exc:
            raise Invalid(str(exc)) from None
        waits = installed and any(values.get(k) != self.connector_values(name).get(k) for k in connectors.address_settings(c))
        with self.db:
            if waits:
                self.db.set_setting(f"connector_settings_request:{name}", {"by": actor["id"], "values": values, "at": utcnow()})
                seq = self.track.append(actor, "module.settings_proposed", f"module:{name}",
                                        data={"module": name, "settings": values})
                self._tell_approvers(actor, seq, set(), f"New settings of the {name.replace('-', ' ')} connector wait for your approval",
                                     [notices.who(actor), f" asked to change where the {name.replace('-', ' ')} connector reaches. A second "
                                      "policy owner approves it, or withdraws it, on its page."], f"/modules/{name}",
                                     waits=f"connector-settings:{name}")
            else:
                if previous := self.connector_values_asked(name):
                    self._settings_request_dropped(actor, name, previous, "other settings were saved in its place")
                self._connector_values_are(actor, name, values, {})
        return {"waits": waits}

    def approve_connector_settings(self, actor: dict, name: str, alone: str = "", seen: str | None = None) -> None:
        """A second policy owner, not the one who asked (the organization's owner alone, with a reason), puts it in force."""
        if actor.get("kind") != "person" or acting.is_model(actor):
            raise Denied("a connector's settings are approved by a person")
        self.require(actor, "policy_owner", "organization:main", "approve a connector's settings")
        req = self.connector_values_asked(name)
        if not req or name not in self.installed_modules():
            raise Invalid(f"no change of the {name} connector's settings waits")
        if seen is not None and seen != self.values_digest(req["values"]):
            raise Invalid(self.SETTINGS_CHANGED)
        extra = self._approval_alone(actor, {"author": req["by"]}, alone)
        with self.db:
            self.db.del_setting(f"connector_settings_request:{name}")
            self._settle_approval(f"connector-settings:{name}")
            self._connector_values_are(actor, name, req["values"], {"asked_by": req["by"], **(extra or {})}, signed={
                "module": name, "settings": req["values"], "meaning": (self._alone_meaning if extra else str)(
                    f"I approve the settings of the {name} connector")})

    def withdraw_connector_settings(self, actor: dict, name: str) -> None:
        if actor.get("kind") != "person" or acting.is_model(actor):
            raise Denied("a change of a connector's settings is withdrawn by a person")
        self.require(actor, "policy_owner", "organization:main", "withdraw a change of a connector's settings")
        if not (req := self.connector_values_asked(name)):
            raise Invalid(f"no change of the {name} connector's settings waits")
        with self.db:
            self._settings_request_dropped(actor, name, req, "the ask was withdrawn")

    def _settings_request_dropped(self, actor: dict, name: str, req: dict, why: str) -> None:
        """A change of settings that waited no longer does: on the track with who and why, and whoever asked is told."""
        self.db.del_setting(f"connector_settings_request:{name}")
        self._settle_approval(f"connector-settings:{name}")
        seq = self.track.append(actor, "module.settings_withdrawn", f"module:{name}",
                                data={"module": name, "asked_by": req["by"], "why": why})
        if req["by"] != actor["id"] and (asker := self.db.members.get(req["by"])):
            words = name.replace("-", " ")
            self._tell_approvers(actor, seq, set(), f"The settings you asked for on the {words} connector are not used",
                                 [notices.who(actor), f" set them aside: {why}."], f"/modules/{name}", to=[asker])

    def _connector_values_are(self, actor: dict, name: str, values: dict, more: dict, signed: dict | None = None) -> None:
        self.db.set_setting(f"connector_values:{name}", values)
        self.track.append(actor, "module.settings_changed", f"module:{name}", data={"module": name, "settings": values, **more}, signed=signed)
        if name in self.installed_modules():
            self.pack.connector_settings = {**self.pack.connector_settings, name: dict(values)}
            self._modules_changed()

    def _module_text(self, mid: str, kind: str, did: str) -> str | None:
        """The text a module itself ships for a definition (not what other modules add to it), as loaded."""
        m = next((x for x in (self.pack.modules if self.pack else []) if x.id == mid), None)
        return None if m is None else self._module_text_of(m, kind, did)

    @staticmethod
    def _module_text_of(m: packmod.Pack, kind: str, did: str) -> str | None:
        if kind == "skill":
            sk = m.skills.get(did)
            return sk.source if sk is not None else None
        return {"type": m.type_sources, "block": m.block_sources, "action": m.action_sources, "workflow": m.workflow_sources,
                "view": m.view_sources, "gate": m.gate_sources, "screen": m.screen_sources, setup_flow.KIND: {}}[kind].get(did)   # (none ships Setup's)

    @staticmethod
    def _text_sha(src: str | None) -> str:
        return hashlib.sha256((src or "").strip().encode()).hexdigest()

    @classmethod
    def _text_against(cls, src: str | None) -> dict:
        """What an overlay's replacement is written against, for ``src`` (a module's text): the hash of the text, and of
        what it says (``remarks.meaning_sha256``), so a module that only changed its remarks is no newer text."""
        return {"base_sha256": cls._text_sha(src), "base_meaning_sha256": remarks.meaning_sha256(src or "")}

    @classmethod
    def _moved_on(cls, src: str | None, held: dict) -> bool:
        """The module's text ``src`` says something other than what the overlay's replacement was written against.
        An older record (the hash of the text only) is compared as it was."""
        if held.get("base_meaning_sha256"):
            return held["base_meaning_sha256"] not in (remarks.meaning_sha256(src or ""), remarks.meaning_sha256(remarks.with_end(src or "")))
        return cls._text_sha(src) != held["base_sha256"]

    def _replace_by_overlay(self, installer: dict, kind: str, did: str, src: str, module: str, root: int) -> None:
        """The overlay's own definition goes in over a module's, by id: a new version owned by the organization. What it
        replaced is recorded (the module, its version, the hash of the module's text it was written against), so a
        later upgrade of the module leaves the replacement alone and says the module has a newer version."""
        base = self._text_against(self._module_text(module, kind, did) or self._active_row(kind, did)["source"])
        self._put_version(installer, kind, did, src, f"Replaces the {module} module's {kind}", "", root,
                          f"{kind}.overridden")
        held = dict(self.db.get_setting(self.OVERRIDES, {}) or {})
        held[f"{kind}:{did}"] = {"module": module, "module_version": self.module_version(module),
                                 **base}
        self.db.set_setting(self.OVERRIDES, held)

    def overlay_overrides(self) -> list[dict]:
        """The module definitions the overlay replaces, each with ``newer``: the module's text now differs from the one
        the overlay was written against (the module was upgraded: a person compares and ``acknowledge_override``)."""
        out = []
        for key, v in sorted((self.db.get_setting(self.OVERRIDES, {}) or {}).items()):
            kind, did = key.split(":", 1)
            now = self._module_text(v["module"], kind, did)
            newer = now is not None and self._moved_on(now, v)
            out.append({"kind": kind, "id": did, "module": v["module"], "module_version": v.get("module_version"),
                        "newer": newer, "note": (f"overridden by the overlay, the {v['module']} module has a newer "
                                                 f"version" if newer else "overridden by the overlay")})
        return out

    def acknowledge_override(self, actor: dict, kind: str, did: str) -> dict:
        """A policy owner has compared the module's newer text with the overlay's replacement and keeps the overlay's:
        the module's text as it is now becomes what the overlay is written against."""
        if actor.get("kind") != "person":
            raise Denied("an overlay's replacement is reviewed by a person")
        self.require(actor, "policy_owner", "organization:main", "keep an overlay's replacement of a module definition")
        held = dict(self.db.get_setting(self.OVERRIDES, {}) or {})
        v = held.get(f"{kind}:{did}")
        if v is None:
            raise Invalid(f"the overlay does not replace the {kind} {did}")
        now = self._module_text(v["module"], kind, did)
        with self.db:
            held[f"{kind}:{did}"] = {**v, "module_version": self.module_version(v["module"]),
                                     **(self._text_against(now) if now is not None else
                                        {k: v[k] for k in ("base_sha256", "base_meaning_sha256") if k in v})}
            self.db.set_setting(self.OVERRIDES, held)
            self.track.append(actor, f"{kind}.override_kept", f"{kind}:{did}",
                              data={"module": v["module"], "module_version": self.module_version(v["module"])})
        return held[f"{kind}:{did}"]

    def module_plan(self, name: str, m: packmod.Pack | None = None) -> dict:
        """How the version of a module there is to put in force (``offered_module``; else the one in force; ``m``: it, already
        read) differs from what the organization runs: new definitions and changed ones (in force with the upgrade), ones the
        organization changed itself (they stay; the module's text is proposed), and whether its code changed."""
        m = self.module_looked_at(name) if m is None else m
        plan = {"module": m.id, "version": m.version, "new": [], "changed": [], "kept": [], "same": [],
                "pending": [], "removed": [], "clashes": [], "overridden": [], "overridden_newer": [], "remarked": [],
                "stays_retired": [],
                "code_changed": m.module_sha256 != (self._module_code_sha(m.id) or ""), "roles": [],
                "data_classes": [], "grants_added": [], "grants_removed": [],
                "retyped": [f"{old} becomes {new}" for new, old in m.replaces_types.items()
                            if self.db.records.exists({"type": old})],
                **self.hand_over_plan(m)}
        plan["unread"] = web_access.unread_declared(m)  # what its code (read, not run) lets send an agent's words unread
        plan["asks"] = web_access.asks_words(m.asks)
        plan["unnamed"] = packmod.unnamed_actions(m.action_sources, [*m.workflow_sources.values(), *(t for (kind, _), t in m.extensions.items() if kind == "workflow")])
        plan["reviewed_by"] = self.module_code_reviewers(m.id, m)
        plan["records"] = self.shipped_plan(m)
        plan["changes"] = str(m.organization.get("changes") or "").strip()  # its own note of what this version changed
        plan["needs_review"] = not self._digest_ok(self._module_digest(m.id), m)
        old_grants, new_grants = set(map(tuple, self._module_grants(m.id))), set(self._grant_tuples(m))
        plan["grants_added"] = sorted(map(list, new_grants - old_grants))
        plan["grants_removed"] = sorted(map(list, old_grants - new_grants))
        have_roles = set(self.db.roles.distinct("_id"))
        have_dcs = set(self.db.data_classes.distinct("_id"))
        plan["roles"] = [r["id"] for r in m.roles if r["id"] not in have_roles]
        if m.id not in self.installed_modules():   # what an organization that has said nothing of it starts with
            made, lists = self.started_with(m)
            plan["roles"] += [f"{g['name']}: {g['description']}" for g in made]
            plan["grants_added"] += [[obj, rel, f"group:{g}#member"] for (obj, rel), groups in lists.items() for g in groups]
        plan["data_classes"] = [d["id"] for d in m.data_classes if d["id"] not in have_dcs]
        ships = set()
        overrides = self.db.get_setting(self.OVERRIDES, {}) or {}
        for kind, did, src in self._module_definitions(m):
            table, col = self.KINDS[kind]
            ships.add((kind, did))
            owner = self._owner_of(kind, did)
            ov = overrides.get(f"{kind}:{did}")
            if ov and ov["module"] == m.id and (kind, did) not in m.extensions:
                # the overlay replaced it: the upgrade leaves the replacement alone, and says the module moved on
                plan["overridden"].append(f"{kind} {did}")
                if self._moved_on(self._module_text_of(m, kind, did), ov):
                    plan["overridden_newer"].append(f"{kind} {did}")
                continue
            if (kind, did) not in m.extensions and owner not in (None, m.id):
                plan["clashes"].append(f"{kind} {did} belongs to {owner or 'the organization'}")
                continue
            plan[self._upgrade_says(kind, did, src, m.id, self._text_last_shipped(kind, did, m.id), comes_back=True,
                                    extends=(kind, did) in m.extensions)].append(f"{kind} {did}")
        for kind, (table, col) in self.KINDS.items():  # what this version no longer ships
            for did in self.db[table].distinct(col, {"module": m.id}):
                if (self._owner_of(kind, did) == m.id and (kind, did) not in ships and self._active_row(kind, did)
                        and f"{kind}:{did}" not in overrides and not (kind == "type" and any(did in x["types"] for x in m.gives))):
                    if kind == "screen" and (self.given_as(did) or any(f"type {rt.id}" not in plan["removed"] and (
                            f"type {rt.id}" not in plan["changed"] or did in self._screens_named(m.type_sources.get(rt.id))) for rt, _ in self.shown_as(did))):
                        continue   # a space, or a type in force, goes on showing it (the organization's own): a later upgrade retires it
                    plan["removed"].append(f"{kind} {did}")
        plan["records_refused"], plan["records_left_out"] = self.shipped_refused(m, self._comes_with(m, plan), upgrade=m.id in self.installed_modules()) \
            if plan["needs_review"] and m.record_sources else ([], [])
        refused = {x.partition(": ")[0] for x in plan["records_refused"] + plan["records_left_out"]}
        plan["records"] = [x for x in plan["records"] if x.partition(": ")[0] not in refused]
        return plan

    @staticmethod
    def _screens_named(source: str | None) -> set[str]:
        """The shared screens a record type's text names."""
        return set((remarks.loads(source).get("screens") or {}).values()) if source else set()

    def _stays_retired(self, kind: str, did: str, src: str, mid: str) -> bool:
        """A definition two policy owners retired in the browser stays retired: the module's text is the one that was
        retired (nothing but remarks differs), so the module has not changed it. One a module upgrade retired, or removing
        the module did, is a different matter: if the module ships it again, it comes back with it."""
        table, col = self.KINDS[kind]
        last = self.db[table].find_one({col: did, "status": {"$ne": "draft"}}, sort=[("version", DESC)])
        return bool(self._retired_by_people(kind, did) and last
                    and remarks.same_meaning(self._own_text(last["source"], mid), self._own_text(src, mid)))

    @staticmethod
    def _grant_tuples(p: packmod.Pack) -> list[tuple]:
        """The tuples a pack's ``access`` lists come to (``schemes``: who views, creates, edits, deletes, moves and limits;
        ``workflows``: who takes each exit; ``organization``: who holds each of its powers), each as groups of the scheme,
        the exit or the organization. A workflow's Start list is written with the workflow's own (``_sync_starters``)."""
        tuples = []
        access = getattr(p, "access", None) or {}
        for sid, lists in sorted((access.get("schemes") or {}).items()):
            for action, relation in LIST_RELATIONS.items():
                tuples += [(f"scheme:{sid}", relation, _group_set(g)) for g in lists.get(action) or []]
        for wid, spec in sorted((access.get("workflows") or {}).items()):
            for edge, groups in sorted((spec.get("exits") or {}).items()):
                tuples += [(f"exit:{wid}/{edge}", "taker", _group_set(g)) for g in groups or []]
        for power, groups in sorted((access.get("organization") or {}).items()):
            tuples += [("organization:main", power, _group_set(g)) for g in groups or []]
        return tuples

    @staticmethod
    def _is_grant_tuple(t) -> bool:
        """Whether a tuple is one a pack's access keys give (``_grant_tuples``), not a membership, a sponsor or a
        starter: a scheme's or an organization's power, or an exit's taker, given to a group. That everyone sees the
        groups, the members and the definitions, and writes drawings and specifications, is Nova's own (``groups.GROUPS_SEEN``,
        ``people.MEMBERS_SEEN``, ``setup_space.SETUP_SEEN``, ``drawings.DRAWINGS_OPEN``, ``specifications.OPEN``),
        as is what it gave views (``views_open``, asked beside this); nor what a permission specification says, which is approved by itself."""
        return bool(_group_of(t[2]) is not None and not t[0].startswith(f"scheme:{permission_lines.TYPE}/") and tuple(t) not in (GROUPS_SEEN, MEMBERS_SEEN, SETUP_SEEN, *DRAWINGS_OPEN, *specifications.OPEN) and (
            (t[0].startswith("scheme:") and t[1] in LIST_RELATIONS.values())
            or (t[0] == "organization:main" and t[1] in ("policy_owner", "member_admin", "break_glass"))
            or (t[0].startswith("exit:") and t[1] == "taker")))

    def start_groups(self, wid: str) -> list[str]:
        """The groups that may start a workflow by hand (its Start list), as the tuples hold it now."""
        return sorted({_group_of(t[2]) for t in self.authz.read(obj=f"workflow:{wid}", relation="starter") if _group_of(t[2])})

    def start_offered(self, member: dict, wf: wfmod.Workflow) -> bool:
        """Whether a page has a button for ``member`` to start ``wf``: they may, and it is one that people start. One that an event or the
        clock starts, with nobody on its Start list, starts by itself: whoever holds the organization's key may start it, and is not asked to."""
        return self.can(member, "starter", f"workflow:{wf.id}") and bool(not (wf.event or wf.schedule) or self.start_groups(wf.id))

    def _access_start(self, wid: str) -> list[str]:
        """The groups the organization's ``access`` lets start a workflow (its Start list)."""
        access = (getattr(self.pack, "access", None) or {}) if getattr(self, "pack", None) else {}
        return list(((access.get("workflows") or {}).get(wid) or {}).get("start") or [])

    def _module_grants(self, mid: str) -> list[list]:
        """The grants a module holds now, from the track: what it installed, less what was taken back."""
        held: set = set()
        for r in self.db.events.find({"subject": f"module:{mid}",
                                      "action": {"$in": ["grants.installed", "grants.revoked"]}},
                                     sort=[("seq", ASC)]):
            ts = {n for t in r["data"].get("tuples", []) for n in newer(tuple(t))}   # recorded under the older names, too
            held = held | ts if r["action"] == "grants.installed" else held - ts
        return sorted(map(list, held))

    def _revoke_module_grants(self, actor: dict, mid: str, tuples, root: int) -> None:
        """Take back grants a module no longer gives, unless the organization or another installed module gives them."""
        others = set(self._grant_tuples(self.pack)) | {tuple(t) for x in self.installed_modules() if x != mid
                                                         for t in self._module_grants(x)}
        drop = [tuple(t) for t in tuples if tuple(t) not in others]
        if drop:
            self.authz.delete(drop)
            self._defs.pop(("exit takers",), None)
        if tuples:
            self.track.append(actor, "grants.revoked", f"module:{mid}", cause=root,
                              data={"tuples": [list(t) for t in tuples]})

    def _module_definitions(self, m: packmod.Pack):
        """Every definition a module ships, with the source the organization would run: its own text, or for a type or
        view it extends, the organization's text with the module's additions. Its shared screens first: its types name them."""
        for sid, src in m.screen_sources.items():
            yield "screen", sid, src
        for tid, src in m.type_sources.items():
            yield "type", tid, self._with_key_here(m.id, tid, self._with_others_additions("type", tid, src, m.id))
        for sid, sk in m.skills.items():
            yield "skill", sid, sk.source
        for gid, src in m.gate_sources.items():
            yield "gate", gid, src
        for bid, src in m.block_sources.items():
            yield "block", bid, src
        for aid, src in m.action_sources.items():
            yield "action", aid, src
        for wid, src in m.workflow_sources.items():
            yield "workflow", wid, self._with_others_additions("workflow", wid, src, m.id)
        for (kind, did), fragment in m.extensions.items():   # (its views, and what it adds to others', are records: nova/shipped.py)
            row = self._active_row(kind, did) if kind != "view" else None
            if row:
                yield kind, did, self._extended_source(row["source"], m.id, fragment)

    def _with_key_here(self, mid: str, tid: str, src: str) -> str:
        """A module's text ``src`` for its type ``tid``, with the key the type has in this organization: the one it says, or where that is
        taken (by another type, by what records were keyed, by a code), the next free one (``PIC2``). Every later text of the module for it
        gets the same, for a type keeps its key. A key nothing can be done about here is left to be refused in words
        (``Catalog._key_problems``)."""
        said, have = remarks.loads(src).get("key"), self.record_type(tid) if self._active_row("type", tid) else None
        if not isinstance(said, str) or have is not None and have.key == said:
            return src
        others = [f"{said[:7]}{n}" for n in range(2, 10)]
        if have is not None:
            key = have.key if have.key in others and self._owner_of("type", tid) else said
        elif self.pack is not None and mid == self.pack.id:   # the organization's own new type: its text is its own to change
            return src
        else:
            try:
                rt = schema.parse(src)
            except wfmod.DefinitionError:   # it needs more than itself to be read
                return src
            key = next((k for k in (said, *others) if not self._key_problems(dataclasses.replace(rt, key=k))), said)
        return src if key == said else packmod.type_with_words(src, {"key": key}, f"the type {tid} of {mid}")

    @upgrades.one_step
    def upgrade_module(self, actor: dict, name: str, alone: str = "", seen: str = "", settings_seen: str | None = None) -> dict:
        """Move an installed module to the version offered (``offered_module``). Its new code runs from now on (signed into the
        track by the person upgrading), from the copy kept of exactly these files, and its definitions are in force, new and
        changed; one the organization had changed itself stays, and the module's text of it is proposed, for another policy
        owner to approve (``nova/upgrades.py``)."""
        if actor.get("kind") != "person":
            raise Denied("a module is upgraded by a person")
        self.require(actor, "policy_owner", "organization:main", "upgrade modules")
        self.sync_modules()
        if name not in self.installed_modules():
            raise Invalid(f"the module {name} is not installed")
        try:  # read it, check the review, and only then run the code that was reviewed
            offered, new = self._module_target(name)
        except (FileNotFoundError, ValueError) as exc:
            raise Invalid(str(exc)) from None
        self._check_seen(new, seen)
        old = next((x for x in self.pack.modules if x.id == new.id), None)
        plan = self.module_plan(name, new)
        if plan["clashes"]:
            raise Invalid(f"the {new.id} module would take over definitions it does not own", plan["clashes"])
        absent = [r for r in new.requires if r not in self.installed_modules()]
        if absent:
            raise Invalid(f"the {new.id} module {new.version} builds on {', '.join(absent)}: install "
                          f"{'it' if len(absent) == 1 else 'them'} first, then upgrade {new.id}")
        self._check_builds_on(new, "upgrade")
        self._check_upgrade_keeps(new, plan)
        self._settings_ready(new)
        extra = self._require_code_review(actor, new, self._module_digest(new.id), alone)
        given = self._types_ready(actor, new, alone)   # record types another module has now (nova/type_handover.py)
        if brought := self.brought_with(new):   # reviewed and checked as when it is installed by itself, before anything changes
            with_it, connector = brought
            self._module_ready(connector)
            self._settings_ready(connector)
            its_extra = self._require_code_review(actor, connector, None, alone)
            connector = self._load_reviewed(connector)
        new = self._load_reviewed(new, self.pack.left_out)
        with self._definitions_change():
            self._check_settings_seen(new, settings_seen)
            if old is not None:
                packmod.remove_module(self.pack, old)
            self._module_goes_in(new)
            self._settle_approval(f"module:{new.id}")
            root = self.track.append(actor, "module.upgraded", f"module:{new.id}",
                                     data={"module": new.id, **self._of_kind(new.kind), "version": new.version,
                                           "pack_py_sha256": new.module_sha256, "digest": new.digest,
                                           **self._settings_signed(new),
                                           **self._keep_module(new.id, offered.files, new.version, actor["id"],
                                                               offered.package),
                                           "unread": web_access.unread_list(new), "plan": plan, **extra},
                                     signed={"module": new.id, "version": new.version, **self._settings_signed(new),
                                             "meaning": (self._alone_meaning if extra else str)(
                                                 f"I upgrade the {new.organization.get('name', new.id)} "
                                                 f"{new.kind} to version {new.version}"),
                                             "pack_py_sha256": new.module_sha256})
            self._prune_module(new.id)
            self._modules_in_order(new)
            self.keep_asked(actor, root)
            if brought:   # in this same change: both are in force or neither
                self._put_module_in(actor, connector, with_it, its_extra)
                self._modules_noted(connector.id)
                hooks.save_open(self)   # what people have open is a version before it goes on under the connector
            handed: dict = {}
            if given:   # first: what is compared, proposed and checked below says the new names
                before = self._who_may_now(given)
                handed = self._hand_types_over(actor, given, root)
                self._same_as_before(given, before)   # what the version changes besides is its reviewer's to approve
                plan = {**self.module_plan(name, new), **{k: plan[k] for k in ("handed_over", "along", "code_names")}}
            part = packmod.Pack(**{**new.__dict__, "roles": [r for r in new.roles if r["id"] in plan["roles"]],
                                   "data_classes": [d for d in new.data_classes
                                                    if d["id"] in plan["data_classes"]]})
            self._install_part(actor, part, new.id, root)
            self._defs.pop(("exit takers",), None)
            if plan["grants_added"]:
                self.authz.write([tuple(t) for t in plan["grants_added"]])
                self.track.append(actor, "grants.installed", f"module:{new.id}", cause=root,
                                  data={"tuples": plan["grants_added"]})
            if plan["grants_removed"]:
                self._revoke_module_grants(actor, new.id, plan["grants_removed"], root)
            self._defs_reset()
            says = {tuple(label.split(" ", 1)): what for what in ("new", "changed", "kept", "pending", "remarked", "stays_retired", "overridden")
                    for label in plan[what]}
            # what it no longer has goes: first what nothing uses (a new definition may have its key), then, once the new version's are
            # in force, what only the old ones used. A type it renamed is retired below, once its records are the new type's
            goes = [(k, d) for k, _, d in (label.partition(" ") for label in plan["removed"]) if k != "type" or d not in new.replaces_types.values()]
            for kind, did in (first := [x for x in goes if x[0] != "screen" and not self.retire_blockers(*x, by_module=True)]):
                self._retire_removed(actor, new, kind, did, root)
            defs = self._new_version_in(actor, new, root, says, mid=new.id, name=upgrades.MODULE.format(new.id) + new.version,
                                        new_note=f"Installed with the {new.id} module {new.version}")
            for kind, did in goes:
                if (kind, did) not in first and not (kind == "screen" and self.shown_as(did)):   # (a type the organization changed may show it)
                    self._retire_removed(actor, new, kind, did, root)
            retyped = {**handed, **(self._retype_upgrade(actor, new, root) if new.replaces_types else {})}
            self.module_problems.pop(new.id, None)
            self._defs_reset()
            self._scopes_ready()
            self._modules_changed()
            if given:
                self._modules_noted(new.id)
                for mid in given.along:   # what would no longer find the records under the old name
                    with_it = self.upgrade_module(actor, mid, alone)
                    defs = {k: [*v, *with_it[k]] for k, v in defs.items()}
            self.retire_undefined_role_assignments(actor, f"the {new.id} module {new.version}")
            reach = self.reach_sweep(actor, f"the {new.id} module was upgraded")
            self._modules_noted(new.id)
            self.keep_groups()
            self.keep_shipped(cause=root)   # one that needs what is only proposed waits for its approval
        return {"module": new.id, "version": new.version, **defs, "plan": plan,
                **({"retyped": retyped} if retyped else {}), "along": given.along if given else [],
                "unread": web_access.unread_list(new), **reach}

    def _retire_removed(self, actor: dict, m: packmod.Pack, kind: str, did: str, root: int) -> None:
        """Retire a definition that the version ``m`` of a module no longer has."""
        if kind == "workflow" and did in (m.organization.get("replaces") or []):
            self._retire_replaced_workflow(actor, m, did, root)
        else:
            self._retire_now(actor, kind, did, f"The {m.id} module {m.version} no longer has it", by_module=True)

    def _retire_replaced_workflow(self, actor: dict, m: packmod.Pack, wid: str, root: int) -> None:
        """Retire a workflow the module does another way now (``[module] replaces``): its runs are stopped, with the reason, and who might start it stays
        known, for the module's ``UPGRADES`` to carry over."""
        for r in self.db.runs.find({"workflow_id": wid, "status": "running"}, fields=["id"]):
            self.engine.stop(actor, r["id"], f"the {m.id} module {m.version} does this work another way", root)
        self._retire_now(actor, "workflow", wid, f"The {m.id} module {m.version} no longer has it", by_module=True, keep_start=True)

    def _retype_upgrade(self, actor: dict, part: packmod.Pack, root: int) -> dict:
        """What an upgrade does for the types a module (or connector) renamed (``replaces_types``): the old type is
        retired, whatever workflows still name it (the new version's are proposed as any change is, and what still
        says the old id means the new type, ``renamed_type``), and its records become the new type's, in place."""
        got = self.retype_records(actor, part.replaces_types, root)
        for new, old in part.replaces_types.items():
            if self._active_row("type", old) is not None:
                self._retire_replaced(actor, old, new, f"The {part.id} module {part.version} has it as {new}")
        overrides = dict(self.db.get_setting(self.OVERRIDES, {}) or {})
        if any(f"type:{old}" in overrides for old in part.replaces_types.values()):
            self.db.set_setting(self.OVERRIDES, {k: v for k, v in overrides.items()
                                                 if k not in {f"type:{o}" for o in part.replaces_types.values()}})
        return got

    def roll_back_module(self, actor: dict, name: str, reason: str = "") -> dict:
        """Undo a module upgrade's definitions: what its last upgrade proposed and is still proposed is withdrawn, and
        for what it put into force the version before it is proposed again (``roll_back``), for a policy owner to
        approve as any change: the type first, then the workflow it no longer names (``_propose_back``). The module's code stays at the
        version upgraded to (code goes back by upgrading to the older module). Runs the newer versions started go on
        as they are, for a record keeps the workflow it was made with; the older workflow starts as it did on new ones."""
        if actor.get("kind") != "person":
            raise Denied("a module upgrade is rolled back by a person")
        self.require(actor, "policy_owner", "organization:main", "roll back module upgrades")
        up = self.db.events.find_one({"action": "module.upgraded", "subject": f"module:{name}"},
                                     sort=[("seq", DESC)])
        if not up:
            raise Invalid(f"the {name} module has not been upgraded here")
        mark = f"The {name} module {(up.get('data') or {}).get('version')}"
        withdrawn, back = [], []
        with self.db:
            for kind, (table, col) in self.KINDS.items():
                for row in self.db[table].find({"note": {"$regex": f"^{re.escape(mark)}(?![0-9.])"}}, sort=[(col, ASC)]):
                    did, v = row[col], row["version"]
                    if row["status"] == "proposed":
                        if self.db[table].get(row["_id"])["status"] == "proposed":   # (not closed with one it was proposed with)
                            self._withdraw(kind, actor, did, v, reason or f"Rolling back the {name} module upgrade")
                        withdrawn.append({"kind": kind, "id": did, "version": v})
                        continue
                    prev = self.db[table].find_one({col: did, "version": {"$lt": v}, "approved_at": {"$nin": [None]}},
                                                   sort=[("version", DESC)])
                    cur = self.db[table].find_one({col: did, "status": "active"})
                    if prev and cur and cur["version"] == v:   # else nothing before it, or changed again since: left to the organization
                        back.append((kind, did, prev))
            proposed = self._propose_back(actor, back, reason or f"Rolling back the {name} module upgrade")
            ev = self.track.append(actor, "module.rolled_back", f"module:{name}", data={
                "module": name, "upgrade": up["seq"], "withdrawn": withdrawn, "proposed": proposed, "reason": reason})
            records = self._roll_back_shipped(name, str((up.get("data") or {}).get("version")), ev)
        return {"module": name, "withdrawn": withdrawn, "proposed": proposed, "records": records}

    def _propose_back(self, actor: dict, back: list, note: str) -> list[dict]:
        """Propose each earlier version of ``back``, ``(kind, id, its row)``, again: each alone, for a policy owner to approve in turn; as
        one change when they came into force together and none of them fits what is in force without the others."""
        try:
            with self.db:
                return [{"kind": kind, "id": did, **self.roll_back(actor, kind, did, prev["version"], f"{note} (back to v{prev['version']})")}
                        for kind, did, prev in back]
        except Invalid:
            if len(back) < 2 or any(kind not in self.TOGETHER for kind, _, _ in back):
                raise
        got = self.propose_together(actor, [{"kind": kind, "id": did, "source": prev["source"]} for kind, did, prev in back], note)
        return [{**d, "together": got["together"]} for d in got["definitions"]]

    def uninstall_module(self, actor: dict, name: str, reason: str = "") -> dict:
        """Ask to take a module out. Like every retirement it takes two people: a second policy owner approves it
        (``approve_module_removal``) and only then is it removed (``_remove_module``). Refused at once while another
        module builds on it or its work is under way, naming what is."""
        if actor.get("kind") != "person":
            raise Denied("a module is removed by a person")
        self.require(actor, "policy_owner", "organization:main", "remove modules")
        self.sync_modules()
        self._check_removable(name)
        if self.module_removal_request(name):
            raise Invalid(f"removing the {name} module is already asked for: another policy owner approves or "
                          f"withdraws it")
        req = {"by": actor["id"], "reason": reason, "at": utcnow()}
        with self.db:
            self.db.set_setting(f"module_removal:{name}", req)
            seq = self.track.append(actor, "module.removal_proposed", f"module:{name}",
                                    data={"module": name, "reason": reason})
            what = f"{name.replace('-', ' ')} {self.part_kind(name)}"
            self._tell_approvers(actor, seq, set(), f"Removing the {what} waits for your approval",
                                 [notices.who(actor), f" asked to remove the {what}" + (f" ({reason})" if reason else "")
                                  + ". A second policy owner approves it, or withdraws it, on its page under Modules."], f"/modules/{name}",
                                 waits=f"module-removal:{name}")
        return {"module": name, "proposed": True, **req}

    def module_removal_request(self, name: str) -> dict | None:
        """The ask to remove this module, waiting for a second policy owner."""
        return self.db.get_setting(f"module_removal:{name}")

    @upgrades.one_step
    def approve_module_removal(self, actor: dict, name: str, alone: str = "") -> dict:
        """A second policy owner, not the one who asked, removes the module (the organization's owner alone, with a reason)."""
        if actor.get("kind") != "person":
            raise Denied("a module is removed by a person")
        self.require(actor, "policy_owner", "organization:main", "approve removing modules")
        req = self.module_removal_request(name)
        if not req:
            raise Invalid(f"nobody has asked to remove the {name} module")
        extra = self._approval_alone(actor, {"author": req["by"]}, alone)
        return self._remove_module(actor, name, req, extra)

    def withdraw_module_removal(self, actor: dict, name: str) -> None:
        """Whoever asked, or another policy owner, takes the ask back."""
        req = self.module_removal_request(name)
        if not req:
            raise Invalid(f"nobody has asked to remove the {name} module")
        if actor["id"] != req["by"]:
            self.require(actor, "policy_owner", "organization:main", "withdraw removing modules")
        with self.db:
            self.db.del_setting(f"module_removal:{name}")
            self._settle_approval(f"module-removal:{name}")
            self.track.append(actor, "module.removal_withdrawn", f"module:{name}", data={"module": name})

    def module_kept_by(self, name: str) -> str | None:
        """What builds on an installed module and so keeps it here, in words, or None: another module, or the organization itself."""
        # every installed module, running here or not: one that builds on this one keeps it
        users = [x for x in self.installed_modules() if x != name and name in self.module_requires(x)]
        attached = set(self.db.get_setting("connectors", []) or [])   # one the overlay attaches counts too
        users += [c.id for c in self.pack.connectors if c.id in attached and name in c.requires]
        if users:
            return f"{', '.join(users)} build{'s' if len(users) == 1 else ''} on {name}: remove {'it' if len(users) == 1 else 'them'} first"
        if name in self.pack.requires:  # the organization's own types and workflows are written on it
            return f"the organization ({self.pack.organization.get('name') or self.pack.id}) builds on {name}: it is not removed"
        return None

    def _check_removable(self, name: str) -> tuple:
        """What stops a module being removed, said in words, else (the module, what it owns, the running work,
        and the work at rest): another module or the organization builds on it, or work is under way."""
        if name not in self.installed_modules():
            raise Invalid(f"the module {name} is not installed")
        m = next((x for x in self.pack.modules if x.id == name), None)
        if why := self.module_kept_by(name):
            raise Invalid(why)
        owned = {}
        for kind, (table, col) in self.KINDS.items():
            owned[kind] = [r[col] for r in self.db[table].find({"module": name, "version": 1}, sort=[(col, ASC)])]
        running = [r for r in self.engine.runs(status="running", limit=10000) if r["workflow_id"] in owned["workflow"]]
        resting = [r for r in running if r.get("resting")]  # a document in force: nothing is under way
        busy = [r for r in running if not r.get("resting")]
        if busy:
            named = "; ".join(self._run_named(r) for r in busy[:5]) + (f"; and {len(busy) - 5} more" if len(busy) > 5 else "")
            raise Invalid(f"its work is under way ({len(busy)} running): finish or cancel it first: {named}")
        return m, owned, resting

    def _run_named(self, run: dict) -> str:
        """A run as a person knows it: its title, else its workflow."""
        return str(run.get("title") or run.get("workflow_id") or run["id"])

    def _remove_module(self, actor: dict, name: str, req: dict, alone: dict | None = None) -> dict:
        """Take a module out, after a second policy owner approved it: its workflows, views, blocks, skills and types
        are retired (records stay, readable, with their history and signatures); what it added to other types and
        views is taken out of them. Roles and data classes stay, and so do people's roles: members and records still
        carry them, and the module installed again gives them back."""
        self.sync_modules()
        m, owned, resting = self._check_removable(name)
        reason = req.get("reason", "")
        kind = self.part_kind(name)
        with self._definitions_change():
            hooks.let_go(self, actor, name)   # first, while its code still runs: what is open in it is saved
            self.db.del_setting(f"module_removal:{name}")
            self.db.del_setting(f"connector_settings_request:{name}")
            self._settle_approval(f"connector-settings:{name}")
            self._settle_approval(f"module-removal:{name}")
            root = self.track.append(actor, "module.removed", f"module:{name}",
                                     data={"module": name, **self._of_kind(kind), "reason": reason, "asked_by": req.get("by"), **(alone or {})},
                                     signed={"module": name, "meaning": (self._alone_meaning if alone else str)(
                                         f"I remove the {name} {kind}")})
            for r in resting:
                self.engine.stop(actor, r["id"], f"the {name} module was removed", root)
            owned["type"].sort(key=lambda t: -len(getattr(self.record_type(t), "ancestors", ())))  # under ones first
            for kind in ("workflow", "gate", "block", "action", "skill", "type", "screen"):
                table, col = self.KINDS[kind]
                for did in owned[kind]:
                    if self.db[table].exists({col: did, "status": "active"}):
                        self._retire_now(actor, kind, did, f"The {name} module was removed", by_module=True)
                    for r in self.db[table].find({col: did, "status": "proposed"}, sort=[("version", ASC)]):
                        self._withdraw(kind, actor, did, r["version"], f"The {name} module was removed")
            self._revoke_module_grants(actor, name, self._module_grants(name), root)
            for kind in ("type", "workflow"):  # what it added to others' types and workflows (and views: ``keep_shipped``)
                table, col = self.KINDS[kind]
                # a text marks what a module added with ``"added_by": "<module>"`` (or, one stored before JSON, with
                # two ``#`` lines naming it)
                marked = re.escape(f'"added_by": "{name}"') + "|" + re.escape(f"# >>> added by the {name} module")
                for r in self.db[table].find({"status": "active", "source": {"$regex": marked}}, sort=[(col, ASC)]):
                    src = self._extended_source(r["source"], name, None)
                    self._check_source(kind, r[col], src)
                    self._put_version(actor, kind, r[col], src, f"The {name} module's additions taken out", name,
                                      root, f"{kind}.unextended")
            self.db.set_setting("modules", [x for x in self.installed_modules() if x != name])
            kept = {k: v for k, v in (self.db.get_setting(self.OVERRIDES, {}) or {}).items() if v["module"] != name}
            self.db.set_setting(self.OVERRIDES, kept)  # nothing left of the module for an overlay to replace
            self._prune_module(name)  # nor anything that reads its files: its records need none of them (a package waits on)
            self._modules_changed()
            self._defs_reset()
            self.keep_shipped(cause=root)   # what it shipped is put aside, and what it added to others' records taken out
            if m is not None:
                packmod.remove_module(self.pack, m)
            self.keep_asked(actor, root)
            self.module_problems.pop(name, None)
            self._modules_noted(name)
            self._defs_reset()
            self.keep_groups()   # a group nothing defines now is marked so
        return {"module": name, "retired": owned}

    @staticmethod
    def _after_what_they_build_on(modules: list) -> list:
        """``modules`` as listed, each moved after the ones it ``requires`` that are in the list."""
        by_id, out = {m.id: m for m in modules}, []

        def put(m, path=()):
            if m not in out and m.id not in path:
                for r in m.requires:
                    if r in by_id:
                        put(by_id[r], (*path, m.id))
                out.append(m)
        for m in modules:
            put(m)
        return out

    def _give_back_roles(self, actor: dict, m: packmod.Pack, root: int) -> None:
        """People who lost a role of this module when it was removed (an earlier Nova took the assignments away, on the
        track, as "no longer defined") hold it again: the last word on the track about that member and role is the
        taking away. A role someone was meant to lose since (taken off by a person) is not given back."""
        mine = {r["id"] for r in m.roles}
        if not mine:
            return
        last: dict[tuple, dict] = {}
        for ev in self.track.trusted({"action": "member.roles_changed"}, sort=[("seq", ASC)]):
            for rid in (ev["data"].get("added") or []) + (ev["data"].get("removed") or []):
                if rid in mine:
                    last[(ev["subject"], rid)] = {"gone": rid in (ev["data"].get("removed") or []),
                                                  "why": ev["data"].get("why") or ""}
        by_member: dict[str, set] = {}
        for (subject, rid), what in last.items():
            # (history written before the word changed says role)
            if what["gone"] and what["why"].startswith(("the group is no longer defined", "the role is no longer defined")):
                by_member.setdefault(subject.split(":", 1)[1], set()).add(rid)
        for mid, rids in sorted(by_member.items()):
            target = self.db.members.get(mid)
            if not target or target["status"] != "active":
                continue
            before = set(self.member(mid)["roles"])
            try:
                self._apply_roles({**actor}, mid, before, before | rids)
            except (Invalid, Denied):
                continue  # one this member may not hold now is left for a person to give

    def _install_part(self, installer: dict, p: packmod.Pack, module: str, root: int, *, views: bool = False) -> None:
        """Groups, schemes and access lists of an organization (a module brings schemes, and no lists). ``views``: with them, in one
        write, who may read and write the views, whose type Nova makes at the end of the install (``_view_type_ready``)."""
        for r in p.roles:
            had = self.db.roles.get(r["id"])
            if had and module and had["module"] == module:
                continue  # it came with this module before, which is being installed again
            if had:
                raise Invalid(f"the group {r['id']} already exists")
            self.db.roles.insert({"_id": r["id"], "id": r["id"], "name": r["name"],
                                  "description": r.get("description", ""), "module": module,
                                  "people_only": 1 if r.get("people_only") else 0,
                                  "agents_only": 1 if r.get("agents_only") else 0, "made_by": None})
        for dc in p.data_classes:
            had = self.db.data_classes.get(dc["id"])
            if had and module and had["module"] == module:
                continue
            if had:
                raise Invalid(f"the access class {dc['id']} already exists")
            self.db.data_classes.insert({"_id": dc["id"], "id": dc["id"], "name": dc.get("name", dc["id"]),
                                         "description": dc.get("description", ""), "module": module, "made_by": None})
        self._sync_people_only(installer, p.roles)
        tuples = self._grant_tuples(p)
        owners = [g for obj, rel, who in tuples if (obj, rel) == ("organization:main", "policy_owner") and (g := _group_of(who))]
        self.authz.write([*tuples, *(sorted(self._views_open(self._views_scheme(), owners)) if views else ())])
        self._defs.pop(("exit takers",), None)
        if tuples:
            self.track.append(installer, "grants.installed", f"module:{module}" if module else "organization:main",
                              cause=root, data={"tuples": [list(t) for t in tuples]})

    def _install_put(self, installer: dict, module: str, root: int, kind: str, did: str, src: str, title: str,
                     extra: dict | None = None, new: bool = False) -> None:
        """Version 1 of a definition, active, installed with the organization or a module. ``new``: the caller has looked, and there
        is none by that id."""
        table, col = self.KINDS[kind]
        if not new and self.db[table].exists({col: did}):
            held = self._owner_of(kind, did)
            if not module and held and self._active_row(kind, did):
                # the organization (the base organization with its overlay) is installed after its modules: what it
                # defines under a module's id replaces the module's, and says so (``overlay_overrides``)
                self._replace_by_overlay(installer, kind, did, src, held, root)
                return
            if self._handing is not None and self._handing.given.get((kind, did)) == module:
                self._put_handed(installer, self._handing, module, root, kind, did, src)   # the organization's own, handed over
                return
            if not (module and held == module and not self._active_row(kind, did)):
                raise Invalid(f"the {kind} {did} already exists in this organization")
            # this module had it before and was removed: it comes back as a new version
            self._put_version(installer, kind, did, src, f"Installed again with the {module} module", module,
                              root, f"{kind}.installed")
            return
        self.db[table].insert({"_id": f"{did}@1", col: did, "version": 1, "status": "active", "source": src,
                               "author": installer["id"],
                               "note": "Installed" + (f" with the {module} module" if module else " with the organization"),
                               "created_at": utcnow(), "approved_by": installer["id"], "approved_at": utcnow(),
                               "module": module})
        self.track.append(installer, f"{kind}.installed", f"{kind}:{did}", cause=root,
                          data={"version": 1, "title": title, "module": module,
                                "source_sha256": hashlib.sha256(src.encode()).hexdigest(), **(extra or {})})

    def _install_types(self, installer: dict, parts: list, root: int, *, joins: bool = False) -> None:
        """The shared screens and the record types of each part (``(pack, module id)``), all put in, then each checked: types
        point at each other and name screens, and a type may extend one of another part's. ``joins``: into an organization that has types
        already, one of which may have the key a type of these says (``_with_key_here``)."""
        for p, module in parts:
            for sid, src in p.screen_sources.items():
                try:
                    sc = self._def_parse("screen", src, None)
                except wfmod.DefinitionError as exc:
                    raise Invalid(f"the screen {sid} in {p.id} has problems", exc.problems) from None
                self._install_put(installer, module, root, "screen", sid, src, sc.title)
            for tid, src in p.type_sources.items():
                self._install_put(installer, module, root, "type", tid, self._with_key_here(p.id, tid, src) if joins else src, tid)
        self._defs_reset()
        self._installing = True  # a type's scope lists workflows that go in after it: checked once they are in
        self._codes_to_come = True   # and the code its keys start with may be a field that a module adds: ``_check_codes``
        try:
            for p, _ in parts:
                for tid in p.type_sources:
                    try:
                        schema.parse(self._def_row("type", tid)["source"], self)
                    except wfmod.DefinitionError as exc:
                        raise Invalid(f"the record type {tid} in {p.id} has problems", exc.problems) from None
        finally:
            self._installing = self._codes_to_come = False

    def _check_codes(self, parts) -> None:
        """The types of each part that are keyed from another record's code, checked once what the modules add to each other's types is
        in: the code may be a field one of them adds."""
        for p in parts:
            for tid in p.type_sources:
                rt = self._def_get("type", tid)
                if rt is not None and rt.key_from and (problems := self._key_from_problems(rt)):
                    raise Invalid(f"the record type {tid} in {p.id} has problems", problems)

    def _install_definitions(self, installer: dict, p: packmod.Pack, module: str, root: int, *,
                             types: bool = True) -> None:
        """Version 1 of each definition, active, in dependency order: screens and types (unless ``types=False``: they are in
        already), skills, gates, blocks, actions, workflows. (Its views are records: ``keep_shipped``.)"""
        def put(kind, did, src, title, extra=None):
            self._install_put(installer, module, root, kind, did, src, title, extra)

        def problems_of(kind, did, exc):
            return Invalid(f"the {kind} {did} in {p.id} has problems", exc.problems)

        if types:
            self._install_types(installer, [(p, module)], root, joins=True)
        for sid, sk in p.skills.items():
            put("skill", sid, sk.source, sk.title)
        for gid, src in p.gate_sources.items():
            try:
                g = self._def_parse("gate", src, self)
            except wfmod.DefinitionError as exc:
                raise problems_of("gate", gid, exc) from None
            put("gate", gid, src, g.title)
        self._defs_reset()
        for bid, src in p.block_sources.items():
            try:
                b = blockmod.parse(src, self.pack)
            except wfmod.DefinitionError as exc:
                raise problems_of("block", bid, exc) from None
            put("block", bid, src, b.title, {"runtime": b.runtime, "code_sha256": b.code_sha256})
        for aid, src in p.action_sources.items():
            try:
                a = actionsmod.check_definition(self, src, brought=True)
            except wfmod.DefinitionError as exc:
                raise problems_of("action", aid, exc) from None
            put("action", aid, src, a.title, {"code_sha256": a.code_sha256, "writes": a.declared_writes(), **({"asks": a.asks} if a.asks else {})})
        walked, read = [], {}  # the record types this part's workflows are about; the workflows
        for wid, src in p.workflow_sources.items():
            try:
                wf = wfmod.parse(src, self.pack)
            except wfmod.DefinitionError as exc:
                raise problems_of("workflow", wid, exc) from None
            read[wid] = wf
            put("workflow", wid, src, wf.title)
            if self._handing is None or self._active_row("workflow", wid):   # (one retired here stays so: nobody starts it)
                self._sync_starters(wf)
            walked += [wf.record] if wf.record else []
        self._defs_reset()
        # a type and its own workflow, now that both are in: neither one's own check above saw the pair
        for tid in dict.fromkeys([*p.type_sources, *walked]):
            rt = self._def_get("type", tid)
            wf = self._own_workflow(rt) if rt is not None else None
            problems = lifecycle_fit(rt, wf) if wf is not None else []
            problems += self._from_problems(rt) + self._instead_of_problems(rt) if rt is not None else []
            if problems:
                raise Invalid(f"the record type {tid} in {p.id} has problems", problems)
        for wid, wf in read.items():   # and each workflow that starts by itself, now that its type is in
            if problems := self._start_field_problems(wf) + self.gate_problems(wf):
                raise Invalid(f"the workflow {wid} in {p.id} has problems", problems)

    @property
    def organization(self) -> dict:
        """The organization as its pack says, with what its policy owners changed since on the organization settings page."""
        base = self.db.get_setting("organization", {}) or {}
        local = self.db.get_setting("organization_local", {}) or {}
        out, groups = {**base, **local}, self.declared_groups()
        for k, v in local.items():
            if k in groups and isinstance(v, dict) and isinstance(base.get(k), dict):
                out[k] = {**base[k], **v}  # a declared group: what a policy owner changed, on top of the rest of the overlay's table
        return out

    practice = organization  # the older name, for a module's or an overlay's code written before the word changed

    # what a policy owner may change on the organization settings page; who the organization is (its id, kind, jurisdiction,
    # privacy law, where its data stays) comes from its pack, and changes only by a reviewed pack upgrade
    ORGANIZATION_EDITABLE = ("name", "code", "timezone", "phone", "email", "address", "website", "escalation_role",
                         "shortcuts", "office_format", "blank_kinds", "file_editor", "search_seconds", "ask_to_join")
    # the kinds of office file Nova makes (a new document, an export): Word and Excel, or OpenDocument (U3, the default is Word)
    OFFICE_FORMATS = {"word": "Word and Excel (.docx, .xlsx)", "opendocument": "OpenDocument (.odt, .ods)"}

    def office_format(self) -> str:
        """``word`` (the default) or ``opendocument``: what a new document and an export of a record or a list are made as
        (the organization's setting, Settings > Organization)."""
        v = self.organization.get("office_format")
        return v if v in self.OFFICE_FORMATS else "word"

    # what a blank file is offered as when the organization has not chosen: by its ``office_format``
    BLANK_DEFAULTS = {"word": ("docx", "xlsx", "pptx"), "opendocument": ("odt", "ods", "odp")}

    def blank_kinds(self) -> list[str]:
        """The kinds of blank file this organization offers (extensions, in the order of those that can be made here,
        ``hooks.blank_kinds``: none where nothing edits office files): its ``blank_kinds`` setting, else what its
        ``office_format`` gives (Word and Excel, or OpenDocument)."""
        kinds, got = hooks.blank_kinds(self.pack), self.organization.get("blank_kinds")
        if isinstance(got, list) and got and all(k in kinds for k in got):
            return [k for k in kinds if k in got]
        return [k for k in self.BLANK_DEFAULTS[self.office_format()] if k in kinds] or list(kinds)

    # the longest the database may work on one advanced search, in seconds: what an organization that set none has, and the most
    SEARCH_SECONDS, SEARCH_SECONDS_MAX = 2, 30

    def search_ms(self) -> int:
        """The longest the database may work on a query (``nova/query.py``), in milliseconds: the organization's
        ``search_seconds`` setting, else 2 seconds."""
        v = self.organization.get("search_seconds")
        ok = isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= self.SEARCH_SECONDS_MAX
        return 1000 * (v if ok else self.SEARCH_SECONDS)

    # what a policy owner proposes and another approves (``propose_setting``): who the organization is in law, and the
    # groups of settings its overlay declares (``settings`` in its pack.json, ``Pack.settings``)
    ORGANIZATION_PROPOSED = ("jurisdiction", "privacy_law", "data_residency")

    def declared_groups(self) -> dict[str, dict]:
        """The overlay's own settings groups by key (``{"<group>": {key, label, description, fields}}``)."""
        return {g["key"]: g for p in (self.pack.all_parts() if self.pack else []) for g in (getattr(p, "settings", None) or [])}

    def organization_editable(self) -> tuple[str, ...]:
        """Every key of the organization's settings a policy owner may change here: the core ones, which apply at once
        (``set_organization``), and the ones that are proposed for a second policy owner (the law it works under, and the
        groups its overlay declares)."""
        return (*self.ORGANIZATION_EDITABLE, *self.ORGANIZATION_PROPOSED, *self.declared_groups())

    def set_organization(self, actor: dict, changes: dict) -> dict:
        """A policy owner changes the organization's own settings. Each change is tracked with what it was before."""
        self.require(actor, "policy_owner", "organization:main", "change the organization's settings")
        now, clean = self.organization, {}
        for k, v in changes.items():
            if k in (*self.ORGANIZATION_PROPOSED, *self.declared_groups()):
                raise Invalid(f"{self.setting_label(k)} is proposed, and {self.approver_of(RULES)} approves it: use its own "
                              f"page under Settings")
            if k not in self.organization_editable():
                raise Invalid(f"{k!r} is not an organization setting that can be changed here")
            if k == "ask_to_join":  # whether someone new waits for an admin (``TapasMixin.asks_to_join``)
                if not isinstance(v, bool):
                    raise Invalid("ask_to_join: yes or no")
                if v != self.asks_to_join():
                    clean[k] = v
                continue
            if k == "shortcuts":
                v = [str(x).strip() for x in (v or []) if str(x).strip()]
                for t in v:
                    if t.startswith("start:"):
                        try:
                            self.workflow(t[6:])
                        except HubError:
                            raise Invalid(f"shortcuts: there is no workflow {t[6:]!r}") from None
                    elif not self.record_type(t):
                        raise Invalid(f"shortcuts: there is no record type {t!r}")
            elif k != "blank_kinds":
                v = str(v or "").strip()
            if k == "name" and not v:
                raise Invalid("the organization needs a name")
            if k == "name" and len(v) > 120:
                raise Invalid("name: at most 120 characters")
            if k == "code" and v and not re.fullmatch(r"[A-Z][A-Z0-9]{1,5}", v):
                raise Invalid("code: 2 to 6 capital letters or digits, starting with a letter (it begins the key of "
                              "work on no record, like HFM-12)")
            if k == "timezone":  # it decides the organization's "now" and "today" (``clock``): never left empty
                if not v:
                    raise Invalid("timezone: the organization needs a time zone (a name like America/Halifax)")
                from .clock import ZoneError, zone
                try:
                    zone(v)
                except ZoneError as exc:
                    raise Invalid(f"timezone: {exc}") from None
            if k == "email" and v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", v):
                raise Invalid("email: that is not an email address")
            if k == "website" and v and not re.fullmatch(r"https://\S+", v):
                raise Invalid("website: give the full address, starting https://")
            if k == "file_editor" and v and v not in {hooks.part_of(key) for key, _ in hooks.editors(self.pack)}:
                raise Invalid(f"file_editor: nothing here called {v!r} edits office files")
            if k == "office_format" and v not in self.OFFICE_FORMATS:
                raise Invalid(f"office_format: one of {', '.join(self.OFFICE_FORMATS)}")
            if k == "blank_kinds":
                kinds = hooks.blank_kinds(self.pack)
                if not kinds:
                    raise Invalid("blank_kinds: nothing here makes blank files")
                v = [str(x).strip().lower().lstrip(".") for x in (v if isinstance(v, (list, tuple)) else [v] if v else [])]
                if not v:
                    raise Invalid("blank_kinds: tick at least one kind of blank file")
                bad = [x for x in v if x not in kinds]
                if bad:
                    raise Invalid(f"blank_kinds: Nova makes {', '.join(kinds)}, not {', '.join(bad)}")
                if len(set(v)) != len(v):
                    raise Invalid("blank_kinds: each kind once")
                v = [x for x in kinds if x in v]
            if k == "search_seconds":  # empty: the default again
                if v and not (v.isascii() and v.isdigit() and 1 <= int(v) <= self.SEARCH_SECONDS_MAX):
                    raise Invalid(f"search_seconds: a whole number from 1 to {self.SEARCH_SECONDS_MAX}")
                v = int(v) if v else None
                if (v or self.SEARCH_SECONDS) * 1000 != self.search_ms():
                    clean[k] = v
                continue
            if k == "escalation_role" and v not in {r["id"] for r in self.roles()}:
                raise Invalid(f"escalation_role: there is no group {v!r}")
            if k == "blank_kinds":
                if now.get(k) != v:   # against what is stored, not what office_format derives: saving the page keeps the blanks shown
                    clean[k] = v
                continue
            if now.get(k, "" if k != "shortcuts" else []) != v:
                clean[k] = v
        if "code" in clean or "name" in clean:
            code = clean.get("code", now.get("code")) or initials(clean.get("name", now.get("name", "")))
            keys = self.type_keys()
            if code in keys:
                raise Invalid(f"code: {code} is the key of {keys[code] or 'a type'}'s records ({code}-1, {code}-2...); "
                              f"the organization's code begins the key of work on no record, so it is no type's key: choose "
                              f"another" + ("" if clean.get("code") else " (the code is the name's initials when none is set)"))
        if clean:
            local = {**(self.db.get_setting("organization_local", {}) or {}), **clean}
            with self.db:
                self.db.set_setting("organization_local", local)
                self.engine._zone = None  # its time zone may have changed: read it afresh
                self.track.append(actor, "organization.changed", f"organization:{now.get('id', 'main')}",
                                  data={"changed": {k: {"from": now.get(k), "to": v} for k, v in clean.items()}})
            if "file_editor" in clean:
                hooks.editor_follows(self)
        return self.organization

    # the organization's logo: a picture in the mark top left. Kept in GridFS under an id of its own (never an
    # attachment's content address, which a record may name), described on the organization (``organization["logo"]``).
    LOGO_MAX = 512 * 1024
    LOGO_TYPES = (("image/png", b"\x89PNG\r\n\x1a\n"), ("image/jpeg", b"\xff\xd8\xff"))

    @classmethod
    def logo_type(cls, data: bytes) -> str:
        """The content type of a logo, by its bytes (never by what the sender called it): PNG, JPEG, WebP, or SVG (text
        whose root is ``svg``, with no DOCTYPE or entity declaration). Anything else is refused."""
        if not data:
            raise Invalid("the logo file is empty")
        if len(data) > cls.LOGO_MAX:
            raise Invalid(f"the logo is at most {cls.LOGO_MAX // 1024} KB")
        for ctype, magic in cls.LOGO_TYPES:
            if data.startswith(magic):
                return ctype
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return "image/webp"
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = ""
        if text.lstrip().startswith(("<", "<?xml")) and "<svg" in text.lower():
            if re.search(r"<!\s*(doctype|entity)", text, re.I):
                raise Invalid("an SVG logo with a DOCTYPE or an entity declaration is refused")
            import xml.etree.ElementTree as ET
            try:
                root = ET.fromstring(text)
            except ET.ParseError:
                root = None
            if root is not None and root.tag in ("svg", "{http://www.w3.org/2000/svg}svg"):
                return "image/svg+xml"
        raise Invalid("the logo must be a PNG, JPEG, WebP or SVG picture")

    def set_organization_logo(self, actor: dict, data: bytes | None, filename: str = "") -> dict:
        """A policy owner sets the organization's logo (``data``) or removes it (None). It is checked by its bytes
        (``logo_type``). The change is tracked, naming the old and the new digest. Returns the organization."""
        self.require(actor, "policy_owner", "organization:main", "change the organization's logo")
        now = self.organization
        old = now.get("logo") or None
        logo = None
        if data is not None:
            ctype = self.logo_type(bytes(data))
            sha = hashlib.sha256(data).hexdigest()
            name = re.sub(r"[\x00-\x1f\x7f]", "", (filename or "").replace("\\", "/").rsplit("/", 1)[-1]).strip()[:200]
            if old and old.get("sha256") == sha:
                return now  # the same picture: nothing changes
            logo = {"file": f"logo-{sha}", "content_type": ctype, "sha256": sha, "name": name, "size": len(data),
                    "set_by": actor["id"], "set_at": utcnow()}
            self.db.put_file(logo["file"], bytes(data), {"size": len(data), "contentType": ctype, "kind": "logo",
                                                          "added_by": actor["id"], "at": logo["set_at"]})
        elif not old:
            return now
        local = {**(self.db.get_setting("organization_local", {}) or {})}
        if logo:
            local["logo"] = logo
        else:
            local.pop("logo", None)
        with self.db:
            self.db.set_setting("organization_local", local)
            self.track.append(actor, "organization.changed", f"organization:{now.get('id', 'main')}",
                              data={"changed": {"logo": {"from": (old or {}).get("sha256"),
                                                         "to": (logo or {}).get("sha256")}}})
        if old:  # the one it replaced (or the one removed) is not kept
            self.db.delete_file(old["file"])
        return self.organization

    def organization_logo(self) -> tuple[bytes, dict] | None:
        """The logo's bytes and ``{content_type, sha256}``, or None when none is set."""
        logo = self.organization.get("logo")
        got = self.db.get_file(logo["file"]) if logo else None
        return (got[0], {"content_type": logo["content_type"], "sha256": logo["sha256"]}) if got else None

    # ------------------------------------------------------------------ members
    ACTOR_NAMES = {"clock": "Nova", "hub": "Nova", "engine": "Nova"}   # the core's own automation actors

    def actor_words(self, aid) -> str | None:
        """What to call an actor that is not a member, in words for a person: the clock work of a module
        (``tick:<module>.<verb>``) by the name the module gave it (``TICKS`` ``name``), else "Scheduled work
        (<module>)"; the core's own automation as "Nova". None for any other id."""
        aid = str(aid or "")
        if aid.startswith("tick:"):
            tid = aid[5:]
            ticks = getattr(self.pack, "ticks", None) or {} if self.pack else {}
            return (ticks.get(tid) or {}).get("name") or f"Scheduled work ({tid.split('.', 1)[0]})"
        return self.ACTOR_NAMES.get(aid)

    def member(self, mid: str) -> dict:
        row = self.db.members.get(mid)
        if not row:
            raise NotFound(f"there is no member {mid!r}")
        return self._member_made(row, mid)

    def _member_made(self, row: dict, mid: str) -> dict:
        row["profile"] = dict(row.get("profile") or {})
        row["roles"] = self.roles_of(mid)
        if acting.client_for(mid):
            row["via_model"] = acting.client_for(mid)
        return row

    def members_by_id(self, mids) -> list[dict | None]:
        """``member`` of each id, the members read in one query: a list in the order asked, ``None`` where there is no such member."""
        mids = list(mids)
        return [self._member_made(row, mid) if row else None for mid, row in zip(mids, self.db.members.get_many(mids))]

    # a member's own settings: how the hub looks and behaves for them. Each has a fixed set of values, the first
    # the default; nothing else is kept.
    PREFERENCES = {"theme": ("system", "light", "dark"), "editor": ("visual", "markdown")}

    def preferences(self, mid: str) -> dict:
        saved = (self.db.members.get(mid) or {}).get("prefs") or {}
        return {k: saved[k] if saved.get(k) in v else v[0] for k, v in self.PREFERENCES.items()}

    def set_preferences(self, actor: dict, prefs: dict) -> dict:
        """Change the actor's own settings (only their own: nobody sets another's)."""
        clean = {}
        for k, v in prefs.items():
            if k not in self.PREFERENCES:
                raise Invalid(f"there is no setting {k!r}")
            if v not in self.PREFERENCES[k]:
                raise Invalid(f"{k}: choose one of {', '.join(self.PREFERENCES[k])}")
            clean[k] = v
        if clean:
            with self.db:
                self.db.members.update({"_id": actor["id"]}, {"$set": {f"prefs.{k}": v for k, v in clean.items()}})
                self.track.append(actor, "member.preferences_set", f"member:{actor['id']}", data=clean)
        return self.preferences(actor["id"])

    # a member's saved filters (``members.prefs.filters``, at most ``listing.MAX_SAVED``): their own, kept as the
    # address of a list (``nova/listing.py``)
    def saved_filters(self, mid: str) -> list[dict]:
        from . import listing
        return listing.saved(self, mid)

    def save_filter(self, actor: dict, name: str, rtype: str, query: dict) -> dict:
        from . import listing
        return listing.save(self, actor, name, rtype, query)

    def rename_filter(self, actor: dict, fid: str, name: str) -> dict:
        from . import listing
        return listing.rename(self, actor, fid, name)

    def delete_filter(self, actor: dict, fid: str) -> None:
        from . import listing
        listing.delete(self, actor, fid)

    def members(self, kind: str | None = None) -> list[dict]:
        rows = self.db.members.find({"kind": kind} if kind else {}, sort=[("kind", ASC), ("name", ASC)], fields=["id"])
        return [m for m in self.members_by_id(r["id"] for r in rows) if m is not None]

    def undefined_role_ids(self) -> set[str]:
        """Roles the database still has a row for that no definition in force offers: the core, the modules running
        here and the organization's overlay do not name them (a module was removed, or an overlay stopped defining
        the role). A role of a module that is installed but not running here (its code failed to load) is not one of
        them: it is offered again once the module runs. Read once, until a definition changes (``_defs_reset``)."""
        if not self.pack:
            return set()
        def work():
            offered = self.pack.role_ids()
            running = {p.id for p in self.pack.all_parts()}
            installed = set(self.installed_modules())
            return frozenset(
                r["id"] for r in self._group_rows()
                if r["id"] not in offered and not r.get("made_by") and not (
                    (r.get("module") or "") in installed and (r.get("module") or "") not in running))
        return set(self._worked_out(("undefined roles",), work))

    def roles_of(self, mid: str) -> list[str]:
        """The roles a member holds that some definition offers (``undefined_role_ids``): an assignment of a role
        nothing offers any more is not shown, and gives nothing new."""
        gone = self.undefined_role_ids()
        out = sorted(o.split(":", 1)[1] for (o, r, _) in self.authz.read(subject=member_ref(mid)) if
                     o.startswith("group:") and r == "member" and o != f"group:{EVERYONE}"
                     and o.split(":", 1)[1] not in gone)
        if acting.client_for(mid):  # a model acting for them holds nothing of a group for people only
            out = [r for r in out if not self.role_people_only(r)]
        return out

    def retire_undefined_role_assignments(self, actor: dict | None = None, why: str = "") -> dict[str, list[str]]:
        """Take away people's assignments of roles no definition offers (``undefined_role_ids``), each member's on the
        track as ``member.roles_changed`` with the reason: the role is no longer defined. A role of a module that was
        removed is not one of them: people keep it (``_give_back_roles`` returns what an earlier Nova took).
        Nothing else is touched:
        the role's row, the records and history that name it stay, and so does any grant it was given. Runs when an
        upgrade retires what a module or the organization no longer defines, and when the hub opens, so an
        organization upgraded before this existed is cleaned at its next start. Returns member id -> roles taken away."""
        gone = self.undefined_role_ids()
        # a role of a module that was removed stays with the people who hold it (hidden, giving nothing, until the
        # module is installed again): only a role the organization or an installed module stopped defining is taken
        installed = set(self.installed_modules())
        gone -= {r["id"] for r in self.db.roles.find({}, fields=["id", "module"])
                 if r["id"] in gone and r.get("module") and r["module"] not in installed}
        if not gone:
            return {}
        actor = actor or {"id": "hub", "kind": "automation", "name": "Nova"}
        held: dict[str, list[str]] = {}
        for rid in sorted(gone):
            for (_, _, s) in self.authz.read(obj=f"group:{rid}", relation="member"):
                if s.startswith("member:"):
                    held.setdefault(s.split(":", 1)[1], []).append(rid)
        if held:
            with self.db:
                for mid, rids in sorted(held.items()):
                    self.authz.delete([(f"group:{r}", "member", member_ref(mid)) for r in rids])
                    seq = self.track.append(actor, "member.roles_changed", member_ref(mid),
                                            data={"added": [], "removed": rids,
                                                  "why": "the group is no longer defined" + (f" ({why})" if why else "")})
                    self.left_groups(actor, mid, rids, seq)
        return held

    def role(self, rid: str) -> dict:
        row = self.db.roles.get(rid)
        if not row:
            raise NotFound(f"there is no group {rid!r}")
        holders = [s.split(":", 1)[1] for (_, _, s) in self.authz.read(obj=f"group:{rid}", relation="member")]
        row["holders"] = [self.member(h) for h in holders]
        return row

    def run_title(self, member: dict | None, run: dict, reach=None) -> str:
        """A run's title as this member may see it, and who or what it is about only if they may read that record's
        data class (a name and birth date are themselves personal health information).

        A run walking a record of its own (a result, an order, a visit) is that record's work, so it is named for the
        record, as an issue is, then for whom it is about: "Lab result HbA1c 6.6 % · Ellen MacLeod". To one who may not
        read the record it is named for its workflow: not what kind of record it is about. A record whose own title
        already names whom it is about ("Referral 2026 · Ellen MacLeod") is not followed by their name again. Any
        other run is named for its workflow and whom it is about: "Privacy request: Ellen MacLeod". ``reach``: the
        member's Reach already built, for a list of many runs."""
        with self.reading_as(member):  # the titles in it are theirs to be told, not whoever the thread was last working for
            return self._run_title(member, run, reach)

    def _run_title(self, member: dict | None, run: dict, reach=None) -> str:
        base = APPROVAL_TITLE if run.get("workflow_id") == APPROVAL_WORKFLOW else str(run.get("title") or "").split(": ", 1)[0]
        own, subj = run.get("record") or "", run.get("subject") or ""
        if member and self.pack and "/" in own and "/" in subj and own != subj:
            name = self._own_record_name(member, own, reach)
            if name:
                who = self.run_title(member, {"title": "", "subject": subj}, reach).lstrip(": ")
                said = who and re.search(rf"(?<!\w){re.escape(who)}(?!\w)", name, re.IGNORECASE)
                return f"{name} · {who}" if who and not said else name
        ref = subj or own
        if not member or not ref or not self.pack or "/" not in ref:
            return base
        rtype, _, rid = ref.partition("/")
        if self.closed_record(member, ref, reach):
            return base
        if visibility.kept_by_reach(self, member, ref, reach):  # a record out of their reach is not named to them
            return base
        try:
            rec = self.records.read(rtype, rid)
        except Exception:  # noqa: BLE001
            rec = None
        if not rec:
            return base
        short = self.short_title(rec)
        # a title that already starts with what the work is ("Internal audit: purchasing") does not say it twice
        return short if base and short.lower().startswith(base.lower()) else f"{base}: {short}"

    def ref_told(self, member: dict | None, ref: str | None, reach=None) -> str | None:
        """``ref``, the record that work is about, or None where a list of work leaves it out: it says what kind of record it is, and
        ``member`` may not read it. All of them to the hub itself (``None``)."""
        shut = member is not None and ref and "/" in ref and (self.closed_record(member, ref, reach) or visibility.kept_by_reach(self, member, ref, reach))
        return None if shut else ref

    def _own_record_name(self, member: dict, ref: str, reach=None) -> str:
        """What a run walking ``ref`` is called: its type's label and the record's short title ("Lab result HbA1c
        6.6 %"; a title that already starts with the label, "Visit Mon Nov 23, 09:00", is not said twice).
        "" when the type is unknown, and to one who may not read the record."""
        rtype, _, rid = ref.partition("/")
        rt = self.record_type_for_reading(rtype)
        if rt is None or self.ref_told(member, ref, reach) is None:
            return ""
        try:
            rec = self.records.read(rtype, rid)
        except Exception:  # noqa: BLE001
            rec = None
        short = self.short_title(rec) if rec else ""
        if not short:
            return rt.label
        return short if short.casefold().startswith(rt.label.casefold()) else f"{rt.label} {short}"

    def named_by(self, value) -> tuple[str, str]:
        """What one value of a ``people = true`` field names, as (kind, words): ``("role", its name)`` for a role's
        id (everyone who holds it), ``("member", their name)`` for a member's id, else ``("", the value as
        written)``. A role is looked for first, as such a field's readers do."""
        v = str(value or "").strip()
        role = self.db.roles.get(v) if v else None
        if role is not None:
            return "role", str(role.get("name") or v)
        m = self.db.members.get(v) if v else None
        if m is not None:
            return "member", str(m.get("name") or v)
        return "", v

    def role_people_only(self, rid: str) -> bool:
        """Whether only a person may hold this role: the role says ``people_only`` (a pack's, or one made under Settings).
        An agent or a service is refused it when it is given roles, and never counts among its holders."""
        row = self.db.roles.get(rid) if rid else None
        return bool(row and row.get("people_only"))

    def role_agents_only(self, rid: str) -> bool:
        """Whether only an agent or a service may hold this group: the group says ``agents_only``. A person is refused it
        when they are given groups, and it never counts a person among its holders."""
        row = self.db.roles.get(rid) if rid else None
        return bool(row and row.get("agents_only"))

    def _sync_people_only(self, actor: dict, roles) -> None:
        """Put a pack's or module's ``people_only`` and ``agents_only`` on the groups it brings that are here already (a
        newer version says it now, or no longer): the group's row says what its definition says. A group that becomes
        people only is taken from the agents and services that hold it; one that becomes agents only, from the people that
        hold it; each on the track. Groups made under Settings are changed there, never here."""
        for r in roles:
            row = self.db.roles.get(r["id"])
            if not row or row.get("made_by") or row.get("changed_by"):
                continue
            for key, why, drop in (("people_only", "the group is for people only", self._drop_non_people),
                                   ("agents_only", "the group is for agents only", self._drop_people)):
                want = 1 if r.get(key) else 0
                if (row.get(key) or 0) == want:
                    continue
                self.db.roles.set(r["id"], {key: want})
                self.track.append(actor, f"role.{key}_set", f"role:{r['id']}", data={key: bool(want)})
                if want:
                    drop(actor, r["id"], why)

    def _drop_non_people(self, actor: dict, rid: str, why: str) -> list[str]:
        """Take the role from every agent and service that holds it (never a person). Returns who lost it."""
        return self._drop_holders(actor, rid, why, lambda row: row["kind"] != "person")

    def _drop_people(self, actor: dict, rid: str, why: str) -> list[str]:
        """Take the group from every person who holds it (never an agent or a service). Returns who lost it."""
        return self._drop_holders(actor, rid, why, lambda row: row["kind"] == "person")

    def _drop_holders(self, actor: dict, rid: str, why: str, which) -> list[str]:
        gone = []
        for (_, _, s) in self.authz.read(obj=f"group:{rid}", relation="member"):
            if not s.startswith("member:"):
                continue
            row = self.db.members.get(s.split(":", 1)[1])
            if row and which(row):
                self.authz.delete([(f"group:{rid}", "member", s)])
                seq = self.track.append(actor, "member.roles_changed", member_ref(row["id"]),
                                        data={"added": [], "removed": [rid], "why": why})
                self.left_groups(actor, row["id"], [rid], seq)
                gone.append(row["id"])
        return gone

    def active_holders(self, rid: str, *, persons_only: bool = False) -> list[dict]:
        """Members who hold this role and are switched on (people only, for work only a person may do). An agent
        with internet access holds a role as any agent does, and what it is given is checked where the work is
        (``web_access.work_barred``). A role that is for people only has no other holder."""
        persons_only = persons_only or self.role_people_only(rid)
        agents_only = self.role_agents_only(rid)
        out = []
        subjects = [s.split(":", 1)[1] for (_, _, s) in self.authz.read(obj=f"group:{rid}", relation="member")]
        for m in self.members_by_id(subjects):
            if m is None:
                continue
            if m["status"] == "active" and (m["kind"] == "person" or not persons_only) and (m["kind"] != "person" or not agents_only):
                out.append(m)
        return out

    def empty_roles(self) -> list[str]:
        """Roles some active workflow gives work to that nobody switched on holds."""
        used = {g for w in self.workflows() for s in w["workflow"].steps if s.kind in ("task", "gate") for g in s.takers}
        return sorted(r for r in used if not self.active_holders(r))

    def roles(self) -> list[dict]:
        """The roles some definition offers (``undefined_role_ids``), by name."""
        gone = self.undefined_role_ids()
        return [self.role(r["id"]) for r in self.db.roles.find({}, sort=[("name", ASC)], fields=["id"])
                if r["id"] not in gone]

    def groups_for_a_person(self) -> list[str]:
        """Every group a person may be in, by id: those some definition offers (``roles``), but not one for agents only. Whoever
        starts an organization is put in all of them as they are made (its first owner, ``make_first_owner``; the new owner
        of one loaded from a seed, ``nova/seed_owner.py``): nobody changes their own groups, and there is nobody else there
        yet to do it for them."""
        return [r["id"] for r in self.roles() if not self.role_agents_only(r["id"])]

    def can(self, member: dict, relation: str, obj: str) -> bool:
        """Whether the member may: they are on the list (:meth:`is_listed`), or they hold the organization's key (``nova/org_key.py``)."""
        return self.is_listed(member, relation, obj) or self.key_opens(member, relation, obj)

    def is_listed(self, member: dict, relation: str, obj: str) -> bool:
        """Whether the lists alone let the member: who is on them, whoever asks. :meth:`can` is whether they may, here and now."""
        if member.get("status") != "active":
            return False
        if relation in web_access.WRITE_RELATIONS and self.is_answer_only(member):
            return False  # an agent that only answers holds no write relation, whatever its roles say
        if obj == permission_lines.OWNERS:   # who says who may do what is no list of groups
            return permission_lines.holds(self, member, relation)
        # a role no definition offers any more (a removed module's, say) grants nothing, whoever gave it the grant: the people
        # who hold it keep it, and a reinstall gives all of it back
        gone = {f"group:{r}" for r in self.undefined_role_ids()}
        if acting.client_for(member["id"]):
            # a model acting for them: no group for people only, the organization's owner implies nothing, and a power
            # over the organization is held only through a group
            if relation == "owner" and obj == "organization:main":
                return False
            gone |= {f"group:{r['id']}" for r in self.db.roles.find({"people_only": 1}, fields=["id"])}
            gone |= {"organization#owner", "direct:organization:main"}
        return self.authz.check(member_ref(member["id"]), relation, obj, frozenset(gone)) if gone \
            else self.authz.check(member_ref(member["id"]), relation, obj)

    # ------------------------------------------------------------------ the one checker: an action on a target
    def _tuple_of(self, action: str, target: tuple) -> tuple[str, str]:
        """The relation and the object an action on a target is, in the tuples. Targets: ``("type", rtype)`` and
        ``("scheme", scheme id)`` (view, create, edit, delete, move), ``("workflow", wid)`` (start), ``("exit", wid,
        edge)`` (take) and ``("org",)`` (policy_owner, member_admin, break_glass)."""
        kind = target[0]
        if kind in ("type", "scheme"):
            if action not in SCHEME_RELATIONS:
                raise ValueError(f"{action!r} is not an action on records (view, create, edit, delete, move)")
            return SCHEME_RELATIONS[action], self.lists_for(target[1]) if kind == "type" else f"scheme:{self.renamed_scheme(target[1])}"
        if kind == "workflow" and action == "start":
            return "starter", f"workflow:{target[1]}"
        if kind == "exit" and action == "take":
            return "taker", f"exit:{target[1]}/{target[2]}"
        if kind == "org" and action in ("policy_owner", "member_admin", "break_glass"):
            return action, "organization:main"
        raise ValueError(f"{action!r} is not an action on {kind}")

    def allowed(self, member: dict, action: str, target: tuple) -> bool:
        """Whether the member may take an action on a target: the one place access to records, workflows and the
        organization is decided (``may_read``, ``may_write``, ``may_create`` and ``require_writer`` ask it). The lists are
        groups: a record type's scheme lists who views, creates, edits, deletes and moves its records; a workflow's who
        starts it; an exit's who takes it; the organization's who holds each of its powers. An exit with no list of its
        own is taken by whoever may move the records of its workflow's type (``may_take_exit``). Of a type, it is whether there is
        anywhere they may (``Hub.may``, which is asked about a record)."""
        if target[0] == "exit":
            return self.may_take_exit(member, target[1], target[2])
        relation, obj = self._tuple_of(action, target)
        return target[0] == "type" and any(self.is_listed(member, relation, x) for x in self.lists_anywhere(target[1])) or self.can(member, relation, obj)

    def require_allowed(self, member: dict, action: str, target: tuple, what: str) -> None:
        if not (target[0] == "type" and self.allowed(member, action, target)):
            relation, obj = self._tuple_of(action, target)
            self.require(member, relation, obj, what)

    def _taker_lists(self) -> tuple[dict, dict]:
        """Every exit's list of groups (``"<workflow>/<edge>"`` to groups) and every scheme's Move list (scheme id to
        groups), read once until a definition or a grant changes."""
        def work():
            exits: dict[str, list[str]] = {}
            for obj, _, sub in self.authz.read(relation="taker"):
                if obj.startswith("exit:") and _group_of(sub):
                    exits.setdefault(obj[5:], []).append(_group_of(sub))
            movers: dict[str, list[str]] = {}
            for obj, _, sub in self.authz.read(relation=SCHEME_RELATIONS["move"]):
                if obj.startswith("scheme:") and _group_of(sub):
                    movers.setdefault(obj[7:], []).append(_group_of(sub))
            written = self.access_in_force() if getattr(self, "pack", None) else {}   # the order the organization wrote them in

            def in_order(found, wrote):
                order = list(wrote or [])
                return sorted(found, key=lambda g: (order.index(g) if g in order else len(order), g))
            flows = written.get("workflows") or {}
            schemes = written.get("schemes") or {}
            return (
                {k: in_order(v, ((flows.get(k.split("/", 1)[0]) or {}).get("exits") or {}).get(k.split("/", 1)[1]))
                 for k, v in exits.items()},
                {k: in_order(v, (schemes.get(k) or {}).get("move")) for k, v in movers.items()})
        return self._worked_out(("exit takers",), work)

    def exit_groups(self, wid: str, edge: str) -> list[str]:
        """The groups an exit lists as taking it (``access``), in the order the organization wrote them; empty when it lists
        none of its own."""
        return list(self._taker_lists()[0].get(f"{wid}/{edge}", []))

    def move_groups(self, rtype: str | None, under: str | None = None) -> list[str]:
        """The groups on the Move list of a record type: who takes an exit that lists none of its own. ``under``: by which permission
        specification (that of the space the record is in); None: by that of records in none."""
        rt = self.record_type_for_reading(rtype) if rtype else None
        return list(self._taker_lists()[1].get(self.lists_in(rt, under or permission_lines.usual_for(self, rt.id)).partition(":")[2], [])) if rt is not None else []

    def exit_takers(self, wid: str, edge: str, record: str | None = None, under: str | None = None) -> list[str]:
        """The groups that take an exit: its own list, else the Move list of the record type its workflow is about.
        ``record`` names that type for a workflow being checked, which need not be the one in force (or in force at all).
        ``under``: as ``move_groups`` has it; a step says its own (``Step.under``), which every question here about a step goes by."""
        own = self.exit_groups(wid, edge)
        if own:
            return own
        try:
            return self.move_groups(record or self.workflow(wid)[0].record, under)
        except NotFound:
            return []

    ACCESS_VERBS = {"view": "view", "create": "create", "edit": "edit", "delete": "delete", "move": "move"}

    def access_warnings(self) -> list[str]:
        """Warnings, in plain words, about the lists the organization's ``access`` spells out: an action on a scheme's
        records that no group may take, everyone allowed to edit or delete, a Limit list that says nothing (of spaces), and a
        workflow or exit it names that is not in force. Not problems: the organization runs. (A scheme the organization says nothing of in ``access`` is
        read as its access class always was: a class only some read has no writers by design.)"""
        p = getattr(self, "pack", None)
        access = (getattr(p, "access", None) or {}) if p is not None else {}
        out: list[str] = []
        for sid in sorted(access.get("schemes") or {}):
            if self.db.data_classes.get(sid) is None:
                out.append(f"The access lists name the scheme {sid}, which no module installed here has.")
                continue
            name = self._class_label(sid)
            for action, relation in SCHEME_RELATIONS.items():
                # viewing is implied by every other list: a scheme only some create, edit, delete or move is viewed by them
                relations = list(SCHEME_RELATIONS.values()) if action == "view" else [relation]
                groups = [_group_of(t[2]) for rel in relations for t in self.authz.read(obj=f"scheme:{sid}", relation=rel)
                          if _group_of(t[2])]
                if not groups:
                    out.append(f"Nobody may {self.ACCESS_VERBS[action]} {name} records: its {action} list names no group.")
                elif EVERYONE in groups and action in ("edit", "delete"):
                    out.append(f"Everyone may {self.ACCESS_VERBS[action]} {name} records: its {action} list names "
                               f"everyone, every person in the organization.")
            said = permission_lines.limit_said(self, self.types_of_scheme(sid)) if access["schemes"][sid].get("limit") else ""
            if said:
                out.append(f"The access lists name who may limit {name} records, and that is no list. {said}")
        named = set(access.get("workflows") or {})
        for wid in sorted(named | {w["workflow"].id for w in self.workflows()}):
            try:
                wf, _ = self.workflow(wid)
            except NotFound:
                out.append(f"The access lists name the workflow {wid}, which is not in force.")
                continue
            out += self.workflow_access_warnings(wf)
        return out

    def workflow_access_warnings(self, wf: wfmod.Workflow) -> list[str]:
        """Warnings for one workflow's lists (``access.workflows``): an exit named that it has none of (neither an edge nor a piece of work done in order), and a start
        list that lets nobody start a workflow nothing else starts."""
        access = (getattr(getattr(self, "pack", None), "access", None) or {}).get("workflows") or {}
        spec = access.get(wf.id)
        out = self._nobody_takes_warnings(wf)
        if spec is None:
            return out
        listed = {e["id"] for e in self._edges_of(wf)}
        for edge in sorted(set(spec.get("exits") or {}) - listed):
            out.append(f"The access lists name the exit {edge} of {wf.title}, which it has no edge for.")
        warn = self.start_warning(wf, spec.get("start") or []) if "start" in spec else None
        if warn:
            out.append(warn)
        return out

    def _nobody_takes_warnings(self, wf: wfmod.Workflow) -> list[str]:
        """A person's task or decision that no group may take: none of the ways out of its state lists a group, and the Move
        list of the record type is empty (or the workflow is about no record type). A step given to a named person (``assign_to``) is
        warned of like any other: the person named is limited to those who take its exits. Said as a warning, not refused: the lists are the organization's, changed in
        the web after the files are read, and a module's workflow is read before the organization lists its groups."""
        out = []
        for s in wf.steps:
            if s.kind in ("task", "gate") and s.exits and not self.work_takers(s, wf.record):
                about = (f"nobody may move {schema.mid_sentence(self.record_type(wf.record).label) if self.record_type(wf.record) else wf.record} "
                         f"records" if wf.record else "the workflow is about no record type")
                out.append(f"Nobody may take '{s.title}' in {wf.title}: none of the ways out of its state lists a group, and {about}.")
        return out

    def work_takers(self, step, record: str | None = None) -> list[str]:
        """The groups that take a step's work: those that take the exits out of its state (each exit's own list, or the
        Move list of the record type where it lists none), in order. Empty where no group may take them (no exit lists
        one and the Move list is empty: ``assign_to`` does not change it, a person named is limited to those who take the
        exits) and for a step with no exits. ``record``: as ``exit_takers``."""
        wid, exits = getattr(step, "workflow", ""), getattr(step, "exits", None) or []
        if not wid or not exits or step.kind not in ("task", "gate"):
            return []
        own = {e: self.exit_groups(wid, e) for e in exits}
        groups = [g for e in exits for g in own[e]]
        if not all(own.values()):
            groups += self.exit_takers(wid, next(e for e in exits if not own[e]), record, getattr(step, "under", None))
        return list(dict.fromkeys(groups))

    def takers_by(self, step, said) -> set[str]:
        """The groups that take a step's work where the lists say what ``said`` does (``limited_work.Said``), whether or not they do now: as
        ``work_takers``, each exit's own list, or the Move list of the record type."""
        wid, exits = getattr(step, "workflow", ""), getattr(step, "exits", None) or []
        if not wid or not exits or step.kind not in ("task", "gate"):
            return set()
        own, rt = [said.exits.get(f"{wid}/{e}", self.exit_groups(wid, e)) for e in exits], None
        if not all(own):
            try:
                rt = self.record_type_for_reading(self.workflow(wid)[0].record or "")
            except NotFound:   # (retired since: as ``exit_takers`` has it)
                pass
        return {g for groups in own for g in groups} | (
            permission_lines.on(permission_lines.by_type_of(said.lines_at(self, getattr(step, "under", None)))(rt), "move") if rt is not None else set())

    def work_role(self, step) -> str | None:
        """The group a step's work waits for, to say so and to hold the item: the first of those that take it
        (``work_takers``); None when everyone alone takes it (one person's own work, given by name) or nobody may take it."""
        return next((g for g in self.work_takers(step) if g != EVERYONE), None)

    def everyone_alone_takes(self, step) -> bool:
        """Whether ``everyone`` is all that takes a step's work: no group holds it, and every person may take it (the
        record's own access, the step's ``not_by`` and an assignment still apply). Not work the step itself gives to one
        person (``assign_to``, ``for_each``): that is theirs alone, whoever takes its exits (but for the work of whoever has the
        record, which is another's as soon as the record is)."""
        return ((not step.assign_to or wfmod.goes_with_the_record(step)) and not step.for_each and not self.work_role(step) and EVERYONE in self.work_takers(step))

    def _is_work_role(self, step, role: str | None) -> bool:
        """Whether ``role`` is what the work was given to (None, or one of the groups that take it), not a group that took
        it over (an escalation)."""
        return role is None or role in self.work_takers(step)

    def _holds_any(self, member: dict, groups: list[str]) -> bool:
        have = set(member.get("roles") or [])
        return bool(have & set(groups)) or (EVERYONE in groups and member.get("kind") == "person")

    def holds_work(self, member: dict, step, role: str | None = None) -> bool:
        """Whether a step's work is for the member, by the lists alone: they are in one of the groups that take its exits (``work_takers``).
        ``role``: the group the item was given when it is not one of them (a group that took it over)."""
        if self._is_work_role(step, role):
            return self._holds_any(member, self.work_takers(step))
        return role in (member.get("roles") or [])

    def takes_work(self, member: dict, step, role: str | None = None) -> bool:
        """Whether the member may take a step's work: it is for them (:meth:`holds_work`), or they hold the organization's key."""
        return self.holds_work(member, step, role) or self.key_takes(member, step)

    def key_takes(self, member: dict, step) -> bool:
        """Whether the organization's key lets the member take a step's work, whoever its exits name."""
        return self.key_opens(member, "taker", f"exit:{step.workflow}/{step.id}")

    def takes_exit(self, member: dict, step, role: str | None, edge: str) -> bool:
        """Whether the member takes one exit out of a step's state: the groups that take it (``exit_takers``), or the organization's key."""
        held = self._holds_any(member, self.exit_takers(step.workflow, edge, under=step.under)) if self._is_work_role(step, role) \
            else role in (member.get("roles") or [])
        return held or self.key_opens(member, "taker", f"exit:{step.workflow}/{edge}")

    def step_holders(self, step, role: str | None = None, *, persons_only: bool = False) -> list[dict]:
        """The active members who take a step's work (``takes_work``): those in the groups that take the exits out of its
        state, or in ``role`` when the item was given another."""
        groups = self.work_takers(step) if self._is_work_role(step, role) else [role]
        out: dict[str, dict] = {}
        for g in groups:
            for m in self.active_holders(g, persons_only=persons_only):
                out.setdefault(m["id"], m)
        return list(out.values())

    def may_take_exit(self, member: dict, wid: str, edge: str) -> bool:
        """Whether the member may take the exit ``edge`` of workflow ``wid`` anywhere: it lists groups, and they are (or one is
        everyone, for a person); else the Move list of the record type its workflow is about."""
        if self.exit_groups(wid, edge):
            return self.can(member, "taker", f"exit:{wid}/{edge}")
        try:
            wf, _ = self.workflow(wid)
        except NotFound:
            return False
        return bool(wf.record) and self.allowed(member, "move", ("type", wf.record))

    def require(self, member: dict, relation: str, obj: str, what: str) -> None:
        if not self.can(member, relation, obj):
            # stays on the track though a transaction around the refused call (an answer to a mention) is undone by it
            self.db.surviving(lambda: self.track.append(member, "access.denied", obj,
                                                        data={"relation": relation, "what": what}))
            if relation in web_access.WRITE_RELATIONS and self.is_answer_only(member):
                raise Denied(web_access.barred_words(member, what, self.answer_only_why(member)))
            raise Denied(f"{member['name']} may not {what}{self._who_may(relation, obj)}")

    def _who_may(self, relation: str, obj: str) -> str:
        """``": only X may"`` for a refusal: the groups that hold the relation on the object by name, where it is a list of
        groups (who starts a workflow, who acts on a scheme's records, who holds an organization power); else empty."""
        if obj == permission_lines.OWNERS:
            return f": only {self.policy_owners_words()} may" + (", or someone who manages members" if relation == "viewer" else ", and only in person")
        if relation in SCHEME_RELATIONS.values() and obj.startswith("scheme:"):
            lists = self.scheme_lists(obj[7:])
            action = next(a for a, r in SCHEME_RELATIONS.items() if r == relation)
            groups = self.scheme_viewers(obj[7:]) if action == "view" else lists[action]
        elif relation == "starter" and obj.startswith("workflow:") or relation in ("policy_owner", "member_admin", "break_glass"):
            groups = self._groups_on(obj, relation)
        else:
            return ""
        if not groups or EVERYONE in groups:
            return ""
        return f": only {self.group_words(groups)} may"

    # ------------------------------------------------------------------ agents with internet access (web_access.py)
    def is_web_agent(self, member: dict | None) -> bool:
        """Whether the member is an agent the pack gives internet access: it writes nothing in Nova, except the draft of
        a step a person decides on and, where the pack lets it, a comment answering a mention."""
        return web_access.is_web_agent(getattr(self, "pack", None), member)

    def is_answer_only(self, member: dict | None) -> bool:
        """Whether the member only answers and writes nothing else in Nova: an agent with internet access."""
        return self.is_web_agent(member)

    def web_comments(self, member: dict | None) -> bool:
        """Whether the member is a web agent the pack lets answer a person's mention with a comment
        (``[internet.comments]``): the one thing an answer-only agent may write."""
        return web_access.may_comment(getattr(self, "pack", None), member)

    def hears_mentions(self, member: dict | None) -> bool:
        """Whether a person's ``@`` of this member is answered in a thread: any member but one that only answers (an
        agent with internet access), unless the pack lets that web agent comment."""
        return not self.is_answer_only(member) or self.web_comments(member)

    def answer_only_why(self, member: dict | None) -> str:
        return web_access.WHY

    def web_roles(self) -> frozenset:
        """The roles agents with internet access hold, as this hub's members stand now. A member row holds no roles (they
        live in ``authz``: ``roles_of``), so they are read for the few ids the pack names, and only those that exist
        and are agents."""
        out: set = set()
        for mid in web_access.agent_ids(getattr(self, "pack", None)):
            m = self.db.members.get(mid)
            if m and m.get("kind") == "agent":
                out |= set(self.roles_of(mid))
        return frozenset(out)

    WEB_ROUTES = re.compile(r"/api/items/[\w-]+/(claim|complete|release|thinking|model|internet|sources|scratch|parts)")
    WEB_COMMENT_ROUTES = re.compile(r"/api/mentions/mn-[0-9a-f]+/(reply|sources)")  # not /suggest: it only comments
    WEB_ACK_ROUTE = re.compile(r"/api/items/([\w-]+)/ack")  # only its own mention notice (``web_route_ok`` checks it)

    def web_route_ok(self, member: dict, method: str, path: str) -> bool:
        """Whether an agent that only answers may make this call over the HTTP API: an agent with internet access, the
        calls of a step it holds (the hub still decides each one); never a decision, a
        take-over or an acknowledgement. An agent the pack lets comment (``web_comments``) may also answer a mention
        (``/api/mentions/<id>/reply``; the hub checks it is its own, and open) or read the record the mention is on
        (``/api/mentions/<id>/sources``; ``Mentions.read_tool`` makes the same web checks itself) and acknowledge its own open mention
        notice (``/api/items/<id>/ack``; checked here, and again by the bottom guard). Any of them says that its own worker is
        running (``/api/me/alive``), which writes nothing of the organization's."""
        if not (self.is_web_agent(member) and method == "POST"):
            return False
        if path == "/api/me/alive":
            return True
        if self.WEB_ROUTES.fullmatch(path) is not None:
            return True
        if not self.web_comments(member):
            return False
        if self.WEB_COMMENT_ROUTES.fullmatch(path) is not None:
            return True
        ack = self.WEB_ACK_ROUTE.fullmatch(path)  # putting aside its own mention notice, which it can no longer read
        return bool(ack and self.engine.web_mention_ok(ack.group(1), member))

    def web_barred(self, actor: dict, action: str, subject: str = "", run_id: str | None = None) -> None:
        """The bottom of the isolation, called by ``Track.append`` before any event: whatever route reached a write
        (a record, a move, a workflow, work, the outbox, a notice, a mention, the API, an MCP tool), it is on the track
        by its actor in the transaction that makes it, so refusing the event here undoes it.
        A web agent's events are its reads, its internet calls and its refusals, and, on an item that is a step it may
        draft (``Engine.web_work_ok``), taking it, answering it, giving it back and saying what its model was sent
        (``web_access.WORK_ACTIONS``)."""
        if actor.get("kind") != "agent" or not self.is_web_agent(actor):
            return
        on_item = str(subject or "").startswith("item:")
        if action in web_access.ALLOWED_ACTIONS and not (action == "agent.internet" and on_item):
            return
        if action in web_access.WORK_ACTIONS and on_item and self.engine.web_work_ok(subject[5:], actor):
            return
        if action in web_access.MENTION_ACTIONS and self.mentions_answered_by(actor, subject, action):
            return
        if self.web_file_reply(actor, action, subject):
            return  # its answer to a comment inside a file, written into that comment's thread
        if action in ("item.model_used", "notice.acknowledged") and on_item and self.engine.web_mention_ok(
                subject[5:], actor):
            return  # what its model was sent while it answers its mention notice (said whatever it was), and
            # its putting that notice aside when it can no longer read where it was mentioned
        self.db.surviving(lambda: self.track.append(actor, "access.denied", f"member:{actor['id']}", data={
            "relation": "web_agent", "what": action,
            "why": "an agent with internet access writes only the draft of a step a person decides on"}))
        raise Denied(web_access.barred_words(actor, f"do this ({action})", self.answer_only_why(actor)))

    def mentions_answered_by(self, actor: dict, subject: str, action: str = "") -> bool:
        """The bottom guard's question for a comment (``web_barred``): whether this web agent is, right now, answering a
        mention a person made of it on this record (``Mentions.reply`` says which one, for the thread it runs in), the
        pack lets it comment, the mention is its own and still open (one answer per mention: once it is answered only
        the events that close it, ``mention.answered`` and ``follow.told``, go on). False for any other comment, reply or
        event, and for what cannot be read: it fails closed."""
        try:
            if not self.web_comments(actor):
                return False
            now = getattr(self.mentions_now, "row", None)
            row = self.db.mentions.get(now["id"]) if now else None
            if row and row.get("answered") and action not in ("mention.answered", "follow.told"):
                return False
            return bool(row and row["member"] == actor["id"] and row["kind"] == "agent" and row["ref"] == subject
                        and row["by"] != actor["id"] and now["agent"] == actor["id"])
        except Exception:  # noqa: BLE001 - what cannot be read is not allowed
            return False

    def web_file_reply(self, actor: dict, action: str, subject: str) -> bool:
        """Whether this event is the write of this web agent's own reply into the thread of a comment inside a file, which the
        office host is making right now (``mentions_now.file_reply`` says which record and which file, for the thread it runs
        in; the host, ``reply`` of ``EDITING`` in nova/hooks.py, sets it after checking that a person's comment there mentions
        the agent). Only that write's events, on that record and that file;
        False for anything else, and for what cannot be read: it fails closed."""
        try:
            now = getattr(self.mentions_now, "file_reply", None)
            if not now or now["agent"] != actor["id"] or not self.web_comments(actor):
                return False
            return subject == (f"file:{now['blob']}" if action == "file.added" else now["ref"]) \
                and action in web_access.FILE_REPLY_ACTIONS
        except Exception:  # noqa: BLE001 - what cannot be read is not allowed
            return False

    def may_read_file(self, member: dict, ref: str, blob: str, *, but_model: bool = False) -> bool:
        """Whether the member may be shown this file through the record ``ref`` now (``read_file``'s own rule, without
        reading it). ``but_model``: leaving aside that their model is off the premises and the organization has not let
        it read files (:meth:`kept_from_files`)."""
        return self._reads_file_in(member, ref, blob, but_model=but_model)

    def _refuse_people_only_roles(self, target: dict, roles) -> None:
        """A group marked for people only is held by a person: giving it to an agent or a service is refused; one marked
        for agents only is held by an agent or a service: giving it to a person is refused; where it is asked and where it
        is approved."""
        if target.get("kind", "person") == "person":
            alone = sorted(r for r in roles if self.role_agents_only(r))
            if alone:
                names = ", ".join(self._role_name(r) for r in alone)
                raise Denied(f"{target.get('name') or target.get('id')} is a person, and {names} "
                             f"{'is' if len(alone) == 1 else 'are'} for agents only")
            return
        bad = sorted(r for r in roles if self.role_people_only(r))
        if bad:
            names = ", ".join(self._role_name(r) for r in bad)
            raise Denied(f"{target.get('name') or target.get('id')} is not a person, and {names} "
                         f"{'is' if len(bad) == 1 else 'are'} for people only")

    def _refuse_web_roles(self, target: dict, roles) -> None:
        self._refuse_people_only_roles(target, roles)
        try:
            web_access.check_roles(self.pack, target, roles)
        except ValueError as exc:
            raise Denied(str(exc)) from None
        if self.is_web_agent(target):
            self._web_role_problems(target, roles)
        elif target.get("kind") == "agent":
            self._plain_role_problems(target, roles)

    def _plain_role_problems(self, target: dict, roles) -> None:
        """An agent without internet access may not hold a role a workflow in force names on outside work (words written
        outside the organization): among agents, only one with internet access does it (``web_access.plain_barred``). A pack
        that arrives with its members and workflows in one install is refused whole, whatever the order they come in,
        by ``web_access.check_pack``; this is the refusal for a role given later."""
        flows = {w["workflow"].id: w["workflow"] for w in self.workflows()}
        bad = web_access.plain_role_problems(self.pack, roles, flows, self.web_roles())
        if bad:
            no = Denied(f"{target.get('name') or target['id']} has no internet access, so it cannot hold a group whose "
                        f"work reads words written outside the organization: {bad[0]}. Among agents only one with internet "
                        f"access (which writes nothing) does that work. "
                        + ("Give it that first" if self.db.members.exists({"_id": target["id"]}) else
                           "Add it without that group and give it internet access, then give it the group"))
            no.see = ("/settings/data-location#setting-internet", "Internet access, under Settings")
            raise no

    def _web_role_problems(self, target: dict, roles) -> None:
        """Giving an agent that reads outside words a role makes every step of that role in every workflow in force
        outside work: each such workflow must lead what it writes to a person (``web_access.work_problems``)."""
        roles = set(roles)
        held = self.web_roles() | roles
        for w in self.workflows():
            wf = w["workflow"]
            if not any(set(s.takers) & roles for s in wf.steps):
                continue
            bad = web_access.problems_in(self, wf, held)
            if bad:
                raise Denied(f"{target.get('name') or target['id']} has internet access, so it cannot hold a group "
                             f"whose work does not lead what it writes to a person first: the workflow {wf.title} "
                             f"({bad[0]})")

    def is_policy_owner(self, member: dict) -> bool:
        return self.can(member, "policy_owner", "organization:main")

    def policy_owners(self) -> list[dict]:
        """The active people who are policy owners by the lists: whom a notice is for, and who is counted."""
        return [m for m in self.members("person") if m["status"] == "active" and self.is_listed(m, "policy_owner", "organization:main")]

    def policy_owners_words(self) -> str:
        """Who is a policy owner in this organization, as a refusal says it: a policy owner, then the roles that grant it
        ("someone who holds the Director role") and the people it is given to by name, as the grants say, never a
        title another organization uses."""
        tuples = self.authz.read(obj="organization:main", relation="policy_owner")
        roles = sorted({self._role_name(_group_of(t[2])) for t in tuples
                        if _group_of(t[2]) and self._role_known(_group_of(t[2]))})
        people = sorted({m["name"] for t in tuples if t[2].startswith("member:")
                         for m in [self.db.members.get(t[2].removeprefix("member:"))] if m and m.get("status") == "active"})
        who = []
        if roles:
            who.append("someone in the " + roles[0] + " group" if len(roles) == 1 else
                       "someone in one of the groups " + ", ".join(roles))
        if people:
            who.append(", ".join(people))
        return "a policy owner" + (f" ({' or '.join(who)})" if who else "")

    def subject_word(self, ref: str | None = None) -> str:
        """The organization's own word for whom its work is about, in lower case, for sentences: the ``label`` of the
        ``[[subjects]]`` that ``ref`` (a record, or its type) is one of, else of its main subject; "person" without
        a pack."""
        t = str(ref or "").split("/", 1)[0]
        decl = self.pack and (next((sd for sd in self.pack.subjects if t and self.is_a(t, sd["type"])), None)
                              or self.pack.subject)
        label = (decl or {}).get("label") or "person"
        return label if label[:2].isupper() else label.lower()

    def _create_member(self, actor: dict, m: dict, cause: int | None = None) -> dict:
        kind = m.get("kind", "person")
        if kind not in ("person", "agent", "service"):
            raise Invalid(f"a member is a person, an agent or a service, not {kind!r}")
        if not m.get("id") or not m.get("name"):
            raise Invalid("a member needs an id and a name")
        if self.db.members.exists({"_id": m["id"]}):
            raise Invalid(f"there is already a member {m['id']!r}")
        if m.get("external_id") and (kind != "person"
                                     or self.db.members.exists({"external_id": str(m["external_id"])})):
            raise Invalid("a Tapas name is one person's, and one member has it")
        sponsor = m.get("sponsor")
        if kind != "person":
            if not sponsor:
                raise Invalid("an agent or service needs a sponsor: the person accountable for it")
            if refused := self.sponsor_refusal(self.member(sponsor)):
                raise Invalid(refused)
        profile = dict(m.get("profile", {}) or {})
        if kind == "agent":
            if profile.get("frames"):
                raise Invalid(NEVER_FROM_AN_OVERLAY)
            if not str(profile.get("model") or "").strip():  # every agent names the model it answers with
                profile["model"] = default_model()
            profile.setdefault("max_risk", "low")
            profile.setdefault("skills", [])
            if profile["max_risk"] not in RISK_ORDER:
                raise Invalid("max_risk is low, medium or high")
        roles = list(m.get("roles", []))
        known = set(self.db.roles.distinct("_id")) - self.undefined_role_ids()
        for r in roles:
            if r not in known:
                raise Invalid(f"there is no group {r!r}")
        self._refuse_people_only_roles({"id": m["id"], "kind": kind, "name": m["name"]}, roles)
        if kind == "agent":
            self._refuse_web_roles({"id": m["id"], "kind": kind, "name": m["name"]}, roles)
            who = {"id": m["id"], "kind": kind}
            if self.is_answer_only(who) and profile.get("direct_writes"):
                raise Invalid(web_access.barred_words(m, "write directly", self.answer_only_why(who)))
        with self.db:
            self.db.members.insert({"_id": m["id"], "id": m["id"], "kind": kind, "name": m["name"],
                                    "title": m.get("title", ""), "email": m.get("email", ""), "sponsor": sponsor,
                                    "status": "active", "profile": profile, "created_at": utcnow(),
                                    **({"external_id": str(m["external_id"])} if m.get("external_id") else {})})
            tuples = [(f"group:{r}", "member", member_ref(m["id"])) for r in roles]
            if kind == "person":
                tuples.append((f"group:{EVERYONE}", "member", member_ref(m["id"])))
            if sponsor:
                tuples.append((member_ref(m["id"]), "sponsor", member_ref(sponsor)))
            self.authz.write(tuples)
            ev = self.track.append(actor, "member.added", member_ref(m["id"]), cause=cause,
                                   data={"kind": kind, "name": m["name"], "roles": roles, "sponsor": sponsor,
                                         "profile": profile})
            self._keep_member_record(m["id"], ev)
            if kind == "agent":  # its profile is a versioned record from the start: version 1 is what it was added with
                self._record_profile(actor, m["id"], profile, "added with the agent")
        return self.member(m["id"])

    def add_member(self, actor: dict, m: dict) -> dict:
        """A new member. A role that approves changes or manages members is only requested: another policy owner
        gives it (``approve_roles``)."""
        self.require(actor, "member_admin", "organization:main", "add members")
        roles = list(m.get("roles", []) or [])
        held_back = self.held_back_roles(actor, m.get("kind", "person"))
        plain = [r for r in roles if r not in held_back]
        asked = dict(m.get("profile") or {}) if m.get("kind") == "agent" else {}
        if asked.pop("frames", None):
            raise Invalid("an agent is given Frames on its own page, once it is added")
        if asked:  # a new agent may do nothing yet: the skills and risk it asks for are proposed, like any change
            asked = self._check_profile({"max_risk": "low", "skills": [], **asked}, m.get("id") or "")
            asked.setdefault("model", default_model())
            # nor does it start on a model off the premises: that is proposed too, for another person to approve
            start = default_model() if self.off_premises(asked["model"]) else asked["model"]
            m = {**m, "profile": {"model": start, "max_risk": "low", "skills": []}}
        with self.db:
            out = self._create_member(actor, {**m, "roles": plain})
            if len(plain) != len(roles):
                self.set_roles(actor, out["id"], roles)
            if asked and asked != self.member(out["id"])["profile"]:
                self.propose_agent_profile(actor, out["id"], asked, "what it was added to do")
        return self.member(out["id"])

    def _role_name(self, rid: str) -> str:
        return self.role(rid)["name"] if self._role_known(rid) else rid

    def _tell_approvers(self, actor: dict, cause: int | None, exclude: set, title, summary, href: str,
                        waits: str = "", to: list[dict] | None = None) -> list[str]:
        """A notice, on their work, to each active policy owner (or of the members ``to``) who may approve what is waiting: never the one who
        asked (``actor``) nor anyone in ``exclude`` (the member it is for, others who asked, reviewers). ``waits``
        names what waits (``profile:<agent>``, ``agent:<agent>``, ``roles:<member>``, ``module:<id>``): every notice of
        it is closed, for every approver, when it is approved, declined, withdrawn or replaced (``_settle_approval``). ``title`` and
        ``summary`` (words, or pieces: ``nova/notices.py``) are for whoever is a policy owner as they are read, but where ``to`` says whom."""
        from .engine import _item_doc, _new_id, home_run
        who = [m for m in (self.policy_owners() if to is None else to) if m["status"] == "active" and m["id"] != actor.get("id")
               and m["id"] not in exclude]
        if not who:
            return []
        if to is None:
            title, summary = notices.when(title, "Something waited for a policy owner", owner=True), notices.when(summary, owner=True)
        run_id = home_run(self, APPROVAL_WORKFLOW, started_by=actor["id"], cause=cause,
                          ctx={"waiting": cause})
        items = []
        for m in who:
            item_id = _new_id("item")
            self.db.items.insert(_item_doc(
                self, id=item_id, run_id=run_id, step_id="look", kind="notice", role=None, assignee=m["id"],
                persons_only=1, status="open", cause=cause, output={"where": href, **({"waits": waits} if waits else {})},
                **notices.kept(title, summary=summary)))
            items.append(item_id)
        self.track.append(actor, "approval.owners_told", "organization:main", cause=cause,
                          data={"told": [m["id"] for m in who], "items": items})
        return items

    def _settle_approval(self, waits: str) -> None:
        """What waited for a policy owner's approval has been decided (or replaced): its notices are answered, whoever
        got them and whoever decided, so none stays on anyone's work as to do."""
        self.db.items.update({"kind": "notice", "status": {"$in": ["open", "claimed"]}, "output.waits": waits},
                             {"$set": {"status": "done", "updated_at": utcnow()}}, many=True)

    def waiting_approvals(self, actor: dict, alone: bool = False) -> list[dict]:
        """What waits for a second policy owner that ``actor`` may approve: role changes, agents' profiles and
        reviewed modules not yet in force. ``[{"what", "by", "at", "href"}]``, oldest first. Empty for anyone who is
        not a policy owner. ``alone=True``: instead, what only the organization's owner may approve, alone, because the
        two-person rule refuses it to them (they asked for it, wrote it, or reviewed it themselves): each entry is marked
        ``"alone": True``. Empty for anyone but the owner."""
        if actor.get("kind") != "person" or actor.get("status") != "active" or not self.is_policy_owner(actor):
            return []
        if alone and not self.may_approve_alone(actor, "x"):
            return []
        out = self._waiting_approvals(actor, alone)
        return [{**w, "alone": True} for w in out] if alone else out

    def _waiting_approvals(self, actor: dict, alone: bool) -> list[dict]:
        def skip(refused: bool) -> bool:   # the list of plain approvals leaves out what is refused; the alone list what is not
            return (not refused) if alone else refused
        out = []
        for row in self.db.settings.find({"_id": {"$regex": "^role_request:"}}):
            req, mid = row["value"] or {}, row["_id"].removeprefix("role_request:")
            target = self.db.members.get(mid)
            if not target or target["status"] != "active" or actor["id"] == mid and not (alone and self.holds_key(actor)) \
                    or self.ask_refusal(actor, PEOPLE):
                continue
            two, may = self.asked_two(req)
            own = actor["id"] == mid or two and actor["id"] in {req.get("by"), *req.get("asked_by", [])}
            if skip(own) or alone and not may and actor["id"] != mid:
                continue
            roles = ", ".join(self._role_name(r) for r in req.get("roles") or []) or "no groups"
            out.append({"what": f"{target['name']} to hold {roles}", "by": req.get("by"), "at": req.get("at") or "",
                        "href": f"/team/{mid}"})
        for row in self.db.agent_profile_versions.find({"status": "proposed"}):
            target = self.db.members.get(row["agent_id"])
            if not target or self.ask_refusal(actor, AGENTS):
                continue
            two, may = self.asked_two(row)
            own = two and row["author"] == actor["id"]
            if skip(own) or alone and not may:
                continue
            out.append({"what": f"Version {row['version']} of what {target['name']} may do", "by": row["author"],
                        "at": row["created_at"], "href": f"/team/{row['agent_id']}"})
        pages = {"workflow": "/workflows/{}", "block": "/blocks/{}", "action": "/actions/{}", "type": "/define/types/{}",
                 "screen": "/define/screens/{}", "skill": "/define/skills/{}", "gate": "/define/gates/{}", "setup": "/define/setup/{}"}
        for row in self.db.settings.find({"_id": {"$regex": "^retire_request:"}}):
            req = row["value"] or {}
            kind, _, did = row["_id"].removeprefix("retire_request:").partition(":")
            two, may = self.second_person_asked({"rule": req.get("rule")})
            own = two and req.get("by") == actor["id"]
            if kind not in pages or (alone and own and not may) or skip(own):
                continue
            try:
                name = {"workflow": lambda: self.workflow(did)[0].title, "block": lambda: self.block(did)[0].title,
                        "action": lambda: self.action(did)[0].title,
                        "type": lambda: self.record_type(did).label}.get(kind, lambda: did)()
            except Exception:  # noqa: BLE001 - one that cannot be read is named by its id
                name = did
            out.append({"what": f"Retiring the {name} {'record type' if kind == 'type' else kind}"
                                + (f": {req['reason']}" if req.get("reason") else ""),
                        "by": req.get("by"), "at": req.get("at") or "", "href": pages[kind].format(did)})
        out += self.leave_out_waiting(actor, alone)
        out += self._people_waiting(actor, skip, alone)
        out += self._records_waiting(actor, skip)
        sets = set()   # those proposed together are one entry: they are approved once, on a page of their own
        for kind, (table, col) in self.KINDS.items():  # a type, view, skill, workflow or block change somebody proposed
            for row in self.db[table].find({"status": "proposed"}):
                tid = row.get("together")
                if tid in sets:
                    continue
                if row.get("module") or self.approve_refusal(actor, kind, row) or skip(bool(self.approval_refusal(actor, row))):
                    continue  # (one a module's install or upgrade proposed waits on the module's own page; and the
                    # list is the Approve button's: what its author, or whoever may not approve it, is not offered)
                if tid:
                    sets.add(tid)
                    out.append({"what": f"A change to {self.names_together(tid)}", "by": row["author"],
                                "at": row["created_at"], "href": f"/define/together/{tid}"})
                    continue
                href = (f"/define/{self.PAGES[kind][0]}/{row[col]}#v{row['version']}" if kind in self.PAGES else
                        f"/workflows/{row[col]}#v{row['version']}" if kind == "workflow" else f"/{kind}s/{row[col]}")
                name = self._definition_name(kind, row[col], row["source"])
                out.append({"what": f"A change to the {name} {self.PAGES.get(kind, (None, kind))[1]}",
                            "by": row["author"], "at": row["created_at"], "href": href})
        for row in self.policy_waiting():
            if self.policy_ask_refusal(actor, row["kind"]) or skip(bool(self.approval_refusal(actor, row))) \
                    or alone and not self.second_person_asked(row)[1]:
                continue
            out.append({"what": self.policy_words(row)["title"], "by": row["author"], "at": row["created_at"],
                        "href": self.policy_href(row)})
        latest: dict = {}
        for ev in self.track.trusted({"action": "module.code_approved"}, sort=[("seq", ASC)]):
            latest[ev["data"]["module"]] = ev
        for mid, ev in latest.items():
            digest = ev["data"].get("digest")
            if self._same_digest(digest, self._module_digest(mid)) or self._review_passed_by(mid, ev):
                continue
            who = self._reviewers_of_digest(mid, digest)
            if skip(actor["id"] in who) or (alone and who != [actor["id"]]):   # (alone: only their own review is there)
                continue
            out.append({"what": f"The {mid.replace('-', ' ')} module, version {ev['data'].get('version')}, to put into force",
                        "by": ev["actor"], "at": ev["at"], "href": f"/modules/{mid}"})
        for row in self.db.settings.find({"_id": {"$regex": "^module_removal:"}}):
            req, mid = row["value"] or {}, row["_id"].removeprefix("module_removal:")
            if not skip(bool(self.approval_refusal(actor, {"author": req.get("by")}))):
                out.append({"what": f"Removing the {mid.replace('-', ' ')} module", "by": req.get("by"),
                            "at": req.get("at") or "", "href": f"/modules/{mid}"})
        for row in self.db.settings.find({"_id": {"$regex": "^connector_settings_request:"}}):   # named, never the values
            req, cid = row["value"] or {}, row["_id"].removeprefix("connector_settings_request:")
            if not skip(bool(self.approval_refusal(actor, {"author": req.get("by")}))):
                out.append({"what": f"New settings of the {cid.replace('-', ' ')} connector", "by": req.get("by"),
                            "at": req.get("at") or "", "href": f"/modules/{cid}"})
        return sorted(out, key=lambda x: x["at"])

    def _review_passed_by(self, mid: str, review: dict) -> bool:
        """Whether a package was added or dropped since a module's review, and what is offered now is not what was reviewed."""
        if not self.track.trusted({"action": {"$in": ["module.added", "module.dropped"]}, "subject": f"module:{mid}",
                                   "seq": {"$gt": review["seq"]}}, limit=1):
            return False
        try:
            offered = self.offered_module(mid)
            return offered is None or not self._digest_ok(review["data"].get("digest"),
                                                          packmod.load_module(str(offered.folder), run_code=False))
        except (FileNotFoundError, ValueError):
            return True

    def _people_waiting(self, actor: dict, skip, alone: bool) -> list[dict]:
        """For ``_waiting_approvals``: the switch-offs policy owners asked for, and who may connect to an MCP server."""
        from . import mcp
        out = []
        for row in self.db.settings.find({"_id": {"$regex": "^off_request:"}}):
            req, mid = row["value"] or {}, row["_id"].removeprefix("off_request:")
            target = self.db.members.get(mid)
            if not target or target["status"] != "active" or actor["id"] == mid or self.ask_refusal(actor, PEOPLE):
                continue
            two, may = self.asked_two(req)
            own = two and actor["id"] == req.get("by")
            if skip(own) or alone and not may:
                continue
            out.append({"what": f"Switching {target['name']} off: {req.get('reason') or ''}", "by": req.get("by"),
                        "at": req.get("at") or "", "href": f"/team/{mid}"})
        prefix = mcp.REQUEST_SETTING.format("")
        asked = {row["_id"].removeprefix(prefix): row["value"] or {}
                 for row in self.db.settings.find({"_id": {"$regex": f"^{prefix}"}})}
        for s in mcp.servers(self) if asked else ():
            req = asked.get(s["id"])
            if not req or self.ask_refusal(actor, OUTSIDE):
                continue
            two, may = self.asked_two(req)
            own = two and actor["id"] in {req.get("by"), *req.get("asked_by", [])}
            if not (skip(own) or alone and not may):
                out.append({"what": f"Who may connect to the {s['name']} MCP server: {req.get('reason') or ''}",
                            "by": req.get("by"), "at": req.get("at") or "", "href": "/settings/connections"})
        return out

    def approved_alone(self, limit: int = 20) -> list[dict]:
        """The latest approvals the organization's owner made alone, newest first: the sealed, signed events that carry
        ``data.alone`` (``{"seq", "at", "actor", "action", "subject", "version", "reason"}``). What an approval brought with
        it (a profile's listed model) carries it too, unsigned, and is not one of them."""
        rows = self.track.trusted({"data.alone": {"$in": list(self.ALONE_AS)}, "signature": {"$ne": None}}, sort=[("seq", DESC)], limit=limit)
        return [{"seq": r["seq"], "at": r["at"], "actor": r["actor"], "action": r["action"], "subject": r["subject"],
                 "version": r["data"].get("version"), "reason": r["data"].get("alone_reason", "")} for r in rows]

    def versions_approved_alone(self, action: str, subject: str) -> dict[int, str]:
        """The versions of ``subject`` (``type:Visit``, ``member:<an agent's id>``) that were approved alone, each with as what
        (``ALONE_AS``: the organization's owner, or with its key), by the events ``action`` says (``type.approved``, ``agent.profile_approved``)."""
        return {r["data"].get("version"): r["data"]["alone"] for r in
                self.track.trusted({"action": action, "subject": subject, "data.alone": {"$in": list(self.ALONE_AS)}})}

    def privileged_roles(self) -> set[str]:
        """Roles whose holders approve changes or manage members."""
        return {_group_of(t[2])
                for rel in ("policy_owner", "member_admin")
                for t in self.authz.read(obj="organization:main", relation=rel) if _group_of(t[2])}

    def role_reach(self, roles: set[str], actor: dict | None, many: bool = False) -> dict[str, str]:
        """What each group reaches that ``actor`` does not, in words ('reads visits and writes intake forms'), or what
        it reaches at all when ``actor`` is None (``many``: said of several, 'they read', not 'it reads'). Only restricted data classes, emergency
        access and records that are limited to some people count."""
        hub, rclasses = self, self.restricted_classes()
        found: dict[str, dict[str, list[str]]] = {}
        for obj, rel, sub in hub.authz.read():
            if not (sub.startswith("group:") and sub.endswith("#member")):
                continue
            role = sub.removeprefix("group:").removesuffix("#member")
            if role not in roles or (actor is not None and hub.is_listed(actor, rel, obj)):
                continue
            if rel in SCHEME_RELATIONS.values() and obj.startswith("scheme:") and obj[7:] in rclasses:
                found.setdefault(role, {}).setdefault(self._class_label(obj[7:]).lower(), []).append(
                    "reads" if rel == "viewer" else "writes")
            elif rel == "break_glass" and obj == "organization:main":
                found.setdefault(role, {}).setdefault("withheld files in an emergency", []).append("opens")
        for role in hub.limited_groups_beyond(actor) & set(roles):
            found.setdefault(role, {}).setdefault("what is limited to some people", []).append("opens")
        out = {}
        for role, classes in found.items():
            said = (lambda v: v.removesuffix("es") if v.endswith("ches") else v.removesuffix("s")) if many else (lambda v: v)
            parts = [f'{" and ".join(said(v) for v in sorted(set(verbs), reverse=True))} {what}' for what, verbs in classes.items()]
            out[role] = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
        return out

    def role_wait_reasons(self, me: dict | None, kind: str = "person", sponsor: dict | None = None) -> dict[str, str]:
        """Why each group the viewer may not give at once waits for a second policy owner, in words; and, for an agent
        or a service, the groups its sponsor does not reach (giving one would be refused). Groups not named are given
        at once."""
        hub = self
        one = setup_flow.second(self.ask_rule(PEOPLE)[0])
        if me is None:
            return {r: f"{one} approves" for r in hub.privileged_roles()}
        priv, beyond = hub.privileged_roles(), hub.beyond_roles(me)
        data = hub.data_roles() if kind != "person" else set()
        out: dict[str, str] = {}
        mine = self.role_reach(beyond, me)
        for r in beyond:
            out[r] = f"{one} approves: it {mine.get(r, 'reaches information')}, which you do not"
        for r in priv - beyond:
            out[r] = f"{one} approves: it approves changes or manages members"
        reach = self.role_reach(data - beyond - priv, None)
        for r in data - beyond - priv:
            out[r] = (f"{one} approves: it {reach.get(r, 'reaches restricted information')}, "
                      f"for an {kind}")
        if sponsor is not None:
            sp_beyond = hub.beyond_roles(sponsor)
            theirs = self.role_reach(sp_beyond, sponsor)
            for r in sp_beyond:
                out[r] = (f"its owner does not reach this: it {theirs.get(r, 'reaches information')}, which "
                          f"{sponsor['name']} does not")
        return out

    def role_request(self, mid: str) -> dict | None:
        return self.db.get_setting(f"role_request:{mid}")

    def restricted_classes(self) -> set[str]:
        """Data classes an agent or service is given access to only with a second policy owner's approval: every
        class, unless the pack marks it ``restricted = false`` (an organization's opening hours, say), and the lists of every
        permission specification but Standard, whose lists are the classes'."""
        open_ = {d["id"] for d in (self.pack.all_data_classes() if self.pack else []) if d.get("restricted") is False}
        return (set(self.db.data_classes.distinct("_id")) - open_) | set(permission_lines.named_lists(self))

    def data_roles(self) -> set[str]:
        """Roles that read or write a restricted data class. Giving one to an agent or a service is approved by a
        second policy owner, so that a member admin cannot give a puppet access they would not get themselves."""
        return {_group_of(t[2])
                for dc in self.restricted_classes() for rel in SCHEME_RELATIONS.values()
                for t in self.authz.read(obj=f"scheme:{dc}", relation=rel) if _group_of(t[2])}

    _reach_local = threading.local()  # per thread: a page served in another thread never reads this one's

    @property
    def _reach_memo(self) -> dict | None:
        return getattr(self._reach_local, "memo", None)

    @_reach_memo.setter
    def _reach_memo(self, value: dict | None) -> None:
        self._reach_local.memo = value

    @contextmanager
    def reach_memo(self):
        """Within it, what roles reach (``beyond_roles``) is read once per actor: for a page or a sweep that asks
        about many members (every policy owner, every agent), not once per question."""
        if self._reach_memo is not None:
            yield
            return
        self._reach_memo = {}
        try:
            yield
        finally:
            self._reach_memo = None

    def _role_reach_grants(self) -> dict[tuple, set]:
        """The role grants that reach restricted data: (relation, object) -> the roles granted it. Read from those
        objects only (each restricted class, and the organization's break_glass), never the whole tuple store."""
        memo = self._reach_memo
        if memo is not None and "grants" in memo:
            return memo["grants"]
        out: dict[tuple, set] = {}
        objs = [(rel, f"scheme:{dc}") for dc in sorted(self.restricted_classes()) for rel in SCHEME_RELATIONS.values()]
        for rel, obj in [*objs, ("break_glass", "organization:main")]:
            for _, _, sub in self.authz.read(obj=obj, relation=rel):
                if _group_of(sub):
                    out.setdefault((rel, obj), set()).add(_group_of(sub))
        if memo is not None:
            memo["grants"] = out
        return out

    def beyond_roles(self, actor: dict) -> set[str]:
        """Roles that reach further than the actor does themselves: reading or writing a restricted data class they
        may not, opening what a person asked to withhold, or on a limit that keeps the actor out
        (``limited_groups_beyond``: a private space's, too). Giving one to anyone waits for a second policy owner,
        so a member admin never reaches a client's file, or a private space, through an account they hand out (a
        person's included)."""
        memo = self._reach_memo
        key = ("beyond", actor.get("id"), actor.get("status"))
        if memo is not None and key in memo:
            return set(memo[key])
        out = set()
        for (rel, obj), roles in self._role_reach_grants().items():
            if roles - out and not self.is_listed(actor, rel, obj):
                out |= roles
        out |= self.limited_groups_beyond(actor)
        if memo is not None:
            memo[key] = set(out)
        return out

    def held_back_roles(self, actor: dict, kind: str = "person") -> set[str]:
        """Roles the actor's say alone does not give a member of this kind: a second policy owner approves them."""
        return (self.privileged_roles() | self.beyond_roles(actor)
                | (self.data_roles() if kind != "person" else set()))

    def reach_beyond(self, actor: dict, mid: str, roles: set | None = None) -> list[str]:
        """What the member reaches that the actor does not themselves, as names: their roles (or ``roles``, say a
        change waiting for approval too) beyond the actor's reach, and restricted data granted to them directly.
        Whoever issues a member's credential, or sponsors an agent, can act as it: they must reach as far."""
        target = self.member(mid)
        held = set(target["roles"]) if roles is None else set(roles)
        out = [self.role(r)["name"] if self._role_known(r) else r for r in sorted(held & self.beyond_roles(actor))]
        rclasses = self.restricted_classes()
        for obj, rel, _ in self.authz.read(subject=member_ref(mid)):
            if (rel in SCHEME_RELATIONS.values() and obj.startswith("scheme:")
                    and obj.removeprefix("scheme:") in rclasses and not self.is_listed(actor, rel, obj)):
                out.append(f"{'reader' if rel == 'viewer' else 'writer'} of {obj.removeprefix('scheme:')}")
        # and a directive that lets the member see what it keeps from the actor: acting as the member would open
        # the file the subject kept from them
        if self.restrictions.allows_beyond(target, actor):
            out.append(f"a file whose directive keeps it from {actor.get('name') or actor['id']}")
        return list(dict.fromkeys(out))

    def sponsors_out_of_reach(self) -> list[dict]:
        """Switched-on agents and services whose sponsor does not reach what they do (``reach_beyond`` not empty):
        ``[{"id", "sponsor", "beyond": [...]}]``. A pack upgrade or a module that widens a role's grants, or a hub
        set up before the rule, can leave one; a member admin names a sponsor who reaches as far."""
        out = []
        with self.reach_memo():
            for m in self.members():
                if m["kind"] == "person" or m["status"] != "active":
                    continue
                sp = self.db.members.get(m.get("sponsor") or "")
                beyond = self.reach_beyond(sp, m["id"]) if sp else ["no sponsor"]
                if beyond:
                    out.append({"id": m["id"], "sponsor": m.get("sponsor") or "", "beyond": beyond})
        return out

    def reach_sweep(self, actor: dict | None, why: str) -> dict:
        """After grants widen (a pack upgrade, a module installed or upgraded) and when the hub starts: end the
        credentials whose issuer no longer reaches as far (``credentials_within_reach``), and put on the track the
        agents and services whose sponsor does not reach them, so nothing of it goes unreported."""
        actor = actor or {"id": "hub", "kind": "automation", "name": "Nova"}
        with self.reach_memo():
            ended = self.credentials_within_reach(actor, why)
            out_of_reach = self.sponsors_out_of_reach()
        if ended or out_of_reach:
            self.track.append(actor, "access.reach_checked", "organization:main",
                              data={"why": why, "credentials_ended": ended, "sponsors_out_of_reach": out_of_reach})
        return {"credentials_ended": ended, "sponsors_out_of_reach": out_of_reach}

    def credentials_within_reach(self, actor: dict, why: str) -> list[str]:
        """End every credential whose issuer no longer reaches as far as its holder: after someone's roles are taken
        away, or a directive starts allowing a member it keeps from their issuer. An agent's or service's tokens end
        when its sponsor falls short (a member admin names a sponsor who reaches as far, who issues new ones); a
        person's passphrase set with a code from someone who falls short is cleared, with their tokens and sessions
        (a policy owner who reaches as far issues a new code), and so is that of somebody who decides here by now, set with a
        code that one person alone gave (``_ends_if_by_one``). Returns the names of the members affected."""
        hit = []
        with self.reach_memo():
            self._credentials_sweep(actor, why, hit)
        return hit

    def _credentials_sweep(self, actor: dict, why: str, hit: list) -> None:
        for m in self.members():
            if m["status"] != "active":
                continue
            if m["kind"] != "person":
                sp = self.db.members.get(m.get("sponsor") or "")
                if (sp and self.db.tokens.find_one({"member": m["id"], "revoked": 0})
                        and self.reach_beyond(sp, m["id"])):
                    self._revoke_all(actor, m["id"], f"its sponsor no longer reaches what it does ({why})")
                    hit.append(m["name"])
                continue
            row = self.db.passphrases.get(m["id"]) or {}
            if self._ends_if_by_one(actor, m["id"], old=False):
                hit.append(m["name"])
                continue
            issuer = self.db.members.get(row.get("issued_by") or "")
            if issuer and issuer["id"] != m["id"] and self.reach_beyond(issuer, m["id"]):
                self._clear_passphrase(actor, m["id"], f"set with a setup code from someone who no longer reaches "
                                                      f"what they do ({why})")
                hit.append(m["name"])

    def _clear_passphrase(self, actor: dict, mid: str, why: str) -> None:
        self.db.passphrases.delete({"_id": mid})
        self._revoke_all(actor, mid, why)  # tokens made while it was in force too, and its sessions
        self.end_sessions(mid)
        self.track.append(actor, "credential.passphrase_cleared", member_ref(mid), data={"why": why})

    def _request_for(self, actor: dict, mid: str, **change) -> dict:
        """Put a change into the member's waiting role request, keeping everyone who asked: none of them approves
        it."""
        req = self.role_request(mid) or {}
        asked = list(dict.fromkeys([*req.get("asked_by", [req["by"]] if req.get("by") else []), actor["id"]]))
        req = {**req, **change, "by": actor["id"], "asked_by": asked, "at": utcnow(), "rule": self.kept_rule(PEOPLE, self.role_request(mid))}
        if "roles" not in req:
            req["roles"] = sorted(self.member(mid)["roles"])
        self.db.set_setting(f"role_request:{mid}", req)
        return req

    def set_roles(self, actor: dict, mid: str, roles: list[str]) -> dict:
        """Change a member's roles. Taking roles away, or giving ordinary ones, applies now; giving a role that
        approves changes or manages members waits for a second policy owner (two people for every change).

        A policy owner who does not manage members may ask too: then the whole change waits for a second policy
        owner. Two policy owners together are the organization's way back when its only member admin is gone."""
        admin = self.can(actor, "member_admin", "organization:main")
        if not admin and not (actor.get("kind") == "person" and self.is_policy_owner(actor)):
            self.require(actor, "member_admin", "organization:main", "change groups")
        target = self.member(mid)
        if target["id"] == actor["id"] and not self.with_key(actor, "member", member_ref(mid)):
            raise Denied("nobody changes their own groups")
        known = set(self.db.roles.distinct("_id")) - self.undefined_role_ids()
        roles = list(dict.fromkeys(roles))
        bad = [r for r in roles if r not in known]
        if bad:
            raise Invalid(f"there is no group {', '.join(bad)}")
        before = set(target["roles"])
        wanted = set(roles)
        theirs = self.sign_in_gave(target)
        if theirs - wanted:  # it would come back at their next visit
            raise Invalid(f"{', '.join(self._role_name(r) for r in sorted(theirs - wanted))} came with {target['name']}'s "
                          f"sign-in: it goes when they leave the group there that gives it, or when the list of what each "
                          f"group gives changes (Settings, Groups from signing in)")
        if wanted - before:
            self._refuse_web_roles(target, wanted)  # refused when asked, not only when approved
        if SPONSORS in before - wanted:
            self._sponsors_nothing(target)
        raised = (wanted - before) & self.privileged_roles()
        if raised and target["kind"] != "person":
            raise Invalid("only a person may hold a group that approves changes or manages members")
        # an agent or service reaching restricted data, or anyone reaching further than the one asking: a second
        # policy owner approves
        raised = (wanted - before) & self.held_back_roles(actor, target["kind"])
        if not admin:  # two policy owners together: all of it waits for the second
            raised = wanted ^ before
            if not raised:
                return target
        with self.db:
            if raised:
                req = self._request_for(actor, mid, roles=sorted(wanted), **({"sign_in": sorted(theirs)} if theirs else {}))
                self._settle_approval(f"roles:{mid}")  # a new request replaces the one that waited
                seq = self.track.append(actor, "member.roles_requested", member_ref(mid),
                                        data={"roles": sorted(wanted), "needs_approval": sorted(raised),
                                              **({} if admin else {"by_policy_owners": True})})
                two = self.asked_two(req)[0]
                self._tell_approvers(actor, seq, {mid, *(req.get("asked_by", []) if two else ())},
                                     ["Groups for ", notices.who(target), " wait for your approval"],
                                     [notices.who(actor), " asked that ", notices.who(target), " hold "
                                      f"{', '.join(self._role_name(r) for r in sorted(wanted)) or 'no groups'}. {schema.sentence(setup_flow.second(two))} approves it, "
                                      "or declines it, on ", notices.who(target), "'s page in the team."], f"/team/{mid}", waits=f"roles:{mid}")
                if not admin:
                    return self.member(mid)
                wanted -= raised  # the rest applies now
            else:
                self.db.del_setting(f"role_request:{mid}")
            self._apply_roles(actor, mid, before, wanted)
        return self.member(mid)

    def approve_roles(self, actor: dict, mid: str, alone: str = "") -> dict:
        """A second policy owner gives the roles another member admin (or policy owner) asked for. The organization's owner,
        given a reason in ``alone``, may approve what they asked for themselves (never a change to their own groups, but by whoever holds the
        organization's key, and then no group that opens what the lists don't: ``shut_groups``)."""
        if actor.get("kind") != "person":
            raise Denied("a group change is approved by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "approve a group change")
        req = self.role_request(mid)
        if not req:
            raise Invalid("there is no group change waiting for approval")
        if why := self.ask_refusal(actor, PEOPLE):
            raise Denied(why)
        two, may = self.asked_two(req)
        asked, target, own = {req["by"], *req.get("asked_by", [])}, self.member(mid), actor["id"] == mid
        excused = own or two and actor["id"] in asked
        if own and (shut := (set(req["roles"]) - set(target["roles"])) & self.shut_groups(actor)):
            raise Denied(f"another policy owner puts you in {_and(sorted(map(self._role_name, shut)))}: it opens what somebody limited, or made private")
        extra = self._alone_data(actor, alone, excused and (may or not two)) if not own or self.with_key(actor, "member", member_ref(mid)) else {}
        if excused and not extra:
            raise Denied("a group change is approved by a policy owner other than the one who asked, and not by the "
                         "member it is for" if two else "a group change is not approved by the member it is for")
        if target["status"] != "active":
            raise Invalid(f"{target['name']} is switched off")
        with self.db:
            self.db.del_setting(f"role_request:{mid}")
            self._settle_approval(f"roles:{mid}")
            # what came with their sign-in is as it is now, not as it was when this was asked
            wanted = (set(req["roles"]) - set(req.get("sign_in") or ())) | self.sign_in_gave(target)
            self._apply_roles(actor, mid, set(target["roles"]), wanted, approved_from=req["by"], alone=extra)
        return self.member(mid)

    def withdraw_roles(self, actor: dict, mid: str) -> None:
        if not self.is_policy_owner(actor):
            self.require(actor, "member_admin", "organization:main", "withdraw a group change")
        with self.db:
            if self.role_request(mid):
                self.db.del_setting(f"role_request:{mid}")
                self._settle_approval(f"roles:{mid}")
                self.track.append(actor, "member.roles_withdrawn", member_ref(mid))

    def _apply_roles(self, actor: dict, mid: str, before: set, after: set, approved_from: str | None = None,
                     alone: dict | None = None, why: dict | None = None) -> None:
        if before == after:
            return
        with self.db:
            owners, admins = self.policy_owner_count(), len(self.member_admins())
            # every refusal before the first authz write: an external authorizer (OpenFGA) does not roll back with
            # the database, so a refusal after it would leave the roles granted there
            target = self.member(mid)
            if SPONSORS in before - after:
                self._sponsors_nothing(target)
            if after - before:
                self._refuse_web_roles(target, after)  # an agent with internet access is given no role that writes
            if target["status"] == "active" and target["kind"] == "person":
                def lose(rel):
                    return self.is_listed(target, rel, "organization:main") and not self._held_through(mid, rel, after)
                self._keep_a_policy_owner(owners, now=owners - (1 if lose("policy_owner") else 0), without=mid)
                self._keep_a_member_admin(admins, now=admins - (1 if lose("member_admin") else 0))
            if after - before and target["kind"] != "person":
                self._sponsor_reaches(target, after - before)
            self.authz.delete([(f"group:{r}", "member", member_ref(mid)) for r in before - after])
            self.authz.write([(f"group:{r}", "member", member_ref(mid)) for r in after - before])
            self._keep_a_policy_owner(owners)
            self._keep_a_member_admin(admins)
            if after - before:
                self._credentials_within_reach(actor, mid, after - before)
            if before - after:  # whoever lost roles may no longer reach what they sponsor, or gave a code for
                self.credentials_within_reach(actor, f"{self.member(mid)['name']}'s groups changed")
            seq = self.track.append(actor, "member.roles_changed", member_ref(mid),
                              data={"added": sorted(after - before), "removed": sorted(before - after),
                                    **({"asked_by": approved_from} if approved_from else {}), **(alone or {}),
                                    **(why or {})},
                              signed=({"member": mid, "added": sorted(after - before), "removed": sorted(before - after),
                                       "meaning": (self._alone_meaning if alone else str)(f"I give {target['name']} these groups")}
                                      if alone or approved_from and actor.get("kind") == "person" else None))
            self.left_groups(actor, mid, before - after, seq)

    def _held_through(self, mid: str, rel: str, roles: set) -> bool:
        """Whether the member would still hold ``rel`` on the organization holding exactly ``roles``: granted to them
        directly, or through one of those roles (``owner`` implies both organization relations)."""
        sets = {member_ref(mid), *(_group_set(r) for r in roles)}
        return any(t[2] in sets for r in (rel, "owner") for t in self.authz.read(obj="organization:main", relation=r))

    def _sponsor_reaches(self, target: dict, added: set) -> None:
        sp = self.db.members.get(target.get("sponsor") or "")
        if sp and sp["id"] != target["id"] and self.reach_beyond(sp, target["id"], added):
            raise Invalid(f"{target['name']}'s sponsor does not reach what those groups reach: name a sponsor who "
                          f"does first (whoever sponsors it issues its credentials and can act through it)")

    def _credentials_within_reach(self, actor: dict, mid: str, added: set) -> None:
        """A member given roles that reach further than whoever issued their credential: that credential ends.
        A person's passphrase set with a setup code from such an issuer is cleared (and unused codes from them
        superseded), so a policy owner who reaches as far issues a fresh one; an agent's sponsor must reach as far
        as the agent, so its tokens end and the approval is refused while its sponsor does not."""
        target = self.member(mid)

        def short(who):  # the same rule as at issue time: reach_beyond, direct grants and directives included
            if not who or who == mid:
                return False
            m = self.db.members.get(who)
            return bool(m) and bool(self.reach_beyond(m, mid, added))
        if target["kind"] != "person":
            self._sponsor_reaches(target, added)
            return
        if added & self.privileged_roles():   # and one person alone knows no way in as somebody who decides here
            self._ends_if_by_one(actor, mid)
        for row in self.db.setup_codes.find({"member": mid, "used_at": None}):
            if short(row.get("issued_by")):
                self.db.setup_codes.set(row["code_hash"], {"used_at": "superseded " + utcnow()})
        row = self.db.passphrases.get(mid)
        if row and short(row.get("issued_by")):
            self._clear_passphrase(actor, mid, "set with a setup code from someone who does not reach the groups now "
                                               "given: a policy owner who does issues a new one")

    MIN_POLICY_OWNERS = 2  # two approve each change; the organization's owner alone is enough (``_keep_a_policy_owner``)

    ALONE_REASON_MAX = 300
    alone_via = ""  # set by the command line (``"command line"``): the owner's alone approvals say how they were made

    def policy_owner_count(self) -> int:
        """Active people who are policy owners."""
        return len(self.policy_owners())

    def is_organization_owner(self, member: dict) -> bool:
        """Whether this member holds the organization's ``owner`` relation directly (``("organization:main", "owner",
        member:<id>)``): not through a group, and whatever their status or kind (``_owner_alone`` asks for those)."""
        return member_ref(member["id"]) in {t[2] for t in self.authz.read(obj="organization:main", relation="owner")}

    def organization_owners(self) -> list[dict]:
        """Active people who hold the ``owner`` relation."""
        return [m for m in self.members("person") if m["status"] == "active" and self.is_organization_owner(m)]

    def _owner_alone(self, actor: dict, reason: str) -> dict:
        """The check for approving a change alone, as the organization's owner or with its key, and the data the approval's event carries:
        ``{"alone": "owner", "alone_reason": reason}`` (``"key"`` for whoever holds the key and is not the owner). Refused (``Denied``) for
        anyone who is not an active person holding the ``owner`` relation directly, or the key (an agent, a service, a policy owner by group,
        an owner who is switched off, a model acting for the owner: ``nova/acting.py``) and for a reason that is empty or longer than
        ``ALONE_REASON_MAX`` characters."""
        row = self.db.members.get(actor.get("id") or "") or {}
        if (actor.get("kind") != "person" or row.get("kind") != "person" or row.get("status") != "active"
                or acting.is_model(actor) or not ((owner := self.is_organization_owner(actor)) or self.with_key(actor, "alone", "organization:main"))):
            raise Denied("only the organization's owner, an active person, may approve alone")
        reason = " ".join(str(reason or "").split())
        if not reason:
            raise Denied("approving alone needs a reason")
        if len(reason) > self.ALONE_REASON_MAX:
            raise Denied(f"the reason for approving alone is at most {self.ALONE_REASON_MAX} characters")
        return {"alone": "owner" if owner else "key", "alone_reason": reason, **({"via": self.alone_via} if self.alone_via else {})}

    def _alone_data(self, actor: dict, reason: str, refused: bool) -> dict:
        """What an approval carries when the organization's owner makes it alone: ``_owner_alone``'s data, or ``{}`` for a plain
        approval. A reason given is always checked (someone who is not the owner is ``Denied``); it marks the approval only
        where the two-person rule would have refused it (``refused``): where someone else asked, the owner approves as a
        second person and nothing is marked alone."""
        if not str(reason or "").strip():
            return {}
        data = self._owner_alone(actor, reason)
        return data if refused else {}

    def _review_alone(self, actor: dict, reviewers: list[str], alone: str) -> dict | None:
        """Whether code is reviewed enough to be put into force by ``actor``: ``{}`` when another policy owner reviewed exactly
        these files (a plain install or upgrade); the owner's alone data when the only review is their own and they gave a
        reason (alone: the review and putting it into force are two acts by the one person); None when it is not reviewed
        enough. A reason from anyone but the owner is ``Denied``."""
        if [r for r in reviewers if r != actor["id"]]:
            self._alone_data(actor, alone, False)   # (checked, whoever the reason is from; it marks nothing here)
            return {}
        if actor["id"] in reviewers:
            return self._alone_data(actor, alone, True) or None
        self._alone_data(actor, alone, True)   # not the owner: refused in words; the owner who reviewed nothing: None below
        return None

    ALONE_AS = {"owner": "as the organization's owner", "key": "with the organization's key"}   # by an approval's ``alone``

    def alone_as(self, member: dict | None = None) -> str:
        """How ``member``, or whoever is on a page here, approves alone, in words. Whoever is both does it as the owner."""
        who = member["id"] if member else next(iter(acting.here()), "")
        return self.ALONE_AS["key" if who and (self.key_holder() or {}).get("id") == who and not self.is_organization_owner({"id": who}) else "owner"]

    def _alone_meaning(self, meaning: str) -> str:
        return f"{meaning}, approved alone, {self.alone_as()}"

    def may_approve_alone(self, actor: dict, refusal: str | None) -> bool:
        """Whether a page should offer "approve alone" to ``actor`` for a change whose plain approval is refused with
        ``refusal`` (None where it is not refused): they are the organization's owner, an active person, or hold its key, and the two-person
        rule is what stops them."""
        if not refusal:
            return False
        try:
            self._owner_alone(actor, "x")
        except HubError:
            return False
        return True

    def _keep_a_policy_owner(self, before: int | None = None, *, now: int | None = None, without: str | None = None) -> None:
        """Changes are approved by a second policy owner, so an organization needs two; one is enough when that one is the
        organization's owner, who may approve alone. Refuse whatever takes it below two (or leaves none). With fewer than
        two, the server holder adds one: ``nova owners recover``.
        ``now``: the count a change would leave, checked before it is written; ``without``: for the check before the write only: the member
        that change takes out of the count, so it knows who the one left is (after the write, they are already out)."""
        now = self.policy_owner_count() if now is None else now
        if now == 0:
            raise Invalid("that would leave the organization with no active policy owner to approve changes")
        if before is not None and now < before and now < self.MIN_POLICY_OWNERS:
            left = [m for m in self.policy_owners() if m["id"] != without]
            owners = self.organization_owners()
            sole = len(left) == 1 and self.is_organization_owner(left[0])
            if sole and self.owner_may_stand_in():
                return  # the owner approves everything alone
            named = f" ({' and '.join(m['name'] for m in owners)} is the owner but would not be left)" if owners else ""
            if sole:
                asks = " and ".join(f"{f.title}'s" for f in self.flows_without_owner())
                raise Invalid(f"that would leave {left[0]['name']} the only policy owner, and {asks} workflow asks for a second person "
                              f"without letting the organization's owner approve alone. Add \"{setup_flow.ALONE_WORDS}\" to that "
                              f"workflow, or give another person a policy owner's group first")
            raise Invalid(f"that would leave the organization with {now} active policy owner; changes need a second one "
                          f"to approve them, or the organization's owner{named}. Give another person a policy owner's "
                          f"group first")

    def recover_policy_owner(self, mid: str, reason: str = "") -> dict:
        """The recovery path when fewer than two active policy owners are left (one left, was ill, or locked the
        other out): whoever holds the server and the track's secret makes an active person a policy owner. The
        track records that the server holder did it, not a member."""
        if not self.track.holds_secret():
            raise Denied("this server does not hold the secret that sealed the track: set NOVA_SECRET to it")
        target = self.member(mid)
        if target["kind"] != "person" or target["status"] != "active":
            raise Invalid("a policy owner is an active person")
        if self.is_listed(target, "policy_owner", "organization:main"):
            raise Invalid(f"{target['name']} is already a policy owner")
        if self.policy_owner_count() >= self.MIN_POLICY_OWNERS:
            raise Denied("the organization has two active policy owners: a member admin asks and a second policy owner "
                         "approves (nova member groups / approve-groups; the organization's owner may approve alone, "
                         "with --alone)")
        def granted(rel):
            return {_group_of(t[2])
                    for t in self.authz.read(obj="organization:main", relation=rel) if _group_of(t[2])}
        owner_roles = granted("policy_owner")
        # the role that approves changes and does not also manage members, if the organization has one
        role = (sorted(owner_roles - granted("member_admin")) or sorted(owner_roles) or [None])[0]
        holder = {"id": "server-holder", "kind": "installer"}
        with self.db:
            if role:
                self.authz.write([(f"group:{role}", "member", member_ref(mid))])
            else:
                self.authz.write([("organization:main", "policy_owner", member_ref(mid))])
            self.db.del_setting(f"role_request:{mid}")
            self.track.append(holder, "member.owner_recovered", member_ref(mid),
                              data={"role": role, "reason": reason, "by": "the holder of the server and its secret",
                                    "policy_owners_before": self.policy_owner_count() - 1})
            self._ends_if_by_one(holder, mid)
        return {**self.member(mid), "role": role or "policy_owner"}

    # ------------------------------------------------------------------ someone to manage members
    def member_admins(self) -> list[dict]:
        """Switched-on people who manage members (add people, change roles, switch someone off)."""
        return [m for m in self.members("person") if m["status"] == "active" and self.is_listed(m, "member_admin", "organization:main")]

    def member_admin_warning(self) -> str | None:
        """What to tell an organization that has only one person (or nobody) who manages members."""
        admins = self.member_admins()
        if len(admins) == 1:
            return (f"{admins[0]['name']} is the only person who manages members. If they leave, another policy owner "
                    f"asks to switch them off, and a second one approves (or, with no second one, whoever holds the "
                    f"server: nova owners approve-switch-off); two policy owners together then give the group to "
                    f"someone else. Give a second person a group that manages members.")
        if not admins:
            return ("Nobody switched on manages members. Two policy owners together can give someone a group that "
                    "does: one asks, the other approves.")
        return None

    def _keep_a_member_admin(self, before: int, *, now: int | None = None) -> None:
        """Refuse whatever leaves the organization with nobody who manages members (it had someone before)."""
        if before and not (len(self.member_admins()) if now is None else now):
            raise Invalid("that would leave nobody who manages members (adds people, changes groups, switches someone "
                          "off): give another person a group that manages members first")

    # ------------------------------------------------------------------ the off switch
    def dependents(self, mid: str) -> list[dict]:
        """The switched-on agents and services a person sponsors. They stop with their sponsor, and their credentials
        end for good, unless each is handed to a new sponsor first: what the switch-off form shows and asks about."""
        target = self.member(mid)
        if target["kind"] != "person":
            return []
        rows = [self.member(r["id"]) for r in self.db.members.find({"sponsor": mid, "status": "active"},
                                                                   sort=[("name", ASC)], fields=["id"])]
        going = {mid} | {m["id"] for m in rows}
        out = []
        for m in rows:
            out.append({"id": m["id"], "name": m["name"], "kind": m["kind"], "roles": m["roles"],
                        "credentials": self.db.tokens.count({"member": m["id"], "revoked": 0}),
                        "only_holder_of": [r for r in m["roles"]
                                           if not [h for h in self.active_holders(r) if h["id"] not in going]]})
        return out

    def _dependents_plan(self, target: dict, hand_over: dict | None, stop) -> dict:
        """What becomes of each agent or service the target sponsors: handed to a new sponsor, or stopped, each one
        chosen. Nothing stops without someone saying so."""
        deps = self.dependents(target["id"])
        hand_over = {str(k): str(v) for k, v in (hand_over or {}).items() if v}
        ids = {d["id"] for d in deps}
        if stop is True or stop == "all":
            stop = [d["id"] for d in deps if d["id"] not in hand_over]
        stop = [str(x) for x in (stop or [])]
        problems = [f"{x} is not an agent or service {target['name']} sponsors" for x in [*hand_over, *stop]
                    if x not in ids]
        problems += [f"{x} is both handed over and stopped" for x in set(hand_over) & set(stop)]
        for aid, sp in hand_over.items():
            new = self.db.members.get(sp)
            if not new or new["kind"] != "person" or new["status"] != "active" or sp == target["id"]:
                problems.append(f"{aid}: a new sponsor is a switched-on person other than {target['name']}")
            elif refused := self.sponsor_refusal(new):
                problems.append(f"{aid}: {refused}")
            elif aid in ids and self.reach_beyond(new, aid):
                problems.append(f"{aid}: {new['name']} does not reach what it does "
                                f"({', '.join(self.reach_beyond(new, aid))}): name a sponsor who does")
        undecided = [d for d in deps if d["id"] not in hand_over and d["id"] not in stop]
        for d in undecided:
            what = [f"{d['credentials']} live credential{'s' if d['credentials'] != 1 else ''} end for good"
                    if d["credentials"] else "", f"nobody else holds {', '.join(d['only_holder_of'])}"
                    if d["only_holder_of"] else ""]
            problems.append(f"{d['name']} stops" + (f" ({'; '.join(w for w in what if w)})" if any(what) else "")
                            + ": hand it to a new sponsor, or say that it may stop")
        if problems:
            names = ", ".join(d["name"] for d in deps)
            raise Invalid(f"{target['name']} sponsors {names}: choose a new sponsor for each, or say that it stops",
                          problems)
        return {"hand_over": hand_over, "stop": stop}

    def switch_off_work(self, mid: str, viewer: dict | None = None) -> list[dict]:
        """The pieces of people's work a person holds, each told as the switch-off form asks about it: ``{"id",
        "title", "about", "role", "people", "may_name"}``. ``people`` are the active people who could take it
        (``Engine.reassign_options``, but for the one going), where there is a role to hold it; a piece of one person's
        own work (no role) goes to no one else, so it is only left raised, as it always was. ``viewer`` is who asks
        (and, in the form, who chooses): ``about`` is the record's title as they may read it, and ``may_name`` says
        whether they may give the piece to a named person (``Engine.may_reassign``: a step's ``reassign_by``, or the
        escalation role, or a policy owner); otherwise it can only go back to the queue."""
        out, reaches = [], {}  # (a person's reach is built once for every piece)
        if viewer:
            reaches[viewer["id"]] = self.reach(viewer)
        for item in self.engine.work_of(mid):
            if not item.get("role"):
                continue
            run = self.engine.run(item["run_id"])
            out.append({"id": item["id"], "title": self.engine.what(self.engine.item_told(viewer, item, reaches[viewer["id"]] if viewer else None)),
                        "about": (self.run_title(viewer, run, reaches[viewer["id"]]) if viewer else run.get("title")) or "",
                        "role": item["role"], "due_at": item.get("due_at"),
                        "may_name": viewer is None or self.engine.may_reassign(viewer, item),
                        "people": [m for m in self.engine.reassign_options(item, reaches) if m["id"] != mid]})
        return out

    def _work_plan(self, target: dict, work: dict | None, *, actor: dict | None = None, strict: bool = True) -> dict:
        """Who takes each piece of ``target``'s work when they are switched off, as ``{item: person | "queue"}``, checked:
        each item is one of theirs and each person is switched on, is not them, could do the work, and is named by
        someone who may reassign that piece (``actor``; ``Engine.may_reassign``). ``strict`` refuses a choice that no
        longer holds in words; else it goes back to the queue (an approval some time after the choice). A piece of work
        not named goes back to the queue, as it always did."""
        mine = {w["id"]: w for w in self.switch_off_work(target["id"], actor)}
        out, problems = {}, []
        for iid, to in (work or {}).items():
            to = str(to or "").strip()
            if not to:
                continue
            piece = mine.get(iid)
            if piece is None:
                if strict:
                    problems.append(f"{iid} is not work {target['name']} holds")
                continue
            if to == "queue":
                out[iid] = "queue"
            elif not piece["may_name"]:
                if strict:
                    problems.append(f"“{piece['title']}” cannot be given to a named person by {actor['name']}: "
                                    + self.engine.reassign_refusal(actor, self.engine.item(iid)) + "; it goes back to "
                                    "the queue")
                else:
                    out[iid] = "queue"
            elif to in {m["id"] for m in piece["people"]}:
                out[iid] = to
            elif strict:
                named = (self.db.members.get(to) or {}).get("name") or to
                problems.append(f"“{piece['title']}” cannot go to {named}: they are not a person switched on who "
                                f"could do it")
            else:
                out[iid] = "queue"
        if problems:
            raise Invalid("; ".join(problems), problems)
        return out

    def set_status(self, actor: dict, mid: str, status: str, reason: str = "", *, hand_over: dict | None = None,
                   stop=None, work: dict | None = None) -> dict:
        """Disable (the off switch) or re-enable a member. An agent's sponsor may switch it off; turning anyone on,
        or off a person, takes a member admin (or two policy owners: ``request_switch_off``).

        A person who sponsors agents or services is switched off only once each of them is handed to a new sponsor
        (``hand_over``: agent -> person) or stops by choice (``stop``: their ids, or ``"all"``)."""
        target = self.member(mid)
        if status not in ("active", "disabled"):
            raise Invalid("status is active or disabled")
        is_sponsor = target["sponsor"] == actor["id"]
        if not (self.can(actor, "member_admin", "organization:main") or (is_sponsor and status == "disabled")):
            raise Denied(f"{actor['name']} may not {'disable' if status == 'disabled' else 'enable'} {target['name']}"
                         + (": two policy owners together may (one asks, the other approves)"
                            if status == "disabled" and self.is_policy_owner(actor) else ""))
        if status == "active" and target["kind"] != "person":
            sp = self.member(target["sponsor"])
            if sp["status"] != "active":
                raise Invalid(f"{target['name']}'s sponsor {sp['name']} is not active: give it a new sponsor first")
            if not self.may_sponsor(sp["id"]):   # left the group while it was off
                raise Invalid(f"{target['name']}'s sponsor {sp['name']} is not in {self._role_name(SPONSORS)}: give it a new sponsor "
                              f"first, or put them in that group")
        plan = self._dependents_plan(target, hand_over, stop) if status == "disabled" else None
        if plan is not None:
            plan["work"] = self._work_plan(target, work, actor=actor)
        return self._switch(actor, target, status, reason, plan)

    def _switch(self, actor: dict, target: dict, status: str, reason: str, plan: dict | None,
                asked_by: str | None = None, keep: bool = True, alone: dict | None = None) -> dict:
        mid = target["id"]
        # the roles held by whoever goes off: this member, and the agents that stop with them
        going = [target] + [self.member(a) for a in (plan or {}).get("stop", [])]
        had = [r for r in dict.fromkeys(r for m in going for r in m["roles"]) if self.active_holders(r)]
        with self.db:
            released = self._set_status(actor, target, status, reason, plan, asked_by, keep, alone)
        out = self.member(mid)
        out["roles_left_empty"] = [r for r in had if not self.active_holders(r)] if status == "disabled" else []
        out["released"] = released or []
        out["stopped"] = list((plan or {}).get("stop") or [])
        out["handed_over"] = dict((plan or {}).get("hand_over") or {})
        return out

    def _set_status(self, actor: dict, target: dict, status: str, reason: str, plan: dict | None = None,
                    asked_by: str | None = None, keep: bool = True, alone: dict | None = None) -> list[str]:
        mid = target["id"]
        plan = plan or {"hand_over": {}, "stop": []}
        owners, admins = self.policy_owner_count(), len(self.member_admins())
        for aid, sp in plan["hand_over"].items():  # handed over while their sponsor is still on: they never stop
            self._move_sponsor(actor, aid, sp, f"handed over when {target['name']} was switched off")
        self.db.members.set(mid, {"status": status})
        if status == "disabled":
            self._key_ends(actor, mid, why="switched off")
        else:
            self._ends_if_by_one(actor, mid, old=False)   # who decides here may have changed while they were off
        if status == "disabled" and target["kind"] == "person" and keep:
            self._keep_a_policy_owner(owners)
            self._keep_a_member_admin(admins)
        data = {"reason": reason}
        if status == "disabled" and target["kind"] == "person" and (plan["hand_over"] or plan["stop"]):
            data.update(handed_over=plan["hand_over"], stopped=plan["stop"])
        if status == "disabled" and plan.get("work"):
            data["work"] = {k: v for k, v in plan["work"].items()}  # each piece of their work: who took it, or the queue
        if asked_by:
            data["asked_by"] = asked_by
        data.update(alone or {})
        said = self.track.append(actor, "member.disabled" if status == "disabled" else "member.enabled", member_ref(mid),
                          data=data,
                          signed=({"member": mid, "meaning": (self._alone_meaning if alone else str)(f"I switch {target['name']} off")}
                                  if alone or asked_by and actor.get("kind") == "person" else None))
        self._keep_member_record(mid, said)
        released: list[str] = []
        if status == "disabled":
            # switching someone off ends their credentials for good: switching them on again does not revive them
            self._revoke_all(actor, mid, "switched off")
            if target["kind"] == "person":  # the agents chosen to stop with their sponsor stop until re-sponsored
                for agent in self.db.members.find({"sponsor": mid, "status": "active"}, fields=["id"]):
                    if agent["id"] not in plan["stop"]:  # nothing stops that nobody chose to stop
                        raise Invalid(f"{agent['id']} is sponsored by {target['name']}: hand it over or say it stops")
                    self.db.members.set(agent["id"], {"status": "disabled"})
                    self._revoke_all(actor, agent["id"], f"its sponsor {target['name']} was switched off and "
                                                         f"{actor['name']} chose that it stops")
                    ev = self.track.append(actor, "member.disabled", member_ref(agent["id"]),
                                           data={"reason": f"its sponsor {target['name']} was disabled; "
                                                           f"{actor['name']} chose that it stops"})
                    self._keep_member_record(agent["id"], ev)
                    released += self.engine.release_claims_of(agent["id"], actor, "its sponsor was disabled", off=True)
            released += self.engine.release_claims_of(mid, actor, reason or "disabled", give=plan.get("work"), off=True)
            self._records_passed_on(mid, actor, said)
        return released

    # ------------------------------------------------------------------ two policy owners switch someone off
    def off_request(self, mid: str) -> dict | None:
        """A policy owner's request to switch a member off, waiting for a second policy owner."""
        return self.db.get_setting(f"off_request:{mid}")

    def request_switch_off(self, actor: dict, mid: str, reason: str, *, hand_over: dict | None = None,
                           stop=None, work: dict | None = None) -> dict:
        """Two policy owners together switch a member off, for when no member admin can (the only one is away, or
        is the one leaving): one asks, with the reason and what becomes of their agents; another approves."""
        if actor.get("kind") != "person":
            raise Denied("a person asks to switch someone off")
        self.require(actor, "policy_owner", "organization:main", "ask to switch someone off")
        target = self.member(mid)
        if mid == actor["id"]:
            raise Denied("nobody asks to switch themselves off")
        if target["status"] != "active":
            raise Invalid(f"{target['name']} is already switched off")
        if not (reason or "").strip():
            raise Invalid("say why they are being switched off")
        plan = self._dependents_plan(target, hand_over, stop)
        self._not_handed_to_asker(plan, actor["id"])
        plan["work"] = self._work_plan(target, work, actor=actor)
        req = {"by": actor["id"], "reason": reason.strip(), **plan, "at": utcnow(), "rule": self.kept_rule(PEOPLE, self.off_request(mid))}
        with self.db:
            self.db.set_setting(f"off_request:{mid}", req)
            self.track.append(actor, "member.off_requested", member_ref(mid),
                              data={"reason": req["reason"], "handed_over": plan["hand_over"], "stopped": plan["stop"]})
        return req

    def approve_switch_off(self, actor: dict, mid: str, alone: str = "") -> dict:
        """A second policy owner, not the one who asked and not the member, switches them off as asked. The organization's
        owner, given a reason in ``alone``, may approve what they asked for themselves (never switching themselves off)."""
        if actor.get("kind") != "person":
            raise Denied("a person approves switching someone off")
        self.require(actor, "policy_owner", "organization:main", "approve switching someone off")
        req = self.off_request(mid)
        if not req:
            raise Invalid("nobody has asked to switch them off")
        if why := self.ask_refusal(actor, PEOPLE):
            raise Denied(why)
        two, may = self.asked_two(req)
        asker = two and actor["id"] == req["by"]
        extra = self._alone_data(actor, alone, asker and may) if actor["id"] != mid else {}
        if actor["id"] == mid or asker and not extra:
            raise Denied("switching someone off is approved by a policy owner other than the one who asked, and not "
                         "by the member it is for" if two else "switching someone off is not approved by the member it is for")
        target = self.member(mid)
        if target["status"] != "active":
            raise Invalid(f"{target['name']} is already switched off")
        plan = self._dependents_plan(target, req["hand_over"], req["stop"])  # their agents may have changed since
        self._not_handed_to_asker(plan, req["by"])
        plan["work"] = self._work_plan(target, req.get("work"), actor=actor, strict=False)  # and their work: what no longer holds
        with self.db:                                                          # goes back to the queue
            self.db.del_setting(f"off_request:{mid}")
            return self._switch(actor, target, "disabled", req["reason"], plan, asked_by=req["by"], alone=extra)

    def holder_approves_switch_off(self, mid: str) -> dict:
        """When a policy owner has asked to switch someone off and nobody else could approve it (the organization's
        other policy owner is the one leaving): whoever holds the server and the track's secret approves instead.
        The member goes off even if that leaves one policy owner or no member admin: the server holder then makes a
        second policy owner (``recover_policy_owner``), and two policy owners together give out the roles."""
        if not self.track.holds_secret():
            raise Denied("this server does not hold the secret that sealed the track: set NOVA_SECRET to it")
        req = self.off_request(mid)
        if not req:
            raise Invalid("nobody has asked to switch them off: a policy owner asks first, with the reason")
        target = self.member(mid)
        if target["status"] != "active":
            raise Invalid(f"{target['name']} is already switched off")
        others = [m for m in self.policy_owners() if m["id"] not in (req["by"], mid)]
        if others:
            raise Denied(f"{', '.join(m['name'] for m in others)} can approve it: the server holder approves only "
                         "when no other policy owner can")
        asker = self.db.members.get(req["by"])
        if not asker or asker["status"] != "active" or not self.is_policy_owner(asker):
            raise Denied("whoever asked is no longer an active policy owner: a policy owner asks again")
        holder = {"id": "server-holder", "kind": "installer", "name": "the server holder"}
        plan = self._dependents_plan(target, req["hand_over"], req["stop"])
        self._not_handed_to_asker(plan, req["by"])
        plan["work"] = self._work_plan(target, req.get("work"), actor=self.member(req["by"]), strict=False)  # (as the asker may name it)
        with self.db:
            self.db.del_setting(f"off_request:{mid}")
            return self._switch(holder, target, "disabled", req["reason"], plan, asked_by=req["by"], keep=False)

    def _not_handed_to_asker(self, plan: dict, asker: str) -> None:
        """Whoever asks to switch someone off does not name themselves the new sponsor of that person's agents: the
        sponsor issues an agent's credentials and can act through it, so that takes someone else's say."""
        mine = sorted(aid for aid, sp in plan["hand_over"].items() if sp == asker)
        if mine:
            name = (self.db.members.get(asker) or {}).get("name") or asker
            raise Invalid(f"{name} asks to switch them off, so may not also take over {', '.join(mine)}: name "
                          f"another sponsor, or hand it over later through a member admin")

    def withdraw_switch_off(self, actor: dict, mid: str) -> None:
        req = self.off_request(mid)
        if not req:
            raise Invalid("nobody has asked to switch them off")
        if actor["id"] == mid:
            raise Invalid("the member a switch-off request is about does not withdraw it: the one who asked, or "
                          "another policy owner, does")
        if actor["id"] != req["by"]:
            self.require(actor, "policy_owner", "organization:main", "withdraw a request to switch someone off")
        with self.db:
            self.db.del_setting(f"off_request:{mid}")
            self.track.append(actor, "member.off_withdrawn", member_ref(mid))

    def set_sponsor(self, actor: dict, mid: str, sponsor: str) -> dict:
        self.require(actor, "member_admin", "organization:main", "change a sponsor")
        with self.db:
            self._move_sponsor(actor, mid, sponsor)
        return self.member(mid)

    def _move_sponsor(self, actor: dict, mid: str, sponsor: str, why: str = "") -> None:
        target, sp = self.member(mid), self.member(sponsor)
        if target["kind"] == "person":
            raise Invalid("people do not have sponsors")
        if refused := self.sponsor_refusal(sp):
            raise Invalid(refused)
        # whoever sponsors an agent issues its credentials, and so can act through it: nobody gains by it what they do not reach themselves
        beyond = self.reach_beyond(sp, mid)
        if beyond:
            raise Denied(f"{sp['name']} does not reach what {target['name']} does ({', '.join(beyond)}): its sponsor "
                         "issues its credentials and can act through it, so name someone who reaches as far")
        if target["sponsor"]:
            self.authz.delete([(member_ref(mid), "sponsor", member_ref(target["sponsor"]))])
        self.authz.write([(member_ref(mid), "sponsor", member_ref(sponsor))])
        if target["sponsor"] != sponsor:  # the old sponsor's tokens for it end with the hand-over
            self._revoke_all(actor, mid, "its sponsor changed")
        self.db.members.set(mid, {"sponsor": sponsor})
        ev = self.track.append(actor, "member.sponsor_changed", member_ref(mid),
                               data={"from": target["sponsor"], "to": sponsor, **({"reason": why} if why else {})})
        self._keep_member_record(mid, ev)
        self.engine.move_sponsor_work(mid, sponsor, actor)

    # ------------------------------------------------------------------ an agent's profile: a controlled record
    # What an agent may do (its model, the skills and prompt blocks it takes, the highest risk) is a versioned record
    # under the same change control as a definition: proposed, approved by a second person who is a policy owner,
    # then in force. Nothing changes an agent's behaviour at once, and every version is kept.
    PROFILE_KEYS = ("model", "vision_model", "reading_model", "max_risk", "skills", "direct_writes",
                    "thinking", "settle", "answer_sources", "frames")

    def hosted_models(self, mid: str) -> dict:
        """``{spec: {provider, region}}``: the models off the premises the organization's pack lets this agent use
        (``[[models.hosted]]``)."""
        from .pack import hosted_for
        return hosted_for({"hosted": self.hosted_policy()}, mid)

    def organization_hosted(self) -> list[dict]:
        """What the organization listed itself, as ``[[models.hosted]]`` entries (``{provider, region, models, agents}``):
        a model off the premises put on an agent's profile by a second policy owner's approval
        (:meth:`approve_agent_profile`), beside what the pack lists. Never a key."""
        return [{"provider": r["provider"], "region": r["region"], "models": [r["spec"]], "agents": [r["agent_id"]],
                 **({"files": True} if r.get("files") else {}),
                 # a listing a second policy owner approved on Settings says outright whether files are given (``files`` is
                 # there, true or not): it overrides the pack's entry for the model, so an approved narrowing takes effect
                 **({"decided": True} if r.get("files") is not None else {})}
                for r in self.db.hosted_listings.find({}, sort=[("agent_id", ASC), ("spec", ASC)])]

    def hosted_policy(self) -> list[dict]:
        """Every model off the premises the organization has listed: the pack's (``[[models.hosted]]``, less what the
        organization stopped using) and its own."""
        return self.pack_hosted_now() + self.organization_hosted()

    def _hostable(self, spec: str) -> dict | None:
        """``{provider, region}`` for a model off the premises that a second policy owner's approval may list for an
        agent: the server allows such models and holds its provider's key. None when it cannot be listed that way."""
        hostable = getattr(self.models, "hostable", None)
        what = hostable(spec) if hostable else None
        return None if not what or self.models.not_hosted(spec.partition("/")[0]) else what

    def off_premises(self, spec: str) -> bool:
        """Whether a model sends what it is given off the premises (:meth:`ModelGateway.external`; a gateway that
        cannot say: Claude's are, and no other)."""
        external = getattr(self.models, "external", None)
        return bool(external(spec)) if external else str(spec or "").startswith("anthropic/")

    def _model_of(self, member: dict) -> str:
        """The model this agent answers with: the gateway's word (its profile's, else Nova's default, the stand-in only for a
        scripted gateway), so a default that is a hosted model is one."""
        spec_of = getattr(self.models, "spec_of", None)
        return str(spec_of(member) if spec_of else (member.get("profile") or {}).get("model") or default_model())

    OFF_PREMISES_FOR = 60  # seconds the hub keeps what it found of whether a model is off the premises

    def answers_off_premises(self, member: dict | None) -> bool:
        """Whether what this member is given goes to a model off the premises: an agent whose profile's ``model`` is
        one. This is about where its answers are made. Whether it is given files is :meth:`kept_from_files`."""
        if not member or member.get("kind") != "agent":
            return False
        spec = self._model_of(member)
        if not spec or spec == "standin":
            return False
        cache = self.__dict__.setdefault("_off_premises", {})
        got = cache.get(spec)
        if got is None or time.monotonic() - got[0] >= self.OFF_PREMISES_FOR:  # asked again now and then (DNS)
            got = cache[spec] = (time.monotonic(), self.off_premises(spec))
        return got[1]

    def files_allowed(self, mid: str, spec: str) -> bool:
        """Whether the organization's pack lets agent ``mid``, on the model ``spec``, be given files though the model is
        off the premises: a ``[[models.hosted]]`` entry that lists both and says ``"files": true`` (changed by a reviewed
        upgrade), or a listing a second policy owner approved under Settings that allows files (:meth:`organization_hosted`);
        approving an agent's profile never carries it."""
        from .pack import hosted_for
        return bool(hosted_for({"hosted": self.hosted_policy()}, mid).get(spec, {}).get("files"))

    def kept_from_files(self, member: dict | None) -> bool:
        """Whether this member is kept from files because its model is off the premises and no ``[[models.hosted]]``
        entry lets it be given them (:meth:`files_allowed`): not their bytes (:meth:`read_file`), not their words or
        pictures (a step's ``file:<field>`` entry, a mention's file), not a field filled from one (``from_file``:
        ``visibility.redact``). It answers from the values an agent on the premises read from the file. This is
        the one place that says so; a file is still given only to one the member may read by every other rule. The
        model in force is the profile's now, so a change of model takes the allowance away with it."""
        return self.answers_off_premises(member) and not self.files_allowed(member["id"], self._model_of(member))

    def skill_choices(self) -> dict[str, str]:
        """``{id: title}`` of everything an agent's profile may list: every skill the organization runs now (a module's,
        or one made in the browser, at its active version) and every prompt block with an active version. A python or
        external block is an automation, no agent's, and a prompt block that extends a skill is that skill (an agent
        has it by listing the skill), so neither is listed. The one list the agent page, the workflow editor and the
        step details read."""
        out = {sid: sk.title for sid, sk in self.skills_now().items()}
        for b in self.blocks():
            blk = b["block"]
            if (b["row"].get("version") is not None and blk.runtime == "prompt" and not blk.extends
                    and blk.id not in out):
                out[blk.id] = blk.title
        return out

    def _check_profile(self, profile: dict, mid: str | None = None, held: frozenset = frozenset()) -> dict:
        """A profile as it is kept, checked. For an agent (``mid``), each model it names off the premises is one
        the organization's pack lists for that agent: no profile puts an agent's work where the organization has not said
        it may go."""
        extra = sorted(set(profile) - set(self.PROFILE_KEYS))
        if extra:
            raise Invalid(f"an agent's profile holds {', '.join(self.PROFILE_KEYS)}, not {', '.join(extra)}")
        out = {k: profile[k] for k in self.PROFILE_KEYS if k in profile}
        if out.get("max_risk") not in RISK_ORDER:
            raise Invalid("max_risk is low, medium or high")
        if out.get("direct_writes") is True:
            if mid is not None and self.is_answer_only({"id": mid, "kind": "agent"}):
                raise Invalid(web_access.barred_words({"id": mid}, "write directly",
                                                      self.answer_only_why({"id": mid, "kind": "agent"})))
            # may change records by hand, within its roles' write grants (``writes_directly``)
        elif out.get("direct_writes") in (None, False):
            out.pop("direct_writes", None)  # off is the absence of the key: a profile says only what it allows
        else:
            raise Invalid("direct_writes is true, or left out")
        # settle: the agent keeps a research list in its own words and does not answer while a question on it
        # is open (nova/settle.py). It gives it no tool and no write, so any agent may have it
        if out.get("settle") in (None, False):
            out.pop("settle", None)
        elif out.get("settle") is not True:
            raise Invalid("settle is true, or left out")
        # answer_sources: what an agent answering a mention may read beyond the record it was asked on, in the step form
        # (``record:``, ``files:``, ``tree:``, ``type:``, each may end ``@in_use``), kept as the text form of each, once each
        if "answer_sources" in out:
            out["answer_sources"] = self._check_answer_sources(out["answer_sources"])
            if not out["answer_sources"]:
                out.pop("answer_sources")
        # frames: context the organization keeps in its Frames registry, given to this agent beside what every agent is given:
        # each at one version, with the digest of the text approved (nova/agent_frames.py). It gives it no tool and no write
        if "frames" in out:
            own = self._check_frames(out.pop("frames")) if mid is not None else out.pop("frames")   # (None: what is in force)
            if own:
                out["frames"] = own
        # vision_model: the model a step carrying a picture is answered by; reading_model: the model a picture is read
        # with first (its words, and the fields its skill's ``[reading]`` names), the step then answered from that
        for k in ("model", "vision_model", "reading_model"):
            if k in out:
                out[k] = str(out[k] or "").strip()
                if not out[k]:
                    out.pop(k)
        # thinking: how hard its model thinks on its work. Left out: the model's own default
        if "thinking" in out and out["thinking"] in (None, ""):
            out.pop("thinking")
        elif "thinking" in out and out["thinking"] not in THINKING_ORDER:
            raise Invalid("thinking is low, medium, high or max, or left out")
        skills = out.get("skills", [])
        if not isinstance(skills, list) or not all(isinstance(x, str) for x in skills):
            raise Invalid("skills is a list of skill or prompt block ids")
        out["skills"] = list(dict.fromkeys(skills))
        prompts = set(self.db.block_versions.distinct("block_id", {"status": "active"}))
        known = set(self.pack.all_skills()) | set(self.skills_now()) if self.pack else set()  # modules' skills too
        # a skill the agent already has stays (one since retired, or a block with no active version): the form could not
        # offer it, and saving the profile does not take it away; only unticking it does
        unknown = [x for x in out["skills"] if self.pack and x not in known and x not in prompts and x not in held]
        if unknown:
            raise Invalid(f"there is no skill or prompt block {', '.join(unknown)}")
        # a document is read on the premises: the models that see or read one are here, and an agent answered off
        # the premises reads none (it is given what an agent here read from it)
        for k in ("vision_model", "reading_model"):
            if out.get(k) and self.off_premises(out[k]):
                raise Invalid(f"{out[k]} is off the premises, and a document is read on the premises: a "
                              f"{k.replace('_', ' ')} is a model here")
        if out.get("model") and self.off_premises(out["model"]):
            named = [k.replace("_", " ") for k in ("vision_model", "reading_model") if out.get(k)]
            if named:
                raise Invalid(f"{out['model']} is off the premises, so this agent is shown no document: it names no "
                              f"{' or '.join(named)} (an agent on the premises reads the documents, and this one "
                              f"answers from what was read)")
        if mid is not None:
            if out.get("frames"):
                self._frames_fit(self.frames_for_all(), out["frames"], (self.db.members.get(mid) or {}).get("name") or mid)
            listed = self.hosted_models(mid)
            spec = out.get("model")
            if spec and spec not in listed and self.off_premises(spec) and not self._hostable(spec):
                hostable = getattr(self.models, "hostable", lambda s: None)(spec)
                how = (f"; a second policy owner may approve it for the agent once the server allows it. "
                       f"{self.models.not_hosted(spec.partition('/')[0])}." if hostable
                       else ": only a reviewed upgrade of the pack adds a model there")
                raise Invalid(f"{spec} sends organization data off the premises, and the organization's pack does not "
                              f"list it for {mid or 'this agent'} among its hosted models{how}")
        return out

    @staticmethod
    def _check_answer_sources(raw) -> list[str]:
        """The sources an agent answers a mention from beyond its record, as a list of their text forms
        (``sources.parse_source``), without repeats. A string is read a source to a line."""
        from . import sources as srcs
        if raw in (None, ""):
            return []
        if isinstance(raw, str):
            raw = [x for x in raw.splitlines() if x.strip()]
        if not isinstance(raw, list):
            raise Invalid("answer_sources is a list of sources, as record:Type/id, files:Type/id, tree:Type/id or type:Type")
        out = []
        for x in raw:
            try:
                out.append(srcs.source_id(srcs.parse_source(x)))
            except srcs.SourceError as exc:
                raise Invalid(f"answer_sources: {exc}") from exc
        if len(out) > srcs.MAX_SOURCES:
            raise Invalid(f"answer_sources names at most {srcs.MAX_SOURCES} sources")
        return list(dict.fromkeys(out))

    def profile_reduction(self, profile: dict, current: dict) -> bool:
        """Whether a profile only ever lets the agent do less than ``current`` (a lower ``max_risk``, skills taken away,
        direct writes taken away, sources it answers a mention from taken away, ``thinking`` as it is, the models as they are or the answering model moved from one off the
        premises to one here, which sends less outside): such a change is in force at once. A change to its Frames is none:
        one taken away may have held a limit."""
        return (self._model_not_wider(profile.get("model"), current.get("model"))
                and profile.get("vision_model") in (None, current.get("vision_model"))
                and profile.get("reading_model") in (None, current.get("reading_model"))
                and RISK_ORDER[profile["max_risk"]] <= RISK_ORDER[current["max_risk"]]
                and set(profile["skills"]) <= set(current["skills"])
                and (current.get("direct_writes") or not profile.get("direct_writes"))
                and (current.get("settle") or not profile.get("settle"))
                and set(profile.get("answer_sources") or ()) <= set(current.get("answer_sources") or ())
                and profile.get("thinking") == current.get("thinking")
                and (profile.get("frames") or []) == (current.get("frames") or []))

    def _model_not_wider(self, new, current) -> bool:
        """The same model, or one on the premises where the agent answered from one off the premises (back to the local
        default): nothing more is sent outside, so it needs no second approval."""
        if new == current:
            return True
        return bool(new) and bool(current) and not self.off_premises(new) and self.off_premises(current)

    @staticmethod
    def _profile_source(profile: dict) -> str:
        return json.dumps(profile, sort_keys=True, separators=(",", ":"), default=decimals.jsonable)

    def _record_profile(self, actor: dict, mid: str, profile: dict, note: str) -> dict:
        """Put a profile in force without a second person: an agent's first version (added, or installed with a
        pack or module, which were reviewed themselves), or the one it had before profiles were versioned."""
        version = (self.db.agent_profile_versions.max("version", {"agent_id": mid}) or 0) + 1
        source = self._profile_source(profile)
        row = {"_id": f"{mid}@{version}", "agent_id": mid, "version": version, "status": "active",
               "profile": profile, "source": source, "author": actor["id"], "note": note, "created_at": utcnow(),
               "approved_by": None, "approved_at": None, "based_on": None}
        self.db.agent_profile_versions.insert(row)
        self.track.append(actor, "agent.profile_recorded", member_ref(mid),
                          data={"version": version, "note": note,
                                "source_sha256": hashlib.sha256(source.encode()).hexdigest()})
        return row

    def agent_profile_versions(self, mid: str) -> list[dict]:
        return self.db.agent_profile_versions.find({"agent_id": mid}, sort=[("version", DESC)])

    def agent_profile_proposal(self, mid: str) -> dict | None:
        return self.db.agent_profile_versions.find_one({"agent_id": mid, "status": "proposed"},
                                                       sort=[("version", DESC)])

    def _profile_in_force(self, actor: dict, target: dict) -> dict:
        row = self.db.agent_profile_versions.find_one({"agent_id": target["id"], "status": "active"})
        return row or self._record_profile(actor, target["id"], target["profile"],
                                           "the profile it had before profiles were versioned")

    def propose_agent_profile(self, actor: dict, mid: str, changes: dict, note: str = "") -> dict:
        """Propose a new version of an agent's profile (a member admin, or its sponsor). It is in force only once a
        policy owner other than whoever proposed it approves it. A newer proposal replaces one still waiting.
        A pure reduction (a lower ``max_risk``, skills taken away, direct writes taken away, the vision model taken
        away, the model as it is) only ever lets the agent do less: it is in force at once, as a version on the track
        (``status`` active). A vision model set or changed is an addition: pictures go to a model they did not.
        An organization pack's upgrade (its ``UPGRADES``, run by the hub) may propose one too, for the reviewed pack: a
        policy owner approves it as any other."""
        target = self.member(mid)
        if target["kind"] != "agent":
            raise Invalid("only agents have a profile")
        by_upgrade = getattr(self, "_upgrading", False) and actor.get("id") == "hub"
        if not (by_upgrade or self.can(actor, "member_admin", "organization:main") or target["sponsor"] == actor["id"]):
            self.require(actor, "member_admin", "organization:main", "propose a change to an agent's profile")
        extra = sorted(set(changes) - set(self.PROFILE_KEYS))
        if extra:
            raise Invalid(f"an agent's profile holds {', '.join(self.PROFILE_KEYS)}, not {', '.join(extra)}")
        now = {"max_risk": "low", "skills": [], **target["profile"]}
        if changes.get("frames") is not None:
            if by_upgrade:
                raise Invalid(NEVER_FROM_AN_OVERLAY)
            changes = {**changes, "frames": self._frames_named(changes["frames"], actor, now.get("frames") or [])}
        profile = self._check_profile({**now, **{k: v for k, v in changes.items() if v is not None}}, mid,
                                      frozenset(now["skills"]))
        current = self._check_profile(now, None, frozenset(now["skills"]))
        if profile == current:
            raise Invalid("that is the profile in force: there is nothing to propose")
        reduction = self.profile_reduction(profile, current)
        with self.db:
            base = self._profile_in_force(actor, target)
            if reduction:
                return self._reduce_profile(actor, target, base, profile, note)
            waited = self.db.agent_profile_versions.find_one({"agent_id": mid, "status": "proposed"})
            rule = self.kept_rule(AGENTS, waited)
            for old in self.db.agent_profile_versions.find({"agent_id": mid, "status": "proposed"}):
                self.db.agent_profile_versions.set(old["_id"], {"status": "withdrawn"})
                self._settle_approval(f"profile:{mid}")
                self.track.append(actor, "agent.profile_withdrawn", member_ref(mid),
                                  data={"version": old["version"], "reason": "a newer proposal replaces it"})
            version = (self.db.agent_profile_versions.max("version", {"agent_id": mid}) or 0) + 1
            source = self._profile_source(profile)
            self.db.agent_profile_versions.insert({
                "_id": f"{mid}@{version}", "agent_id": mid, "version": version, "status": "proposed",
                "profile": profile, "source": source, "author": actor["id"], "note": note, "created_at": utcnow(), "rule": rule,
                "approved_by": None, "approved_at": None, "based_on": base["version"]})
            seq = self.track.append(actor, "agent.profile_proposed", member_ref(mid),
                                    data={"version": version, "note": note, "before": base["profile"],
                                          "after": profile})
            self._tell_approvers(actor, seq, {mid}, ["A change to what ", notices.who(target), " may do waits for your approval"],
                                 [notices.who(actor), f" proposed version {version} of ", notices.who(target), "'s profile (its models, highest risk, "
                                  "skills, Frames and whether it may change records directly). "
                                  + ("A policy owner other than whoever proposed it" if rule[0] else "A policy owner") + " approves it on ", notices.who(target), "'s page in the team."], f"/team/{mid}", waits=f"profile:{mid}")
        return {"agent_id": mid, "version": version, "profile": profile, "status": "proposed"}

    def _reduce_profile(self, actor: dict, target: dict, base: dict, profile: dict, note: str) -> dict:
        """Put a pure reduction of an agent's profile in force at once: a new active version, the last retired, and
        any proposal still waiting withdrawn (it was based on the version this replaces)."""
        mid = target["id"]
        for old in self.db.agent_profile_versions.find({"agent_id": mid, "status": "proposed"}):
            self.db.agent_profile_versions.set(old["_id"], {"status": "withdrawn"})
            self._settle_approval(f"profile:{mid}")
            self.track.append(actor, "agent.profile_withdrawn", member_ref(mid),
                              data={"version": old["version"], "reason": "the profile was reduced since"})
        self.db.agent_profile_versions.update({"agent_id": mid, "status": "active"}, {"$set": {"status": "retired"}},
                                              many=True)
        version = (self.db.agent_profile_versions.max("version", {"agent_id": mid}) or 0) + 1
        source = self._profile_source(profile)
        self.db.agent_profile_versions.insert({
            "_id": f"{mid}@{version}", "agent_id": mid, "version": version, "status": "active",
            "profile": profile, "source": source, "author": actor["id"], "note": note, "created_at": utcnow(),
            "approved_by": None, "approved_at": None, "based_on": base["version"], "reduction": True})
        self.db.members.set(mid, {"profile": profile})
        self.track.append(actor, "agent.profile_reduced", member_ref(mid),
                          data={"version": version, "note": note, "before": base["profile"], "after": profile,
                                "source_sha256": hashlib.sha256(source.encode()).hexdigest()})
        ev = self.track.append(actor, "member.profile_changed", member_ref(mid),
                               data={"before": target["profile"], "after": profile, "version": version,
                                     "reduction": True})
        self._keep_member_record(mid, ev)
        return {"agent_id": mid, "version": version, "profile": profile, "status": "active"}

    def approve_agent_profile(self, actor: dict, mid: str, version: int, meaning: str = "", alone: str = "",
                              frames_read=()) -> dict:
        """A policy owner who did not propose it puts a proposed profile in force, signing its text. The organization's owner,
        given a reason in ``alone``, may approve one they proposed themselves. ``frames_read``: the digests of the Frames whose
        text was in front of them; each one the change brings must be there (:meth:`_frames_were_read`)."""
        row = self.db.agent_profile_versions.find_one({"agent_id": mid, "version": int(version)})
        if not row or row["status"] != "proposed":
            raise Invalid("only a proposed profile can be approved")
        if actor.get("kind") != "person":
            raise Denied("an agent's profile is approved by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "approve a change to an agent's profile")
        if why := self.ask_refusal(actor, AGENTS):
            raise Denied(why)
        two, may = self.asked_two(row)
        own = two and row["author"] == actor["id"]
        extra = self._alone_data(actor, alone, own and may)
        if own and not extra:
            raise Denied("whoever proposed a change does not approve it")
        target = self.member(mid)
        base = self.db.agent_profile_versions.find_one({"agent_id": mid, "status": "active"})
        if base and row["based_on"] != base["version"]:
            raise Invalid(f"version {base['version']} came into force after this was proposed: propose it again")
        try:
            profile = self._check_profile(row["profile"], mid,
                                          frozenset((base or {}).get("profile", {}).get("skills", [])))
        except Invalid as exc:
            raise Invalid(f"this profile no longer checks: {exc}") from None
        brought = [c for c in self.frame_changes((target["profile"] or {}).get("frames") or [], profile.get("frames") or [])
                   if c["new"]]
        self._frames_were_read(brought, frames_read)
        digest = hashlib.sha256(row["source"].encode()).hexdigest()
        meaning = meaning or f"I approve version {row['version']} of {target['name']}'s profile" + (
            f", and have read the Frames it brings: {', '.join(frames.ref_words(c['new']) for c in brought)}" if brought else "")
        if extra:
            meaning = self._alone_meaning(meaning)
        with self.db:
            self.db.agent_profile_versions.update({"agent_id": mid, "status": "active"},
                                                  {"$set": {"status": "retired"}}, many=True)
            n = self.db.agent_profile_versions.update(
                {"agent_id": mid, "version": row["version"], "status": "proposed"},
                {"$set": {"status": "active", "approved_by": actor["id"], "approved_at": utcnow()}})
            if n != 1:
                raise Invalid(f"version {row['version']} is no longer proposed")
            self.db.members.set(mid, {"profile": profile})
            self._settle_approval(f"profile:{mid}")
            self._settle_newer()
            self._list_hosted(actor, mid, profile, row, extra)
            self.track.append(actor, "agent.profile_approved", member_ref(mid),
                              data={"version": row["version"], "source_sha256": digest, "asked_by": row["author"],
                                    **extra},
                              signed={"agent": mid, "version": row["version"], "meaning": meaning,
                                      "source_sha256": digest})
            ev = self.track.append(actor, "member.profile_changed", member_ref(mid),
                                   data={"before": target["profile"], "after": profile, "asked_by": row["author"],
                                         "version": row["version"], **extra})
            self._keep_member_record(mid, ev)
        return self.member(mid)

    def _list_hosted(self, actor: dict, mid: str, profile: dict, row: dict, alone: dict | None = None) -> None:
        """Approving a profile whose model is off the premises and which the pack does not list for the agent lists
        it for the organization: the approval is the reviewed decision that its work may go there. The track says which
        agent, which model, who runs it and where, and who asked and approved (never a key)."""
        spec = profile.get("model") or ""
        if not spec or spec in self.hosted_models(mid) or not self.off_premises(spec):
            return
        what = self._hostable(spec)
        if what is None:  # cannot happen past _check_profile; refused rather than put in force unlisted
            raise Invalid(f"{spec} cannot be listed for {mid}")
        self.db.hosted_listings.insert({"_id": f"{mid}|{spec}", "agent_id": mid, "spec": spec,
                                        "provider": what["provider"], "region": what["region"],
                                        "version": row["version"], "author": row["author"],
                                        "approved_by": actor["id"], "approved_at": utcnow()})
        self.track.append(actor, "agent.hosted_listed", member_ref(mid),
                          data={"spec": spec, "provider": what["provider"], "region": what["region"],
                                "version": row["version"], "asked_by": row["author"], "approved_by": actor["id"],
                                **(alone or {})})

    def withdraw_agent_profile(self, actor: dict, mid: str, version: int, reason: str = "") -> None:
        """Its author withdraws a proposed profile, or a policy owner declines it."""
        with self.db:
            row = self.db.agent_profile_versions.find_one({"agent_id": mid, "version": int(version)})
            if not row or row["status"] != "proposed":
                raise Invalid("only a proposed profile can be withdrawn or declined")
            if row["author"] != actor["id"] and not self.is_policy_owner(actor):
                raise Denied("only its author or a policy owner may withdraw a proposed profile")
            self.db.agent_profile_versions.set(row["_id"], {"status": "withdrawn"})
            self._settle_approval(f"profile:{mid}")
            self.track.append(actor, "agent.profile_withdrawn", member_ref(mid),
                              data={"version": row["version"], "reason": reason})

    # ------------------------------------------------------------------ credentials
    @staticmethod
    def _hash_token(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def issue_token(self, actor: dict, mid: str, label: str = "", *, scope: str = "api", servers: list | None = None,
                    client: dict | None = None) -> str:
        """An API token for a member. A person's comes only to that person (whoever holds it can act and sign as
        them); an agent's or service's only from its sponsor, who answers for what is done with it (a member admin
        who could mint one could act through the agent as a puppet). ``scope="mcp"`` makes one that opens only the
        MCP servers named, for one named client (``nova.mcp.issue_token`` checks those first); an MCP token
        is refused everywhere else, and any other token by the MCP servers. ``scope="portal"`` is a service's token
        for the hub's ``/api/portal/`` only (the portal's own process holds it; it opens nothing else)."""
        if scope not in ("api", "mcp", "portal"):
            raise Invalid("a token is for the API, for MCP or for the portal")
        target = self.member(mid)
        if target["kind"] == "person":
            allowed = actor["id"] == mid or actor.get("kind") == "installer"
        else:
            allowed = target["sponsor"] == actor["id"] or actor.get("kind") == "installer"
        if allowed and target["kind"] != "person" and actor.get("kind") != "installer":
            beyond = self.reach_beyond(actor, mid)
            if beyond:
                raise Denied(f"{target['name']} reaches what {actor['name']} does not ({', '.join(beyond)}): a token "
                             "for it comes from a sponsor who reaches as far (a member admin names one)")
        if not allowed:
            raise Denied(f"{actor['name']} may not issue credentials for {target['name']}"
                         + (": a person's credentials are their own" if target["kind"] == "person" else
                            ": only its sponsor issues them"))
        if target["status"] != "active":
            raise Invalid(f"{target['name']} is switched off")
        if scope == "portal" and target["kind"] != "service":
            raise Invalid("a portal token is a service's (the organization's [portal] member)")
        token = "nova_" + secrets.token_urlsafe(32)
        th = self._hash_token(token)
        row = {"_id": th, "token_hash": th, "member": mid, "label": label, "created_at": utcnow(), "revoked": 0,
               "issued_by": actor["id"], "scope": scope}
        if scope == "mcp":
            row.update({"servers": list(servers or []), "client": dict(client or {})})
        with self.db:
            self.db.tokens.insert(row)
            self.track.append(actor, "credential.issued", member_ref(mid),
                              data={"label": label, "scope": scope, "credential": th[:12],
                                    **({"servers": row["servers"], "client": row["client"]} if scope == "mcp" else {})})
        return token

    def tokens(self, actor: dict, mid: str) -> list[dict]:
        """A member's credentials (never the secret): to the member, their sponsor and member admins."""
        target = self.member(mid)
        if not (actor["id"] == mid or target["sponsor"] == actor["id"]
                or self.can(actor, "member_admin", "organization:main")):
            raise Denied(f"{actor['name']} may not see {target['name']}'s credentials")
        return [{"id": r["token_hash"][:12], "label": r["label"], "created_at": r["created_at"],
                 "issued_by": r["issued_by"], "revoked": bool(r["revoked"]), "scope": r["scope"],
                 "servers": r.get("servers", []), "client": r.get("client") or {}}
                for r in self.db.tokens.find({"member": mid}, sort=[("created_at", DESC)])]

    def revoke_token(self, actor: dict, mid: str, tid: str) -> None:
        """End one credential, without switching the member off: the member, their sponsor or a member admin."""
        target = self.member(mid)
        if not (actor["id"] == mid or target["sponsor"] == actor["id"]
                or self.can(actor, "member_admin", "organization:main")):
            raise Denied(f"{actor['name']} may not revoke {target['name']}'s credentials")
        if not re.fullmatch(r"[0-9a-f]{6,64}", tid or ""):
            raise Invalid("that is not a credential id")
        rows = self.db.tokens.find({"member": mid, "token_hash": {"$regex": "^" + re.escape(tid)}, "revoked": 0},
                                   fields=["token_hash"])
        if len(rows) != 1:
            raise Invalid("there is no such live credential")
        with self.db:
            self.db.tokens.set(rows[0]["token_hash"], {"revoked": 1})
            self.track.append(actor, "credential.revoked", member_ref(mid), data={"credential": tid[:12]})

    def _revoke_all(self, actor: dict, mid: str, why: str) -> None:
        n = self.db.tokens.update({"member": mid, "revoked": 0}, {"$set": {"revoked": 1}}, many=True)
        self.end_sessions(mid)  # and the pages' sign-in sessions (a passphrase stays, refused while switched off)
        if n:
            self.track.append(actor, "credential.revoked", member_ref(mid), data={"count": n, "reason": why})

    def authenticate(self, token: str, scope: str = "api") -> dict | None:
        """The active member a token is for, if it is live and for this use (an MCP token opens only MCP)."""
        got = self.credential(token)
        return got[0] if got and got[1]["scope"] == scope else None

    def credential(self, token: str) -> tuple[dict, dict] | None:
        """(member, the credential's row) for a live token of an active member."""
        row = self.db.tokens.find_one({"_id": self._hash_token(token or ""), "revoked": 0})
        if not row:
            return None
        m = self.member(row["member"])
        return (m, row) if m["status"] == "active" else None

    # ------------------------------------------------------------------ records (permission-checked)
    def _type(self, rtype: str) -> schema.RecordType:
        rt = self.record_type(rtype)
        if rt is None:
            gone = self.record_type_for_reading(rtype)
            if gone is not None:  # its module was removed (or the type retired): read, never written
                raise Invalid(f"{gone.plural} can no longer be written: this kind of record was taken out of the organization "
                              f"(with its module). The ones there are stay readable.")
            raise Invalid(f"{rtype} is not a record type of this organization")
        return rt

    def kept_record_refusal(self, rt, what: str = "made") -> str | None:
        """Why nobody makes, converts or deletes a record of the type by hand, or None: Nova keeps the records of members
        (``nova/people.py``), of definitions (``nova/definition_records.py``) and of modules (``nova/module_records.py``) itself, and the space they
        are in (``nova/setup_space.py``)."""
        if is_definition_type(rt):
            return self.definition_record_refusal(rt, what)
        if is_module_type(rt):
            return self.module_record_refusal(rt, what)
        if is_setup_type(rt):
            return self.setup_refusal(rt, what)
        return self.member_record_refusal(rt, what) if is_member_type(rt) else None

    @staticmethod
    def _nova_writes(rt) -> bool:
        """Whether nobody but Nova writes records of the type at all: the definitions', the modules' and the space Setup (a member's has fields
        people fill)."""
        return is_definition_type(rt) or is_module_type(rt) or is_setup_type(rt)

    def fixed_types(self) -> list[str]:
        """The record types that are Nova's own from end to end, which nobody changes: no list of the organization's own types has them."""
        return [*self.definition_types(), *([SETUP_TYPE] if self.setup_type() is not None else []),
                *self.module_record_types()]

    def _creatable(self, rtype: str) -> schema.RecordType:
        """A type records are created as: one of this organization's, not abstract (its records are of the types under
        it), whoever creates it: a form, the API, an agent, a workflow, the portal or a conversion."""
        rt = self._type(rtype)
        if why := self.kept_record_refusal(rt):
            raise Denied(why)
        if rt.abstract:
            under = [self.record_type(t).label for t in self.of_base(rtype)]
            raise Invalid(f"{rt.label} is abstract: no record is created as one, only as a type under it"
                          + (f" ({', '.join(under)})" if under else " (it has none yet)"))
        return rt

    def _check_id_free(self, rt: schema.RecordType, rid: str, member: dict | None = None) -> None:
        """A record's id is its own in its family (the types from the top of its chain down): a ref naming a type
        above it (``Client/7f3a``) finds one record. The one that has it is named (its type) only to a ``member`` who
        reaches it: for one out of their reach the id is only said to be taken."""
        for t in self.family(self.root_of(rt)):
            if self.records.read(t, rid) is not None:
                if self._out_of_writers_reach(member, f"{t}/{rid}"):
                    raise Invalid(f"the id {rid} is already taken")
                raise Invalid(f"there is {schema.a_an(t)}/{rid} already: no two records of {self.root_of(rt)}'s types share "
                              f"an id")

    def class_of(self, rtype: str) -> str:
        """The data class a record belongs to; a retired type's records keep theirs, so they can still be read."""
        rt = self.record_type_for_reading(rtype)
        if rt is None:
            raise Invalid(f"{rtype} is not a record type of this organization")
        return rt.data_class

    def class_or_none(self, rtype: str) -> str | None:
        """The data class of a record type, or None for a type this organization does not know."""
        rt = self.record_type_for_reading(rtype)
        return rt.data_class if rt else None

    def read_record(self, member: dict, ref: str, *, raw: bool = False, stored: bool = False) -> dict:
        """The record as the member may see it: without the fields of a data class they may not read (``raw``: the
        whole record, for what is computed over it and never shown, like a signature's hash). A record being revised
        is, to a member who has no part in the revision (``sees_draft``), the revision in force: its values and its
        files, never the draft's. ``stored``: the record as it is kept, the draft, for what works out where it stands
        (the page that draws the draft beside the revision in force, a move, a signature) and shows the draft's
        words to no one who may not see them."""
        rtype, rid = ref.split("/", 1)
        self.require_listed(member, "view", ref, f"read {self.records_words(rtype)}")
        rec = self.records.read(rtype, rid)
        if not rec:
            raise NotFound(f"there is no {ref}")
        self._require_reach(member, rec, f"open this {self._label_of(rtype)}")
        out = self.redact(member, rec) if raw or stored else self.face_of(member, rec)
        gone = visibility.withheld(out)
        self.note_view(member, ref, how="withheld" if gone and gone.get("whole") else "opened")
        return rec if raw else out

    def sees_draft(self, member: dict | None, ref: str) -> bool:
        """Whether the member is shown the draft of a document being revised, rather than the revision in force: they
        may write the record, or have work on it (an open step is theirs: named or claimed by them, or one they may
        take). The one rule every place that gives a reader the released face of a revised document asks. The hub's
        own automation sees all of it."""
        if member is None or member.get("kind") == "automation":
            return True
        return bool(self.may(member, "edit", ref)) or self.holds_work_on(member, ref)

    def _holds_step_on(self, member: dict, ref: str, steps: list[str]) -> bool:
        """Whether open work of one of these steps of a run walking the record is the member's: given to them, or claimed by
        them (a role's work nobody holds yet is no one's: ``holds_work_on`` is the wider question)."""
        for run in self.engine.runs(record=ref, status="running", limit=200):
            if self.db.items.find_one({"run_id": run["id"], "step_id": {"$in": list(steps)},
                                       "status": {"$in": ["open", "claimed", "held"]},
                                       "$or": [{"assignee": member["id"]}, {"claimed_by": member["id"]}]}):
                return True
        return False

    def holds_work_on(self, member: dict, ref: str) -> bool:
        """Whether the member has work to do on the record now: an open step of a run walking it is theirs (named or
        claimed by them, or one they may take)."""
        for run in self.engine.runs(record=ref, status="running", limit=200):
            for item in self.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"},
                                            "status": {"$in": ["open", "claimed", "held"]}}):
                if member["id"] in (item.get("assignee"), item.get("claimed_by")) \
                        or self.engine.eligibility(member, item)[0]:
                    return True
        return False

    def _in_force_for(self, member: dict | None, rec: dict) -> dict | None:
        """The version row in force of a record being revised, when this member is not shown its draft; else None."""
        return next(iter(self._faces_among(member, [rec]).values()), None)

    def _told_through(self, viewer: dict | None, ref: str) -> tuple[int, int | None] | None:
        """For a record being revised that the viewer has no part in, how far its history is told to them: ``(version,
        seq)``, the revision in force and the first event they are not told of (the draft's first write; None when the draft
        has no event of its own). None for anyone told everything. Events pair with versions from the tail, as
        ``_record_changes`` reads them: the first versions written with no event come first."""
        rtype, _, rid = ref.partition("/")
        held = self._in_force_for(viewer, self.records.read(rtype, rid) or {})
        if not held:
            return None
        versions = [v["version"] for v in self.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", ASC)],
                                                                       fields=["version"])]
        events = self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {
            "$in": ["record.created", "record.updated", "record.converted"]}}, sort=[("seq", ASC)])
        seqs = [e["seq"] for e in events if e["action"] != "record.converted" or (e.get("data") or {}).get("kind_change")]
        lead = len(versions) - len(seqs)
        after = sum(1 for v in versions if v <= held["version"]) - lead   # how many of the writes are told
        boundary = seqs[max(0, after)] if max(0, after) < len(seqs) else None
        return held["version"], boundary

    def face_of(self, member: dict | None, rec: dict | None, reach=None) -> dict | None:
        """The stored record as the member may see it: redacted, and, for a record being revised that they have no
        part in, the revision in force in the draft's place (its values and files; the record's own meta)."""
        return visibility.redact(self, member, self.as_shown(member, [rec])[0] if rec else rec, reach=reach)

    def as_shown(self, member: dict | None, recs) -> list[dict]:
        """These stored records with the revision in force in the place of each draft the member is not shown, in the same order and
        not redacted yet: its values and files, with the record's own meta and the place it is kept now (a move makes no version)."""
        recs = list(recs)
        faces = self._faces_among(member, recs)
        if not faces:
            return recs
        out = []
        for rec in recs:
            row = faces.get(f"{rec.get('resourceType')}/{rec.get('id')}") if rec else None
            out.append(kept_where(self.record_type_for_reading(rec["resourceType"]), {**row["data"], "meta": rec.get("meta")}, rec, listed=True)
                       if row else rec)
        return out

    def _faces_among(self, member: dict | None, recs) -> dict[str, dict]:
        """``{Type/id: the version row in force}`` for each of these stored records that is being revised and whose draft the member
        is not shown (``sees_draft``). The one place that says so: a record's page, a list, a count and a chart all ask here."""
        if member is None or member.get("kind") == "automation":
            return {}
        recs = list(recs)
        types: dict[str, schema.RecordType | None] = {}
        for t in {(rec or {}).get("resourceType") or "" for rec in recs}:
            types[t] = self.record_type_for_reading(t) if t else None
        others = [rec for rec in recs if rec and (rt := types[rec.get("resourceType") or ""]) and self._as_followed(rt, rec).states_by]
        if others:
            self.prefetch_run_versions(others)   # one question for them all, however many they are
        held = []
        for rec in recs:
            t = (rec or {}).get("resourceType") or ""
            own = self.as_held(types[t], rec)   # (a record with another workflow's states is being revised by that one's)
            lc = own.lifecycle if own else None
            if lc and lc.get("in_use") and lc.get("revising") and schema.first(rec, lc["path"]) in lc["revising"]:
                held.append(rec)
        writes = self.those(member, "edit", held) if held else ()
        held = [rec for rec in held if f"{rec['resourceType']}/{rec['id']}" not in writes]
        return {ref: row for ref, row in self.in_force_rows(held).items() if not self.holds_work_on(member, ref)} if held else {}

    def faces(self, member: dict | None, kin) -> dict[str, dict]:
        """``{Type/id: the version row in force}`` for every record of these types that is being revised and whose draft
        the member is not shown (``sees_draft``): the version :meth:`face_of` gives of one, for a search over many."""
        out: dict[str, dict] = {}
        if member is None or member.get("kind") == "automation":
            return out
        for tid in kin:
            rt = self.record_type_for_reading(tid)
            where = self._revising_where(rt)
            if where is None or self.may_everywhere(member, "edit", tid):
                continue
            rows = self.db.records.find({"type": tid, **where}, fields=["data"])
            out.update(self._faces_among(member, [r["data"] for r in rows]))
        return out

    def face_stages(self, member: dict | None, kin, at: str = "") -> list[dict]:
        """What a pipeline over records of these types needs to read each as the member is shown it (``faces``,
        ``views_query.face_stages``: ``at``, the record a reference named). Nothing where no draft is kept from them."""
        from .views_query import face_stages
        faces = self.faces(member, kin)
        where = {p for t in {ref.partition("/")[0] for ref in faces} for p in schema.place_paths(self.record_type_for_reading(t))}
        return face_stages(self.db.record_versions.c.name, faces, at, sorted(where))

    def _refuse_reach(self, member: dict, ref: str, rtype: str, scope: str | None, what: str, words: str) -> None:
        """A write is refused for want of reach: ``access.denied`` (kept though the write's transaction is undone: ref
        and the scope **type** only) and Denied in words."""
        who = member.get("name") or member.get("id")
        self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={
            "relation": "member", "what": what, "scope": (scope or "").partition("/")[0]}))
        raise Denied(f"{who} may not {words}")

    def _check_reach_before(self, member: dict, rt: schema.RecordType, ref: str, before: dict, *, comments: bool = False) -> None:
        """A person or an agent changes only a record they reach: a person cannot write what they cannot see; nor one with a limit on changing
        it that they are not on (``comments``: they only comment, which that says nothing of)."""
        reach = self.reach(member)
        if reach.keeps_from(before):
            if rt.id_of_words:
                self._require_reach(member, before, f"change this {schema.mid_sentence(rt.label)}")
            self._refuse_reach(member, ref, rt.id, reach.scope_of(before), f"change {schema.mid_sentence(rt.label)} records",
                               f"change this {schema.mid_sentence(rt.label)}: {self._why_out_of_reach(reach, rt.id)}.")
        if not comments and reach.change_kept_from(before):
            self._refuse_change(member, ref, f"change this {schema.mid_sentence(rt.label)}")

    def _refuse_change(self, member: dict, ref: str, words: str) -> None:
        """A write that a limit on changing the record refuses (``nova/limits.py``), of someone who may open it."""
        self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={"relation": "limit", "what": words}))
        raise Denied(self._limited_words(member, words))

    @staticmethod
    def _limited_words(member: dict, words: str) -> str:
        return f"{member.get('name') or member.get('id')} may not {words}: who may change it is limited to some people."

    def change_limit_refusal(self, member: dict, rec: dict, words: str = "", *, reach=None) -> str | None:
        """Why ``member`` may not change the record, or do ``words`` to it, by the limit on changing it (``nova/limits.py``), or None."""
        if not (reach or self.reach(member)).change_kept_from(rec):
            return None
        return self._limited_words(member, words or f"change this {self._label_of(rec['resourceType'])}")

    def _why_out_of_reach(self, reach, rtype: str) -> str:
        """Why something of the type is out of someone's reach, as a refusal goes on about them. It is said of the type, and is the same whichever
        it is, so that it tells nobody whether a record is there, or which of these keeps it from them."""
        words = [*([f"the {self._scope_label(rtype)} does not let them"] if reach.differs(rtype) else []),
                 *(["it is limited to other people"] if reach.limited_somewhere(rtype) else [])]
        return ", or ".join(words) or f"the {self._scope_label(rtype)} does not let them"

    def _check_reach_after(self, member: dict, rt: schema.RecordType, ref: str, before: dict, after: dict) -> None:
        """A record moved to another scope needs reach to both: the one it left (asked before) and the one it enters; so does one put under
        another record, whose limits it comes under. Into a space that follows another permission specification, it needs the Create list
        there too, or the Edit list (``_check_create_there``)."""
        now, reach = self._shut_to(member, rt, {"resourceType": rt.id, **after}), self.reach(member)
        if now and now not in (reach.scope_of(before), *limitsmod.named_above(self, {"resourceType": rt.id, **before})):
            self._refuse_reach(member, ref, rt.id, reach.scope_of({"resourceType": rt.id, **after}) or now, f"move {schema.mid_sentence(rt.label)} records",
                               f"move this {schema.mid_sentence(rt.label)} there: {self._why_out_of_reach(reach, rt.id)}.")
        if rt.id in reachmod.plan_of(self).scoped:
            self._check_create_there(member, rt, ref, before, after)

    def _check_create_there(self, member: dict, rt: schema.RecordType, ref: str, before: dict, after: dict) -> None:
        """A record that comes into a space where other permission lines hold is new to it: whoever moves it is on the Create list there, for
        it and for the type of everything it holds, at any depth; for a type that only a workflow makes, on the Edit list (``_asked_there``).
        Between spaces that follow the same specification nothing is asked."""
        if member.get("kind") == "automation" or not permission_lines.others(self):
            return
        reach, there = self.reach(member), {"resourceType": rt.id, **after}
        if reach.follows({"resourceType": rt.id, **before}) == (now := reach.follows(there)):
            return
        scope = self._scope_label(rt.id)
        self.require_listed(member, self._asked_there(rt), rt.id, f"move {self.records_words(rt.id)} into this {scope}", at=there)
        held = [self.record_type_for_reading(t) for t in {r.partition("/")[0] for r in self.owned_below(ref)}]
        if not all(self.can(member, SCHEME_RELATIONS[self._asked_there(t)], self.lists_in(t, now)) for t in held):
            self._refuse_reach(member, ref, rt.id, reach.scope_of(there), f"move {schema.mid_sentence(rt.label)} records",
                               f"move this {schema.mid_sentence(rt.label)} into this {scope}: it holds something they may not add there.")

    def _shut_to(self, member: dict, rt: schema.RecordType, rec: dict) -> str | None:
        """What keeps ``member`` from keeping ``rec`` where it says: a record it would be under that a limit keeps from them, or an owner that is
        not there, of a type they may be kept from. The write is refused in the same words for each, so that it does not say which ids exist
        (as ``reached_record`` does for the record itself)."""
        reach = self.reach(member)
        if reach.sees_all:
            return None
        owner = rt.owner and schema.ref_of(schema.first(rec, rt.owner["path"]))
        # (without limits, what it is under is read only where that can say something)
        there_may_be = owner and reach.hides(owner.partition("/")[0])
        for up in limitsmod.named_above(self, {**rec, "resourceType": rt.id}) if reach.limited_somewhere() else [owner] if there_may_be else []:
            there, t = self.resolve_record(up)[0], up.partition("/")[0]
            if there is None and (reach.hides(t) if up == owner else reach.limited_somewhere(t)):
                return up
            if there is not None and reach.limit_kept_from(there):
                return up
        return None

    def _check_reach_create(self, member: dict, rt: schema.RecordType, data: dict) -> None:
        """A record is made under nothing that a limit keeps from whoever makes it: a person adds nothing to what they cannot see."""
        if up := self._shut_to(member, rt, rec := {"resourceType": rt.id, **data}):
            self._refuse_reach(member, f"{rt.id}/", rt.id, self.reach(member).scope_of(rec) or up, f"add {schema.mid_sentence(rt.label)} records",
                               f"add {schema.with_article(schema.mid_sentence(rt.label))} there: {self._why_out_of_reach(self.reach(member), rt.id)}.")

    def records_words(self, rtype: str) -> str:
        """What a refusal calls a type's records: its plural as the rest of the UI says it ("Service orders"), never
        the class name ("ServiceOrder"). The type's id when it is not known."""
        rt = self.record_type_for_reading(rtype)
        return schema.mid_sentence(rt.plural) if rt is not None else rtype

    def _label_of(self, rtype: str) -> str:
        rt = self.record_type_for_reading(rtype)
        return schema.mid_sentence(rt.label if rt is not None else rtype)

    def _scope_label(self, rtype: str) -> str:
        """What the type's scope is called, in lower case (``project``): the label of the scope type its records
        fall under."""
        return reachmod.plan_of(self).labels.get(rtype) or "scope"

    def _require_reach(self, member: dict, rec: dict, what: str) -> None:
        """The record is in the member's reach, or Denied in words (a person who asks for a record by its address
        is told that they may not open it, never what it is kept in; ``closed_refusal``) and ``access.denied`` on the track with
        the record and the scope's **type** (never its name)."""
        reach = self.reach(member)
        if not reach.keeps_from(rec):
            return
        ref, rtype = f"{rec['resourceType']}/{rec['id']}", rec["resourceType"]
        self._deny_reach(member, ref, rtype, (reach.scope_of(rec) or "").partition("/")[0], what)

    def _deny_reach(self, member: dict, ref: str, rtype: str, scope_type: str, what: str) -> None:
        self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={"relation": "member", "what": what, "scope": scope_type}))
        raise self.closed_refusal(ref, self.out_of_reach_words(member, rtype, what))

    def closed_refusal(self, ref: str, words: str) -> HubError:
        """How a record somebody may not open is refused: in ``words``, which say whom to ask. Where its id could be guessed
        (``RecordType.id_of_words``) that would tell them that there is one: it is refused as an id that is nobody's is."""
        return NotFound(f"there is no {ref}") if self._id_of_words(ref) else Denied(words)

    def _id_of_words(self, ref: str) -> bool:
        rtype, _, rid = ref.partition("/")
        rt = self.record_type_for_reading(rtype) if rid else None
        return rt is not None and rt.id_of_words

    def require_there(self, member: dict, ref: str) -> None:
        """Of a record whose id could be guessed: NotFound, in the same words, when there is none and when the member may not open it, before
        anything else is said of it (its versions, its files, what was asked for). It may be named by a type above its own (``Record/x``).
        Nothing for any other type: its own call answers."""
        rtype = ref.partition("/")[0]
        if self._id_of_words(ref):
            self.require_listed(member, "view", ref, f"read {self.records_words(rtype)}")
            if self.reached_record(member, ref, f"open this {self._label_of(rtype)}") is None:
                raise NotFound(f"there is no {ref}")
        elif any(self._id_of_words(f"{t}/x") for t in self.family(rtype)):
            now = self.resolve_ref(ref)
            if now is None or self._id_of_words(now) and not naming.may_be_told(self, member, now):
                raise NotFound(f"there is no {ref}")

    def out_of_reach_words(self, member: dict, rtype: str, what: str) -> str:
        """Why the member may not do ``what`` to a record out of their reach. It is said of the type: where some spaces let them read it and others
        do not, and where anything here is limited, the words are the same for each of these and for a record that is not there."""
        reach = self.reach(member)
        why = [*([f"its {self._scope_label(rtype)} does not let you"] if reach.differs(rtype) or not reach.limited_somewhere(rtype) else []),
               *(["it is limited to other people"] if reach.limited_somewhere(rtype) else [])]
        return f"You may not {what}: {', or '.join(why)}. Ask someone who can open it."

    def reached_record(self, member: dict, ref: str, what: str) -> dict | None:
        """The raw record a call that is not a read is about (a run started on it, a link made to it), or Denied as
        ``read_record`` refuses it when it is out of the member's reach. Where they may read the type in some spaces only, or anything here is
        limited, a record that is not there is refused the same way (the call must not say which
        ids exist); elsewhere a missing record is None, for the caller to say so. Automation reaches all."""
        rtype, rid = ref.split("/", 1)
        rec = self.records.read(rtype, rid)
        if rec is not None:
            self._require_reach(member, rec, what)
            return rec
        reach = self.reach(member)
        plan = reachmod.plan_of(self)
        if reach.hides(rtype):
            roots = plan.falls.get(rtype) or ()
            self._deny_reach(member, ref, rtype, roots[0] if roots else "", what)
        return None

    # ------------------------------------------------------------------ restrictions (restrictions.py)
    def withheld(self, member: dict | None, subject: str) -> dict:
        """What restrictions on a subject's file withhold from the member, for a page to say so: ``{"note",
        "restrictions", "override" (their emergency access in force, or None), "may_override"}``; an empty dict
        when nothing in the file is restricted."""
        ds = self.restrictions.of_subject(subject)
        if not ds:
            return {}
        over = self.restrictions.override(member, subject)
        mine = [d["ref"] for d in ds if not self.restrictions._allowed(member, d)]
        return {"note": self.restrictions.note(subject), "restrictions": mine, "allowed": not mine,
                "override": over if mine else None, "may_override": bool(mine) and self.restrictions.may_override(member)}

    def break_glass(self, member: dict, ref: str, reason: str) -> dict:
        """Open, in an emergency and with a reason, what a restriction withholds of ``ref``'s file from the member:
        tracked as a view (``how = "override"``), reviewed by the privacy officer (``restrictions.py``)."""
        return self.restrictions.break_glass(member, ref, reason)

    def redact(self, member: dict | None, rec: dict | None) -> dict | None:
        """What the member may see of a record (visibility.redact): every record handed to a member goes through
        it, on every page, list, export, API and agent context. Without the fields of a data class they may not read,
        what a subject's directive withholds, and a record out of their reach (a stub that says nothing of it). It takes any
        version of a record, so it says nothing of a draft: a stored record goes through ``face_of``."""
        return visibility.redact(self, member, rec)

    def redact_all(self, member: dict | None, recs) -> list[dict]:
        """Stored records as the member may see them, as ``face_of`` gives each: a list of them never tells of a draft their
        page does not show."""
        reach = self.reach(member)  # one for the lot: what it read of the scopes it asks of once
        recs = list(recs)
        reach.ahead(recs)
        recs = self.as_shown(member, recs)
        visibility.references_ahead(self, recs, reach)
        return [visibility.redact(self, member, r, reach=reach) for r in recs]

    # ------------------------------------------------------------------ access scoped to a record's members (reach.py)
    def reach(self, member: dict | None):
        """What the member may reach (``nova/reach.py``), for one request or call: build it
        where it is used and let it go; nothing is kept between requests, so somebody taken off a limit loses what is under it
        on their next one."""
        return reachmod.Reach(self, member)

    def kept_from(self, member: dict | None, ref: str | None, reaching: bool = False, reach=None) -> bool:
        """Whether a record (or a subject) at ``ref`` is out of the member's reach: what a subject's directive
        withholds from them (``Restrictions.withholds_from``), or what is out of their reach (``Hub.reach``). The one
        question to ask of a ref that is not read: a copy of its content made elsewhere (a step's output, a notice,
        a message) is shown only when it is no. ``reaching``: as ``withholds_from`` has it. ``reach``: the member's
        Reach already built (for one pass over many refs; ``self.reach(member)`` is made once and given to each)."""
        return bool(ref) and (self.restrictions.withholds_from(member, ref, reaching)
                              or (reach or self.reach(member)).keeps_from(ref))

    def _out_of_writers_reach(self, member: dict | None, ref: str | None) -> bool:
        """Whether a record a write check is about to name is out of the writer's reach (a scope they are not in, a
        directive): the check then says only what the writer's own value clashes with, never a title, key or ref of
        it. No member (a check run for the hub itself, a pack upgrade) and automation reach all of it."""
        if member is None:
            return False
        return self.kept_from(member, ref) or acting.is_model(member) and not self.may_read(member, ref.split("/", 1)[0])

    def _scope_columns(self, rec: dict, strict: bool = False) -> dict:
        """What the record store keeps for scopes with a record (``nova/reach.py``, ``columns``), and for a view the space it is in
        (``view_in``); ``strict``: worked out from the records alone (a part's scope from its owner's record, not its column), to
        check a column by."""
        return {**reachmod.columns(self, rec, strict), **view_in(self, rec)}

    def search_records(self, member: dict, rtype: str | list[str] | None = None, *, text: str | None = None,
                       limit: int | None = 200, subject: str | None = None, field: str | None = None,
                       since: str | None = None, until: str | None = None, offset: int = 0,
                       match: dict | None = None, order: dict | None = None, joins: list | None = None,
                       max_ms: int | None = None, aside: bool = False, as_seen: bool = False,
                       kinds: bool = True) -> list[dict]:
        """Records as the member may see them (the store's search, then ``redact``), a page of them (``limit`` from
        ``offset``), counted in the database. A search by words matches only what the member may read of each
        record: the database looks for each word in the parts of the record whose data classes they read, so a
        hidden field's value never matches and nothing is read into the hub to be filtered. A range over a field
        they may not read is refused. ``match`` and ``order`` (a list's filters and sort, ``nova.listing.parse``, which
        leaves out any field they may not read) are run in the database.

        The member must read the type's data class, as for :meth:`read_record` (a caller that forgets to check
        does not leak a class); across every type (no ``rtype``), records of types they may not read are left out.
        ``rtype`` may be a list of types (a query over several): the kinds the member may read are worked out first,
        so the page, its offset and the total are of what they may read. ``joins`` and ``max_ms``: see the store's
        ``search`` (``TooCostly`` when it takes longer). ``aside``: with the records put aside by their lifecycle (a folder
        removed, a draft discarded), which a list and a search leave out (``_listed_where``); one deleted by the core's mark
        is left out always (``LocalRecordStore._filter``). A record being revised is
        matched, ordered and given at its revision in force to who is not shown the draft (``faces``). ``as_seen``: and by the
        words its page shows of each one (``_search_as_seen``): a query's, whose ``match`` is not asked whether it names a state
        of what is put aside (``nova/query.py`` asks for those with ``aside``).
        A type takes in every type under it (one data class: a type under another keeps its parent's); one type with
        ``kinds`` false, its own records alone.
        ``member`` None (a lookup that sees only what every reader does) and the hub's own automation are not
        checked."""
        checked = member is not None and not visibility._sees_all(member)
        if isinstance(rtype, list) and not rtype:
            return []  # a list of no types: nothing to search (never every type)
        if checked and rtype and isinstance(rtype, str) and self.lists_or_none(rtype):
            self.require_listed(member, "view", rtype, f"read {self.records_words(rtype)}")
        if field and rtype and isinstance(rtype, str) and visibility.hides_path(self, member, rtype, field):
            raise Denied(f"{member.get('name', '')} may not search {self.records_words(rtype)} by {field}")
        kin = self._kin_of(member, rtype) if kinds else [rtype]
        if checked and kin:
            kin = self._readable_kin(member, rtype if isinstance(rtype, str) else None, kin)
            if not kin:
                return []
        listed = {k: v for k, v in (("match", match), ("order", order), ("joins", joins), ("max_ms", max_ms))
                  if v is not None}
        if listed and not hasattr(self.records, "reindex"):
            raise Invalid("a list is filtered and sorted in Nova's own record store, and this organization keeps its "
                          "records elsewhere")
        if as_seen or (match or order or joins or text) and hasattr(self.records, "reindex"):
            listed.update(self._search_as_seen(member, kin, text, joins, as_seen))
        # reach: what the member may reach under scopes, in the query itself, so the rows, the offsets and every count
        # beside them leave out what is out of reach (a store that cannot be filtered keeps no scoped types)
        frag = self._listed_where(member, kin, None if as_seen else match, aside, bool(text))   # (a query says for itself what it asks for)
        if frag:
            listed["reach"] = frag
        if not text:
            recs = self.redact_all(member, self.records.search(kin, subject=subject, limit=limit, field=field,
                                                               since=since, until=until, offset=offset, **listed))
            if member is None:
                recs = self.reachable(recs)  # no member reaches nothing closed: a stub of it says it is there
            return self._readable_only(member, recs) if checked and not rtype else recs
        recs = self._search_words(member, kin, text=text, limit=limit, subject=subject, field=field,
                                  since=since, until=until, offset=offset, listed=listed)
        if member is None:
            recs = self.reachable(recs)
        if checked and not rtype:
            recs = self._readable_only(member, recs)
        if not self.restrictions.any():
            return recs
        # what a person's directive withholds never matches: a record shown masked is matched against what is shown
        from .records import search_text, words_of
        words = words_of(text)
        return [r for r in recs if not visibility.withheld(r) or all(w in search_text(self.searched(r)) for w in words)]

    def _kin_of(self, member: dict | None, rtype) -> list[str] | None:
        """The types a search or count on ``rtype`` takes in: a type and those under it, or the same for each type of a
        list (each once, in order); None for every type."""
        if not rtype:
            return None
        if isinstance(rtype, str):
            return self.family(rtype)
        return list(dict.fromkeys(k for t in rtype for k in self.family(t)))

    def _readable_kin(self, member: dict, rtype: str | None, kin: list[str]) -> list[str]:
        """The types a search or count on ``rtype`` takes in for the member: the kinds they may read. A kind may name a
        scheme of its own (a type under another may say ``scheme``), and a core base type (Page) takes in types of
        several, so each kind is asked for itself: a record is read by its own kind's scheme, never its parent's."""
        return [t for t in kin if self.may_read(member, t)]

    def readable_family(self, member: dict | None, rtype: str) -> list[str]:
        """A type and the types under it that the member may read (each by its own scheme). The type itself where none is:
        its callers have asked about it already."""
        kin = self.family(rtype)
        if member is None or visibility._sees_all(member):
            return kin
        return [t for t in kin if self.may_read(member, t)] or [rtype]

    def reach_filter(self, member: dict | None, types=None, *, limited: bool = True) -> dict | None:
        """The database condition that leaves out of a query on ``records`` what the member may not reach under
        scopes (``Reach.filter``), or None: no limit (the hub's own automation, no member, no scoped type, a store
        that is not Nova's own). AND it into every query a member's list, count, search or export is made of. ``limited``: as
        ``Reach.filter`` has it."""
        if member is None or not hasattr(self.records, "reindex"):
            return None
        frag, views = self.reach(member).filter(list(types) if types else None, limited=limited), self._views_filter(member, list(types) if types else None)
        return {"$and": [frag, views]} if frag and views else frag or views

    def count_there(self, member: dict, types: list[str]) -> int:
        """How many records of these types there are, for an export that says how many it left out: whether or not the member may read them,
        but for those that a limit alone keeps from them (``visibility.not_there``), of which nothing is said."""
        of = [{"type": {"$in": types}}, self.there_filter(None, types)]
        count = lambda *more: self.db.records.count({"$and": [*of, *(x for x in more if x)]})  # noqa: E731
        kept = count(self.reach_filter(member, types, limited=False)) - count(self.reach_filter(member, types)) if self.reach(member).limited_somewhere() else 0
        return count() - kept

    def types_kept_apart(self) -> list[str]:
        """The types a search of everything leaves out, which are listed when they are asked for by type: people are found as people
        (their account), not a second time as records, and how the organization works is not among what it works on."""
        return [*self.types_of_members(), *self.fixed_types()]

    def _listed_where(self, member: dict | None, kin: list[str] | None, match: dict | None, aside: bool, words: bool = False) -> dict | None:
        """The database condition of a member's list, search or count: what is in their reach (``reach_filter``) and,
        unless ``aside``, not a record its lifecycle put aside (``gone``: a folder removed, a draft discarded). A ``match``
        that asks for that state of the type (``asks_for_gone``) sees them. ``words``: it is a search by words. None: no limit."""
        frag = self.reach_filter(member, kin)
        if kin is None and hasattr(self.records, "reindex"):
            # (nor is a view part of what there is, in a list or a total: it is found by its words, or by its type)
            apart = [*self.types_kept_apart(), *([self.view_type()] if self.view_type() and not words else [])]
            of = {"type": {"$nin": apart}}
            frag = ({"$and": [frag, of]} if frag else of) if apart else frag
        if aside or not hasattr(self.records, "reindex"):
            return frag
        types = {t: self.record_type_for_reading(t) for t in kin} if kin else self.record_types_for_reading()
        asked = json.dumps(match, default=str) if match is not None else ""
        out = [{"type": t, f"data.{rt.lifecycle['path']}": {"$in": list(rt.lifecycle["gone"])}}
               for t, rt in types.items() if rt is not None and (rt.lifecycle or {}).get("gone")
               and not (re.search(rf"data\.{re.escape(rt.lifecycle['path'])}\b", asked) and self.asks_for_gone(rt, asked))]
        if not out:
            return frag
        return {"$and": [frag, {"$nor": out}]} if frag else {"$nor": out}

    def count_records(self, member: dict | None, rtype=None, *, subject: str | None = None, text: str | None = None,
                      match: dict | None = None, joins: list | None = None, max_ms: int | None = None,
                      aside: bool = False, as_seen: bool = False) -> int:
        """How many records :meth:`search_records` would list for the member (a type and those under it, or a list of
        types, or every type), counted in the database with the same reach condition, so a count never differs from its
        list. ``text``, ``match`` and ``joins``: a query's (words in what the member may read, a condition, the records
        it follows); ``max_ms``: ``TooCostly`` past it; ``as_seen``: as the search has it."""
        kin, asked = self._counted(member, rtype, text, match, joins, max_ms, aside, as_seen)
        if kin == []:
            return 0
        if not hasattr(self.records, "count"):
            return len(self.records.search(kin, subject=subject, limit=None))
        return self.records.count(kin, subject=subject, **asked)

    def group_records(self, member: dict | None, rtype, stages: list[dict], *, text: str | None = None, match: dict | None = None,
                      joins: list | None = None, max_ms: int | None = None, aside: bool = False, as_seen: bool = False) -> list[dict]:
        """What the pipeline ``stages`` make of the records :meth:`count_records` would count for the member, asked the same way: a
        total never takes in a record its list would not show. The stages read each record as the member's list matches it
        (``as_seen``), and mask what is withheld from them themselves (``listing.Columns``)."""
        kin, asked = self._counted(member, rtype, text, match, joins, max_ms, aside, as_seen, stages=True)
        if kin == []:
            return []
        if not hasattr(self.records, "grouped"):
            raise Invalid("totals are worked out in Nova's own record store, and this organization keeps its records elsewhere")
        return self.records.grouped(kin, stages, **asked)

    def _counted(self, member: dict | None, rtype, text, match, joins, max_ms, aside: bool, as_seen: bool,
                 stages: bool = False) -> tuple[list | None, dict]:
        """The types a count (or, with ``stages``, a total) takes in for the member (none: nothing to count; None: every type)
        and what the store is asked with."""
        if isinstance(rtype, list) and not rtype:
            return [], {}
        kin = self._kin_of(member, rtype)
        if kin and member is not None and not visibility._sees_all(member) and isinstance(rtype, (str, list)):
            kin = self._readable_kin(member, rtype if isinstance(rtype, str) else None, kin)
            if not kin:
                return [], {}
        if not hasattr(self.records, "count"):
            return kin, {}
        extra: dict = {}
        if text:
            types = {t: self.record_type_for_reading(t) for t in kin} if kin else self.record_types_for_reading()
            guarded = {t for t, rt in types.items() if visibility.hidden_fields(self, member, rt)}
            if guarded:
                self._search_ready(guarded)
                classes = {f["data_class"] for rt in types.values() if rt is not None for f in rt.classed_fields}
                extra = {"visible": {dc for dc in classes if member and self.allowed(member, "view", ("scheme", dc))},
                         "plain": [t for t, rt in types.items() if rt is None or not rt.classed_fields]}
            extra["text"] = text
        for k, v in (("match", match), ("joins", joins), ("max_ms", max_ms)):
            if v is not None:
                extra[k] = v
        if as_seen or match or joins or text or stages:
            extra.update(self._search_as_seen(member, kin, text, joins, as_seen))
        return kin, {**extra, "reach": self._listed_where(member, kin, None if as_seen else match, aside, bool(text))}

    def _search_as_seen(self, member: dict | None, kin: list[str] | None, text: str | None, joins: list | None,
                        words: bool = True) -> dict:
        """What a search and its count are given so that they read each record as its page shows it to the member, and not
        as it is stored (``joins`` and ``by_hand`` of the store's ``search``): a record being revised that they have no part
        in is its revision in force (``faces``), and the words index is not believed where it holds more than they are
        shown (a draft's words, a file's kept from a hosted model, what a directive withholds): those records are read here.
        ``words`` False: of those, a draft's alone."""
        kin = list(kin) if kin else [t for t in self.record_types_for_reading() if member is None or self.may_read(member, t)]
        swap = self.face_stages(member, kin)
        out: dict = {"joins": [*swap, *(joins or [])]} if swap or joins else {}
        if not text:
            return out
        no = self._found_by_rows_unseen(member, kin, text)
        if not (words or swap):
            return {**out, "by_hand": (set(), no)} if no else out
        faces = self.faces(member, kin) if swap else {}
        from .records import has_words
        self._search_ready(kin)
        yes = {ref for ref, row in faces.items() if has_words(self.searched(self.redact(member, row["data"])), text)}
        no = no - set(faces) | set(faces) - yes
        about, whole = set(), []   # the subjects something is withheld of, and the types whose file words are
        for t in kin if words else ():
            rt = self.record_type_for_reading(t)
            mk = self.restrictions.masks_for(member, rt)
            about |= mk["subjects"] | {r.split("|", 1)[1] for r in mk["records"]} | {s for ss in mk["fields"].values() for s in ss}
            if visibility.from_files(self, member, rt):
                whole.append(t)
        doubt = [x for x in ({"subject": {"$in": sorted(about)}} if about else None,
                             {"type": {"$in": whole}} if whole else None) if x]
        if doubt:
            seen = self.redact_all(member, self.records.search(kin, text=text, limit=None, reach={"$or": doubt}))
            no |= {f"{r['resourceType']}/{r['id']}" for r in seen if not has_words(self.searched(r), text)} - set(faces)
        if yes or no:
            out["by_hand"] = (yes, no)
        return out

    def _found_by_rows_unseen(self, member: dict | None, kin: list[str] | None, text: str) -> set[str]:
        """The records that hold the words ``text`` only in rows about a record the member may not open, or in what refers to one: they are handed
        out without those (``visibility.redact``), so a search and its count do not find them by what those say. Nobody else's search reads more."""
        if visibility._sees_all(member) or not hasattr(self.records, "reindex"):
            return set()
        types, reach = {t: self.record_type_for_reading(t) for t in kin} if kin else self.record_types(), self.reach(member)
        paths = {t: visibility.less_of(rt, reach, text) for t, rt in types.items()}
        where = visibility.rows_where(paths)
        if where is None:
            return set()
        from .records import has_words
        self._search_ready(types)
        found = self.records.search(kin, text=text, limit=None, reach=where)
        return {f"{r['resourceType']}/{r['id']}" for was, r in zip(found, self.redact_all(member, found))
                if not has_words(self.searched(r), text) and not visibility.rows_whole(paths[was["resourceType"]], was, r)}

    def _reach_arg(self, member: dict | None, types, aside: bool = False) -> dict:
        """``{"reach": <condition>}`` for a call to the store's search, or nothing: what a member's own listing adds, their
        reach and (unless ``aside``) that nothing its lifecycle put aside is listed."""
        frag = self._listed_where(member, list(types) if types else None, None, aside)
        return {"reach": frag} if frag else {}

    def require_reach(self, member: dict | None, ref: str) -> None:
        """Refuse, as opening the record is refused, when ``ref`` is out of the member's reach under scopes: for what
        reads a record's versions, comments or live text without reading the record (``read_record`` is the one
        that says why, and writes ``access.denied``). Nothing for the hub's own automation or a record they reach."""
        if member is not None:
            self.require_there(member, ref)
        if member is not None and self.reach(member).keeps_from(ref):
            self.read_record(member, ref)  # raises the refusal
            raise Denied(f"{member.get('name', 'they')} may not open {ref}")  # (read_record always raises here)

    def within_reach(self, member: dict | None, recs) -> list[dict]:
        """``recs`` (unredacted, as the store gives them) without those out of the member's reach under scopes: for a
        caller that looked a record up as no one in particular (``member`` None: all of them, unchecked)."""
        if member is None:
            return list(recs)
        reach = self.reach(member)
        return [r for r in recs if not reach.keeps_from(r)]

    def reachable(self, recs) -> list[dict]:
        """``recs`` (records redacted for a member) without those that are out of the member's reach, which
        ``redact`` leaves as a stub: a list of what links to, sits under or is part of a record says nothing of
        them."""
        return [r for r in recs if not ((visibility.withheld(r) or {}).get("scope"))]

    def _readable_only(self, member: dict, recs: list[dict]) -> list[dict]:
        seen: dict[str, bool] = {}

        def ok(r):
            t = r.get("resourceType") or ""
            if t not in seen:
                seen[t] = not self.closed_type(member, t)
            return seen[t]
        return [r for r in recs if ok(r)]

    def _search_words(self, member: dict, kin: list[str] | None, *, text: str, limit: int | None, subject: str | None,
                      field: str | None, since: str | None, until: str | None, offset: int,
                      listed: dict | None = None) -> list[dict]:
        types = {t: self.record_type_for_reading(t) for t in kin} if kin else self.record_types_for_reading()
        guarded = {t for t, rt in types.items() if visibility.hidden_fields(self, member, rt)}
        if guarded and hasattr(self.records, "reindex"):
            self._search_ready(guarded)
            classes = {f["data_class"] for rt in types.values() if rt is not None for f in rt.classed_fields}
            visible = {dc for dc in classes if member and self.allowed(member, "view", ("scheme", dc))}
            plain = [t for t, rt in types.items() if rt is None or not rt.classed_fields]
            recs = self.records.search(kin, subject=subject, limit=limit, text=text, field=field, since=since,
                                       until=until, offset=offset, visible=visible, plain=plain, **(listed or {}))
            return self.redact_all(member, recs)
        if guarded:  # a store that cannot look in parts: match what the member sees, here
            from .records import search_text, words_of
            words = words_of(text)
            recs = self.redact_all(member, self.records.search(kin, subject=subject, limit=None, text=text,
                                                               field=field, since=since, until=until))
            recs = [r for r in recs if all(w in search_text(self.searched(r)) for w in words)]
            return recs[offset:][:limit] if limit is not None else recs[offset:]
        if hasattr(self.records, "reindex"):
            self._search_ready(types)
            return self.redact_all(member, self.records.search(kin, subject=subject, limit=limit, text=text,
                                                               field=field, since=since, until=until, offset=offset,
                                                               **(listed or {})))
        return self.redact_all(member, self.records.search(kin, subject=subject, limit=limit, text=text,
                                                           field=field, since=since, until=until))

    VIEW_WINDOW = timedelta(minutes=15)

    def note_view(self, member: dict, ref: str, *, how: str = "opened") -> None:
        """Write down that a member saw a record (PHIA: a record of who looked at personal health information).
        People, agents and services are recorded; the same member seeing the same record again within
        ``VIEW_WINDOW`` is one view. Workflow automations act on records, and the track records those actions."""
        if not ref or member.get("kind") not in ("person", "agent", "service") or ref.partition("/")[0] in self.fixed_types():
            return   # (how the organization works is about nobody: reading a definition's page leaves nothing behind)
        # one view per visit however the record was seen; reading one of its files is a view of its own
        last = self.db.events.find_one({"subject": ref, "action": "record.viewed", "actor": member["id"],
                                        "data.how": "file" if how == "file" else {"$ne": "file"},
                                        "data.via": "model" if acting.is_model(member) else {"$ne": "model"}},
                                       sort=[("seq", DESC)])
        if last and last["at"] >= (clock.real() - self.VIEW_WINDOW).replace(microsecond=0).isoformat().replace("+00:00", "Z"):
            return
        self.track.append(member, "record.viewed", ref, data={"how": how})

    def note_list(self, member: dict | None, recs, *, how: str = "list", what: str = "",
                  text: str | None = None) -> int | None:
        """Write down that a member was shown a list of records (a list page, a search, a dashboard widget, an MCP
        search): one ``records.listed`` event naming every record shown that is about a subject (a client's), so
        the access report for each of them names this list. A list is what its rows show (titles, a name and birth
        date); opening one is a ``record.viewed`` of its own, and an export records each record it holds. The same
        member shown the same records again within ``VIEW_WINDOW`` is one listing. Returns the event, if written."""
        if not member or member.get("kind") not in ("person", "agent", "service"):
            return None
        subjects = self.subject_types()
        refs = []
        for r in recs or []:
            if not isinstance(r, dict) or not r.get("id") or not r.get("resourceType"):
                continue
            ref = f"{r['resourceType']}/{r['id']}"
            if r["resourceType"] in subjects or self.subject_of(r):
                refs.append(ref)
        if not refs:
            return None
        refs = list(dict.fromkeys(refs))
        digest = hashlib.sha256("\n".join(sorted(refs)).encode()).hexdigest()
        since = (clock.real() - self.VIEW_WINDOW).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        if self.db.events.find_one({"action": "records.listed", "actor": member["id"], "data.refs_sha256": digest,
                                    "data.how": how, "at": {"$gte": since},
                                    "data.via": "model" if acting.is_model(member) else {"$ne": "model"}},
                                   fields=["seq"]):
            return None
        return self.track.append(member, "records.listed", what or "records",
                                 data={"how": how, "count": len(refs), "refs": refs, "refs_sha256": digest,
                                       **({"search": text} if text else {})})

    # ------------------------------------------------------------------ files (attachments), in GridFS
    MAX_FILE = 25 * 1024 * 1024
    other_editors: dict = {}
    editor_settings = None
    editor = editor_of = None  # what edits office files here, and the ``EDITING`` entry that built it (``hooks.open_editor``)

    _CTYPE = re.compile(r"[a-z0-9][a-z0-9.+-]*/[a-z0-9][a-z0-9.+-]*")

    def add_file(self, member: dict, rtype: str, data: bytes, name: str = "", content_type: str = "", *,
                 _commenting: bool = False, run_id: str | None = None) -> dict:
        """Keep a file for a record of ``rtype`` and return the attachment that names it, for the record's
        attachment field: ``{blob: <sha256>, name, contentType, size}``. Whoever may make or change that type's records
        may add one, and so may a workflow step (an automation), as it may make the record: the write that names it asks the list
        that is its own (Create for a new record, Edit for one that is there). Files are
        content-addressed: the same bytes added twice are one file. ``_commenting``: the file is a save of a document
        its reader may comment in (``may_comment``, checked by the office host), kept only as comments are. ``run_id``: the run
        the member does this in (as for :meth:`update_record`): an agent asked in a comment to edit a file keeps its save."""
        rt = self._type(rtype)
        if member.get("kind") != "automation" and not _commenting:
            # a file for a new record, or for one that is there: which, only the write that names it says, and that asks the list for it
            makes = not self.listed(member, "edit", rtype, by_hand=False) and self.listed(member, "create", rtype, by_hand=False)
            self.require_writer(member, rtype, f"attach files to {self.records_words(rtype)}", run_id=run_id, action="create" if makes else "edit")
        if not data:
            raise Invalid("the file is empty")
        if len(data) > self.MAX_FILE:
            raise Invalid(f"a file is at most {self.MAX_FILE // (1024 * 1024)} MB")
        name = re.sub(r"[\x00-\x1f\x7f]", "", (name or "").replace("\\", "/").rsplit("/", 1)[-1]).strip()[:200]
        ctype = (content_type or "").split(";", 1)[0].strip().lower()
        ctype = ctype if self._CTYPE.fullmatch(ctype) else "application/octet-stream"
        sha = hashlib.sha256(data).hexdigest()
        self.db.put_file(sha, data, {"size": len(data), "contentType": ctype, "data_class": rt.data_class,
                                     "added_by": member["id"], "at": utcnow()})
        self.db.note_file(sha, adders=member["id"])  # the same bytes added again are one file with two adders
        with self.db:
            self.track.append(member, "file.added", f"file:{sha}",
                              data={"type": rtype, "size": len(data), "contentType": ctype})
        return {"blob": sha, "name": name or f"{sha[:12]}", "contentType": ctype, "size": len(data)}

    def read_file(self, member: dict, ref: str, blob: str, *, within: bool = False) -> tuple[bytes, dict]:
        """A file a record names (now or in an earlier version), for a member who may read that record. Reading it
        is a view of the record, on the track like opening it. An agent answered off the premises reads no file
        unless the organization's pack lets it (:meth:`kept_from_files`), and no agent is handed one agents are given only in
        part (``nova/agent_reads.py``). ``within``: the bytes stay in Nova, and what the member is given of them is the caller's to
        see to."""
        rtype, _, rid = ref.partition("/")
        self.require_listed(member, "view", ref, f"read {self.records_words(rtype)}")
        self.require_reach(member, ref)  # before the file is looked up: out of reach is refused as the record is
        if self.kept_from_files(member):
            self.track.append(member, "access.denied", ref, data={
                "relation": "reader", "what": "read a file: its model is off the premises, and a file stays here"})
            raise Denied(f"{member.get('name') or member['id']} answers with a model off the premises, and the "
                         f"organization has not let it read files: a file stays on the premises, read here by an agent "
                         f"whose models are")
        if not _SHA256.fullmatch(blob or ""):
            raise NotFound("there is no such file")
        named = None
        masked = self.restrictions.mask(member, self.records.read(rtype, rid))
        in_force = self.only_in_force_files(member, rtype, rid)  # a record being revised: readers get the released file
        path = self.record_type_for_reading(rtype).lifecycle["path"] if in_force else ""
        for v in self.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)], fields=["data"]):
            if in_force and schema.first(v["data"], path) != in_force:
                continue
            # a file in what a restriction withholds from them is withheld too
            seen = self.restrictions.apply(member, v["data"]) if masked else v["data"]
            named = next((a for a in _files_in(seen) if a["blob"] == blob), None)
            if named:
                break
        got = self.db.get_file(blob) if named else None
        if got is None:
            raise NotFound(f"{ref} has no such file")
        if not within and agent_reads.of(self, member, ref, named) is not None:
            self.track.append(member, "access.denied", ref, data={"relation": "reader", "what": "read a file agents are given only in part"})
            raise Denied(agent_reads.NOT_WHOLE)
        data, meta = got
        self.note_view(member, ref, how="file")
        return data, {"name": named.get("name") or blob[:12], "contentType": meta.get("contentType")
                      or "application/octet-stream", "size": len(data)}

    def file_words(self, blob: str, data: bytes, name: str = "", content_type: str = "", read=filetext.text_of):
        """What ``read`` (``filetext.text_of``, or ``blocks_of``) makes of the kept file ``blob``. When the document converter
        was asked for it and gave nothing, that is noted on the file: ``unread``, ``{why, at, until, words}``, ``words`` whether
        Nova read it some other way (an .xlsx). Its records then say so (:meth:`unread`), and after a timeout no process sends
        it to the converter again before ``until``. A reading that succeeds takes the note off."""
        to = filetext.converted_to(name, content_type)
        if not to:
            return read(data, name, content_type)
        note, now = (self.db.file_meta(blob) or {}).get("unread") or {}, clock.instant()
        left = (datetime.fromisoformat(note["until"]) - now).total_seconds() if note.get("until") else 0
        if left > 0:                  # it is not sent, whichever process found that out: what is known of it stands
            convert.hold(blob, to, left, note["why"])
            return read(data, name, content_type)
        convert.forget(blob)          # nothing keeps it from being sent, or someone asked for it to be tried again
        got = read(data, name, content_type)
        why = convert.failed(blob, to)
        if why == "timeout" or (why and not got):
            until = (now + timedelta(seconds=convert.STALLED_FOR)).isoformat() if why == "timeout" else ""
            self.db.note_unread(blob, {"why": why, "at": utcnow(), "until": until, "words": bool(got)})
        elif note:
            self.db.note_unread(blob, None)
        return got

    def unread(self, att: dict) -> dict | None:
        """The note on an attachment whose words could not be read the last time they were asked for (:meth:`file_words`), so
        neither a search nor an agent has them; None when they were, or were never asked for."""
        if not filetext.converted_to(str(att.get("name") or ""), str(att.get("contentType") or "")):
            return None
        note = (self.db.file_meta(str(att.get("blob") or "")) or {}).get("unread")
        return note if note and not note.get("words") else None

    def read_again(self, member: dict, ref: str, blob: str) -> bool:
        """Read a file's words now, whatever became of them before, for a member who may read it: whether they were read."""
        data, meta = self.read_file(member, ref, blob)
        self.db.note_unread(blob, None)
        got = self.file_words(blob, data, meta["name"], meta["contentType"])
        for row in self.db.source_docs.find({"blob": blob}):   # the index of an agent's sources reads it again too
            self.db.source_docs.replace({**row, "at": ""})
        return bool(got)

    def _reads_file_in(self, member: dict, ref: str, blob: str, *, but_model: bool = False) -> bool:
        """Whether the member may read the file through the record ``ref``: they read that record's class, and some
        version of it, as a subject's directive lets them see it, names the file (``read_file``'s rule). ``but_model``:
        leaving aside that their model is off the premises (:meth:`kept_from_files`), to ask whether that alone keeps the
        file from them."""
        rtype, _, rid = ref.partition("/")
        dc = self.class_or_none(rtype)
        if not rid or dc is None or not self.listed(member, "view", ref) \
                or (not but_model and self.kept_from_files(member)) or self.reach(member).keeps_from(ref):
            return False
        cur = self.records.read(rtype, rid)
        if cur is None:
            return False
        masked = self.restrictions.mask(member, cur)
        rt = self.as_held(self.record_type_for_reading(rtype), cur)
        lc = (rt.lifecycle if rt else None) or {}
        in_force = lc.get("in_use") if self._in_force_for(member, cur) else None  # a revised record: its released files only
        for v in self.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)], fields=["data"]):
            if in_force and schema.first(v["data"], lc["path"]) != in_force:
                continue
            seen = self.restrictions.apply(member, v["data"]) if masked else v["data"]
            if any(a["blob"] == blob for a in _files_in(seen)):
                return True
        return False

    def _file_not_there(self, member: dict | None, meta: dict) -> bool:
        """Whether a file (its ``file_meta``) is one that never was for ``member``: they did not add it, and a limit keeps from them every record
        that has it (``visibility.not_there``). Its hash, named in a new record, is answered as that of no file."""
        held, reach = meta.get("records") or [], self.reach(member)
        return bool(held) and reach.limited_somewhere() and (member or {}).get("id") not in (meta.get("adders") or [meta.get("added_by")]) \
            and all(visibility.not_there(reach, r) for r in held)

    def _file_words(self, rt, data: dict) -> dict:
        """The words of each file a write names in an attachment field a text field is filled from (``from_file``),
        by the text field's path: ``{path: (blob, words)}``. Read before the write's transaction (a file is kept
        outside any); a file with no words here (a picture, a scan) is left out."""
        out = {}
        for f in rt.fields:
            src = rt.field(f["from_file"]) if f.get("from_file") else None
            att = schema.first(data, src["path"]) if src else None
            if not (isinstance(att, dict) and _SHA256.fullmatch(str(att.get("blob") or ""))):
                continue
            got = self.db.get_file(att["blob"])
            words = self.file_words(att["blob"], got[0], att.get("name") or "", att.get("contentType") or got[1].get(
                "contentType") or "") if got else None
            if words:
                out[f["path"]] = (att["blob"], words[:f["max_length"]] if f.get("max_length") else words)
        return out

    def _fill_from_files(self, rt, before: dict | None, after: dict, words: dict) -> dict:
        """A text field filled from a file (``from_file``) takes the words of a file the write newly names, unless
        the same write gives that field itself (what a person typed is kept)."""
        for f in rt.fields:
            got = words.get(f["path"])
            if not got:
                continue
            src = rt.field(f["from_file"])
            was = (schema.first(before or {}, src["path"]) or {})
            if isinstance(was, dict) and was.get("blob") == got[0]:
                continue  # the same file as before: its words were taken then, or replaced by someone since
            if schema.first(after, f["path"]) not in (None, "") and \
                    schema.first(after, f["path"]) != schema.first(before or {}, f["path"]):
                continue
            after = schema.put(after, f["path"], got[1])
        return after

    def _check_files_named(self, member: dict, rec: dict, before: dict | None, vouched=()) -> list[str]:
        """A record names a file only for a writer who could already get at it: the record named it before, they
        added those bytes themselves, or they may read it in a record that names it. Files are read through the
        records that name them (``read_file``), so without this, naming any file's hash in a record of one's own
        would be the way to read it, whatever its data class and whatever a directive keeps from the writer.
        A workflow's step (an automation) carries files from record to record as the workflow says. ``vouched``:
        files the hub itself put there for this writer (an office session's working copy). Returns the files the
        record newly names."""
        had = {a["blob"] for a in _files_in(before or {})}
        new = list(dict.fromkeys(a["blob"] for a in _files_in(rec) if a["blob"] not in had))
        if member.get("kind") == "automation":
            return new
        for blob in new:
            if blob in vouched:
                continue
            meta = self.db.file_meta(blob) or {}
            if member.get("id") in (meta.get("adders") or [meta.get("added_by")]):
                continue
            if any(self._reads_file_in(member, r, blob) for r in (meta.get("records") or [])[:200]):
                continue
            self.db.surviving(lambda blob=blob: self.track.append(
                member, "access.denied", f"file:{blob}", data={"what": "attach a file they may not read"}))
            raise Denied(f"{member['name']} may not attach the file {blob[:12]}…: add the file first, or attach "
                         f"one from a record you read")
        return new

    def views_of(self, member: dict, ref: str, limit: int = 200) -> list[dict]:
        """Who saw a record, newest first. A policy owner (the privacy officer) reads it."""
        self.require(member, "policy_owner", "organization:main", "see who viewed a record")
        return [{k: r[k] for k in ("actor", "actor_kind", "at", "data")}
                for r in self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": "record.viewed"}, sort=[("seq", DESC)],
                                             limit=limit)]

    ACCESS_ACTIONS = ("record.viewed", "records.exported", "record.created", "record.updated", "record.transitioned",
                      "record.linked", "record.unlinked", "record.signed")
    LISTED = "records.listed"  # a list or search that showed the record among others: found by data.refs

    def access_report(self, member: dict, subject: str) -> list[dict]:
        """Everyone (people, agents, services) who saw or changed anything in a subject's file, oldest first: what
        a custodian gives a person who asks who looked at their information. A policy owner (the privacy officer)
        runs it, across every data class: it names records and who touched them, not what they say. A record that a limit keeps
        from them is not in it (being a policy owner opens nothing: ``nova/limits.py``)."""
        self.require(member, "policy_owner", "organization:main", "report who accessed a file")
        if "/" not in (subject or ""):
            raise Invalid("name the subject as Type/id")
        refs = {subject} | {f"{r['resourceType']}/{r['id']}" for r in self.records.search(subject=subject, limit=None, aside=True)}
        # and every record that was ever about the subject, even if it is about someone else now
        refs |= {f"{r['type']}/{r['id']}" for r in self.db.record_versions.find({"refs": subject},
                                                                                fields=["type", "id"])}
        reach = self.reach(member)

        def gone(some) -> set:   # what a limit keeps from this policy owner too is as one that never was
            return {r for r in some if visibility.not_there(reach, r)} if reach.limited_somewhere() else set()

        def ends(r) -> set:   # of a link: the record at its other end
            return {x for k in ("to", "from") if isinstance(x := (r.get("data") or {}).get(k), str) and "/" in x}
        refs -= gone(refs)
        with self.kind_changes_kept():  # one look at the kind changes for every record of the file
            ordered = sorted({x for r in refs for x in self.refs_of(r)})
        rows = self.db.events.find({"$or": [{"subject": {"$in": ordered}, "action": {"$in": list(self.ACCESS_ACTIONS)}},
                                            {"action": self.LISTED, "data.refs": {"$in": ordered}}]},
                                   sort=[("seq", ASC)], fields=["seq", "at", "actor", "actor_kind", "action", "subject",
                                                                "data.how", "data.format", "data.refs", "data.search", "data.to", "data.from"])
        shut = gone({x for r in rows for x in ends(r)})
        rows = [r for r in rows if not ends(r) & shut]
        names = {m["id"]: m["name"] for m in self.db.members.find({}, fields=["id", "name"])}
        self.track.append(member, "access.reported", subject, data={"events": len(rows)})

        def record_of(r):
            if r["action"] != self.LISTED:
                return r["subject"]
            shown = [x for x in (r.get("data") or {}).get("refs", []) if x in refs]
            return subject if subject in shown else (shown[0] if shown else r["subject"])

        def how_of(r):
            d = r.get("data") or {}
            if r["action"] == self.LISTED:
                return f"in a list ({d.get('how', 'list')}" + (f", search {d['search']!r}" if d.get("search") else "") + ")"
            return _how(d)
        return [{"seq": r["seq"], "at": r["at"], "who": r["actor"], "name": names.get(r["actor"], r["actor"]),
                 "kind": r["actor_kind"], "action": r["action"].split(".", 1)[1], "record": record_of(r),
                 "how": how_of(r)} for r in rows]

    def record_history(self, member: dict, ref: str) -> list[dict]:
        rtype, rid = ref.split("/", 1)
        self.require_listed(member, "view", ref, f"read {self.records_words(rtype)}")
        self.require_reach(member, ref)
        self.note_view(member, ref, how="history")
        rows = self.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)])
        # a reader with no part in a revision is shown the revision in force, never the draft: the versions written
        # since are not theirs (the rule of ``read_record`` and ``face_of``)
        cut = self._told_through(member, f"{rtype}/{rid}") if rows else None
        if cut:
            rows = [r for r in rows if r["version"] <= cut[0]]
        with self.db.reads_once(), self.definitions_read_once():  # each version is read through the same definitions and lists: once, not for each
            rt = self.record_type_for_reading(rtype)
            reach = self.reach(member)  # one for the lot, and the type's hidden fields: the same in each version
            hidden = visibility.hidden_fields(self, member, rt) + visibility.from_files(self, member, rt)
            seen = [visibility.redact(self, member, r["data"], reach=reach, hidden=hidden) for r in rows]
            told = Elsewhere(self, member, ref, reach)  # a write by work on a record they may not open (its package) says not which
            whole = [bool((visibility.withheld(d) or {}).get("whole")) for d in seen]   # then its note is not told either
            return [told.version({**{k: v for k, v in r.items() if k not in ("_id", "refs")}, "data": d,
                                  **({"comment": None, "comment_links": None} if w else {})}) for r, d, w in zip(rows, seen, whole)]

    def named_refs(self, ref: str | None, name: str) -> list[str]:
        """The records a record names in one of its reference fields (``name``: the field, or the list it sits in,
        as a request's ``items``), in order, each once."""
        if not ref or "/" not in ref:
            return []
        rtype, rid = ref.split("/", 1)
        rt, rec = self.record_type_for_reading(rtype), self.records.read(rtype, rid)
        if not rt or not rec:
            return []
        out: list[str] = []
        for f in rt.references:
            if f["name"] == name or f["path"].split(".")[0] == name:
                out += [r for r in (schema.ref_of(v) for v in schema.get(rec, f["path"])) if r and r not in out]
        return out

    def not_by_refusal(self, names, member: dict, ref: str | None, rec: dict | None = None, *,
                       before: int | None = None, you: bool = False) -> str | None:
        """Why a ``not_by`` keeps ``member`` off work on the record ``ref`` (a step's on its run's record, or a
        signature's), in words, or None. Names it judges: ``record.editors`` (whoever wrote the record as it stands;
        with ``before``, in the versions before that one), ``record.<field>.editors`` (whoever wrote a record that
        reference field names, as it stands) and ``record.<field>`` (whoever that member field names, one or a list).
        ``rec``: the record as the work finds it (read when not given). Any other name (``run``, a step's) is the
        engine's. A ``record.<field>`` the type has no member field for keeps everyone off: it fails closed.
        ``you``: said to the member, what they did first ("you reported it: whoever reported it does not also do
        this"); a member field is named in words, as its label reads (``schema.member_whoever``)."""
        if not ref or self.guards_give_way(member):
            return None
        who = member.get("id")
        for name in names or []:
            if name == "record.editors":
                if who in self.revision_authors(ref, before=before):
                    return (("you wrote or changed it: " if you else "")
                            + "whoever wrote or changed this record does not also approve it")
                held = self.package_types().get(ref.split("/", 1)[0])  # a package: and whoever wrote what it holds
                if held and who in self.package_writers(ref, since=self._released_at(ref, held.package["signed"])):
                    return (("you wrote or changed something in it: " if you else "")
                            + "whoever wrote or changed what this package holds does not also approve it")
            elif m := wfmod.NAMED_EDITORS.fullmatch(name):
                wrote = [r for r in self.named_refs(ref, m.group(1))
                         if who in self.revision_authors(r) or self._wrote_in_package(r, who)]
                if wrote:
                    title = self.title(self.records.read(*wrote[0].split('/', 1)))
                    return ((f"you wrote or changed {title}: " if you else "")
                            + f"whoever wrote or changed {title} (in its {m.group(1).replace('_', ' ')}) does not "
                              f"also do this")
            elif m := wfmod.NAMED_MEMBERS.fullmatch(name):
                rt = self.record_type(ref.split("/", 1)[0])
                f = rt.field(m.group(1)) if rt else None
                if not f or f["type"] != "member":
                    return (f"it is kept from whoever {name} names, and {schema.a_an(schema.mid_sentence(rt.label) if rt else 'record')} has "
                            f"no such member field: nobody does it until that is mended")
                rec = rec if rec is not None else (self.records.read(*ref.split("/", 1)) or {})
                named = [v for got in schema.get(rec, f["path"]) for v in (got if isinstance(got, list) else [got])]
                if who in {str(v).removeprefix("member:") for v in named if v}:
                    return ((f"{schema.member_fact(f)}: " if you else "")
                            + f"{schema.member_whoever(f)} does not also do this")
        return None

    def _wrote_in_package(self, ref: str, who: str) -> bool:
        """Whether ``who`` wrote or changed something a package holds, since its last release signature, when ``ref`` is a
        package (a record that governs others): a name like ``record.package.editors`` keeps off the work whoever wrote the
        package's documents, as a package's own approval does. False for any other record."""
        held = self.package_types().get(ref.split("/", 1)[0])
        return bool(held and who in self.package_writers(ref, since=self._released_at(ref, held.package["signed"])))

    def _released_at(self, ref: str, meaning: str | None) -> dict | None:
        """The latest signature of ``ref`` with ``meaning`` that a person gave, a hand one (``sign_record``: its type
        checked who may give it) or a decision at a gate or a hold (its subject is the work, the record is in
        ``data.signed``): ``{seq, at, run, manifest}`` (None: none was). The point a package's writers are counted from,
        as a two-person rule over what it holds asks. An agent's decision is no signature."""
        if not meaning:
            return None
        named = self.refs_of(ref)
        for e in self.db.events.find({"$or": [{"action": "record.signed", "subject": {"$in": named}},
                                              {"action": {"$in": ["gate.decided", "hold.decided"]},
                                               "data.signed.record": {"$in": named}}],
                                      "data.signed.meaning": meaning}, sort=[("seq", DESC)]):
            if e.get("signature"):
                sg = e["data"]["signed"]
                return {"seq": e["seq"], "at": e["at"], "run": e.get("run_id") if e["action"] != "record.signed" else None,
                        "manifest": sg.get("manifest")}
        return None

    def _signed_at(self, ref: str, meaning: str | None) -> str | None:
        """When ``_released_at`` says ``ref`` was last signed with ``meaning`` (None: it was not)."""
        got = self._released_at(ref, meaning)
        return got["at"] if got else None

    @staticmethod
    def workflow_only_keys(rt) -> set[str]:
        """The top-level keys of the fields only a workflow writes (``by: "workflow"``: a dates, a number, who a package's
        approval was given to): changing them is bookkeeping, not writing the record, so it makes no one its author."""
        return {f["path"] for f in (rt.fields if rt else []) if f.get("by") == "workflow" and "." not in f["path"]}

    def revision_authors(self, ref: str, before: int | None = None) -> set[str]:
        """Who wrote what the record says now: whoever created it or changed a field other than its lifecycle state,
        since it was last in its lifecycle's ``in_use`` state (the approved revision others reviewed). Moving a
        record through its lifecycle does not make someone its author. With ``before``, the versions before that one
        (a move that is a step's work is judged on the record it found, not on the fields its own write fills)."""
        rtype, rid = ref.split("/", 1)
        rt = self.record_type(rtype)
        lc = rt.lifecycle if rt else None
        rows = self.db.record_versions.find({"type": rtype, "id": rid,
                                             **({"version": {"$lt": before}} if before else {})},
                                            sort=[("version", ASC)])
        authors: set[str] = set()
        prev = None
        bookkeeping = self.workflow_only_keys(rt)
        for r in rows:
            d = r["data"]
            state = schema.first(d, lc["path"]) if lc else None
            if lc and lc.get("in_use") and state == lc["in_use"] and r is not rows[-1]:
                authors, prev = set(), d  # an approved revision: later edits start a new one
                continue
            strip = (lambda x: {k: v for k, v in x.items() if not (lc and k == lc["path"].split(".")[0])
                                and k not in ("meta", "revision") and k not in bookkeeping})
            if prev is None or strip(d) != strip(prev):
                authors.update(self.writers_of(r))  # a version several people wrote together names them; a run's, whoever started it
            prev = d
        return authors

    def obsolete_state(self, rt, rec: dict) -> bool:
        """Whether the record is in a state its lifecycle says is out of use (``lifecycle.obsolete``: superseded)."""
        lc = (rt.lifecycle if rt else None) or {}
        return bool(lc.get("obsolete")) and schema.first(rec, lc["path"]) in lc["obsolete"]["states"]

    def obsolete_words(self, member: dict, rt, rec: dict) -> dict | None:
        """What a page says of a record that is out of use: ``label`` (its state's words, "Superseded"), ``on`` (" on
        2026-12-10", or empty) and, when it says what replaced it and the member may read that, ``by`` (its reference)
        and ``by_title`` (its key and title). None for a record in use."""
        if not self.obsolete_state(rt, rec):
            return None
        says = rt.lifecycle["obsolete"]
        st = schema.first(rec, rt.lifecycle["path"])
        day = schema.first(rec, rt.field(says["on"])["path"]) if says["on"] and rt.field(says["on"]) else None
        out = {"label": rt.state_label(st), "on": f" on {str(day)[:10]}" if day else "", "by": "", "by_title": ""}
        got = schema.ref_of(schema.first(rec, rt.field(says["by"])["path"])) if says["by"] and rt.field(says["by"]) else None
        if got:
            try:
                other = self.read_record(member, got)
            except (Denied, NotFound):
                other = None
            if other:
                out["by"], out["by_title"] = got, self.labelled(other, short=True)
        return out

    def mark_obsolete(self, ref: str, data: bytes, meta: dict) -> tuple[bytes, dict]:
        """A file of a record that is out of use (``obsolete_state``), as it is downloaded: its name says OBSOLETE, and a
        PDF that can be stamped carries the word on every page (``filetext.stamp_pdf``). A record in use is untouched."""
        rtype, _, rid = ref.partition("/")
        rt = self.record_type_for_reading(rtype)
        rec = self.records.read(rtype, rid) if rt and rt.lifecycle else None
        if not rec or not self.obsolete_state(self.type_for(rt, rec), rec):
            return data, meta
        name = meta.get("name") or "file"
        if not name.upper().startswith("OBSOLETE"):
            name = f"OBSOLETE - {name}"
        if meta.get("contentType") == "application/pdf":
            data = filetext.stamp_pdf(data, "OBSOLETE") or data
        return data, {**meta, "name": name, "size": len(data)}

    def revisions(self, member: dict, ref: str) -> list[dict]:
        """The revisions of a record whose type numbers them (``version``) and has a state in use (``in_use``): a
        document's, a template's. Newest first, each ``{number, state, version, at, data}``.

        A released revision is one stretch of the record's history in the in-use state, read as its last version there
        (what was in force, whatever was written on the way in); ``version`` is the record version the stretch began
        with, which names the revision for good (a later write to it changes no address), and ``at`` when. Its ``state`` is ``in_force`` (the latest, unless the record has since left use) or
        ``superseded``. A revision being written is ``draft`` (no ``version``), listed only for a member who is shown
        it (``sees_draft``). ``data`` is the version as the member may see it. Empty for a record never released."""
        rtype, _, rid = ref.partition("/")
        rt = self.record_type(rtype)
        lc = rt.lifecycle if rt else None
        if not rid or not lc or not lc.get("in_use") or not rt.version:
            return []
        self.read_record(member, ref, stored=True)  # refused as the record itself is
        raw = self.records.read(rtype, rid)
        rt = self.as_held(rt, raw)
        lc = rt.lifecycle
        if not lc.get("in_use"):
            return []
        path, live = lc["path"], lc["in_use"]
        spans: list[dict] = []
        within = drafted = False
        for row in self.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", ASC)]):
            state = schema.first(row["data"], path)
            if state != live:
                within, drafted = False, drafted or state == lc["initial"]
                continue
            if within:
                spans[-1]["last"] = row
            else:
                spans.append({"at": row["at"], "first": row["version"], "last": row})
            within, drafted = True, False
        # A record that left use and came back saying the same, under the same number (proposed for withdrawal and
        # kept), is the same revision. One released again with another file or text under that number (sent back and
        # corrected) is listed beside it: what was in force stays readable.
        said = [f["path"] for f in rt.fields if f["type"] in ("markdown", "attachment")]
        content = lambda span: [schema.get(span["last"]["data"], schema.locate(span["last"]["data"], p, None))
                                for p in said]
        number = lambda span: schema.first(span["last"]["data"], rt.version)
        released: list[dict] = []
        for span in spans:
            if released and number(released[-1]) == number(span) and content(released[-1]) == content(span):
                released[-1]["last"] = span["last"]
            else:
                released.append(span)
        if not released:
            return []
        state = schema.first(raw, path)
        # else it has left use, or was taken out of it and is being written again: nothing is in force
        current = state == live or state in lc.get("revising", []) and not self.out_of_use(rt, [rid])
        out = []
        for i, span in enumerate(reversed(released)):
            data = self.redact(member, span["last"]["data"])
            if (visibility.withheld(data) or {}).get("whole"):
                continue
            out.append({"number": schema.first(data, rt.version), "version": span["first"], "at": span["at"],
                        "state": "in_force" if current and i == 0 else "superseded", "data": data})
        under_review = state in ((lc.get("comment_by") or {}).get("states") or [])  # sent back, no draft written since
        if (drafted or under_review) and state != live and (current or state in lc.get("revising", [])) and self.sees_draft(member, ref):
            data = self.redact(member, raw)
            n = schema.first(data, rt.version)
            if drafted and out and n == out[0]["number"]:
                n = None  # a type that numbers a revision only as it is released (a template)
            out.insert(0, {"number": n, "version": None, "at": None, "state": "draft", "data": data})
        return out

    def in_use_version(self, member: dict, ref: str) -> dict | None:
        """While a record is being revised, the last version of it in its lifecycle's ``in_use`` state (the approved
        document staff keep working from). None when the record is in that state now, or never was, or says just
        what that version said (moved on from it with nothing changed, as a requirement verified after approval). What
        only a workflow writes (``by = "workflow"``: the verification a requirement stands by, the change that holds
        it) is the workflow's note on the record, not what was approved, so it is not compared."""
        rec = self.read_record(member, ref, stored=True)
        rt = self.as_held(self.record_type_for_reading(ref.split("/", 1)[0]), rec)
        lc = rt.lifecycle if rt else None
        if not lc or not lc.get("in_use"):
            return None
        if schema.first(rec, lc["path"]) not in lc.get("revising", []) or self.out_of_use(rt, [rec["id"]]):
            return None  # in use now, or withdrawn (obsolete): nothing older is to be followed
        said = self._said_fn(rt)
        for v in self.record_history(member, ref):
            if schema.first(v["data"], lc["path"]) == lc["in_use"]:
                if said(v["data"]) == said(rec):
                    return None
                from . import keep  # an agent is given the version in use framed, as it is given the record
                return keep.framed_history(self, member, ref, [v])[0]
        return None

    def _said_fn(self, rt):
        """What a record's version says for ``in_use_version``: its digest without what only a workflow writes, except
        the number it numbers its revisions by (a revision opened with nothing written yet is still a new revision)."""
        noted = [f["path"] for f in rt.fields if f.get("by") == "workflow" and "*" not in f["path"]
                 and f["path"] != rt.version]

        def said(d: dict) -> str:
            for p in noted:
                d = schema.put(d, p, None)
            return self._own_digest(d)
        return said

    def _in_force_row(self, rt, rec: dict) -> dict | None:
        """The last version row of a record being revised that was in its lifecycle's ``in_use`` state and says
        something other than the record does (``in_use_version``'s rule, read straight from the store): what everyone
        who reads rather than writes it is shown while it is revised. None when it is not being revised."""
        return self.in_force_rows([rec if rec.get("resourceType") else {**rec, "resourceType": rt.id}]).get(
            f"{rec.get('resourceType') or rt.id}/{rec['id']}")

    def in_force_rows(self, rows: list[dict]) -> dict[str, dict]:
        """``{Type/id: the version row in force}`` for each of these records that is being revised while a version of
        it is in use, found with one query for each type (a board or list of many records asks once, not once for each
        record): the rule of ``_in_force_row``."""
        by_type: dict[tuple, list[dict]] = {}
        types: dict[tuple, schema.RecordType] = {}
        for rec in rows:
            rt = self.as_held(self.record_type_for_reading(rec.get("resourceType") or ""), rec)
            lc = rt.lifecycle if rt else None
            if lc and lc.get("in_use") and schema.first(rec, lc["path"]) in lc.get("revising", []):
                key = (rt.id, rt.states_by)
                by_type.setdefault(key, []).append(rec)
                types[key] = rt
        out: dict[str, dict] = {}
        for key, recs in by_type.items():
            rt, lc, tid = types[key], types[key].lifecycle, key[0]
            withdrawn = self.out_of_use(rt, [r["id"] for r in recs])
            recs = [r for r in recs if r["id"] not in withdrawn]
            latest: dict[str, dict] = {}
            for i in range(0, len(recs), 500):
                for v in self.db.record_versions.find(
                        {"type": tid, "id": {"$in": [r["id"] for r in recs[i:i + 500]]}, f"data.{lc['path']}": lc["in_use"]},
                        sort=[("version", DESC)]):
                    latest.setdefault(v["id"], v)  # the newest first
            said = self._said_fn(rt)
            for rec in recs:
                row = latest.get(rec["id"])
                if row and said(row["data"]) != said(rec):
                    out[f"{tid}/{rec['id']}"] = row
        return out

    def out_of_use(self, rt, rids: list[str]) -> set[str]:
        """Which of these records of the type, being written again, were taken out of use and have not been in use since (a template that
        was withdrawn, then pulled back), by id: none of their versions is in force, so nobody works from the one they had."""
        left = rt.left_use()
        if not left:
            return set()
        path, out = f"data.{rt.lifecycle['path']}", {}
        for i in range(0, len(rids), 500):
            for v in self.db.record_versions.find({"type": rt.id, "id": {"$in": rids[i:i + 500]}, path: {"$in": [rt.lifecycle["in_use"], *left]}},
                                                  sort=[("version", DESC)]):
                out.setdefault(v["id"], schema.first(v["data"], rt.lifecycle["path"]) in left)   # the newest first
        return {rid for rid, gone in out.items() if gone}

    def in_force_states(self, rows: list[dict]) -> dict[str, str]:
        """``{Type/id: the in_use state}`` for each of these records that is being revised while a version of it is in
        use (a released document with a draft revision): views count it where it is in use, as its page says it is."""
        held = self.in_force_rows(rows)
        by_ref = {f"{r.get('resourceType')}/{r.get('id')}": r for r in rows}
        return {ref: self.as_held(self.record_type_for_reading(ref.split("/", 1)[0]), by_ref.get(ref) or held[ref]["data"]).lifecycle["in_use"]
                for ref in held}

    def in_force_refs(self, rtype: str) -> dict[str, str]:
        """``{Type/id: the in_use state}`` for every record of the type (and its kinds) that is being revised while a
        version of it is in use: what a list's status filter reads in place of the draft's state. All of them, however
        many (their versions are read a few hundred at a time). Nothing for a type with no ``in_use`` state."""
        out: dict[str, str] = {}
        for tid in self.family(rtype):
            where = self._revising_where(self.record_type_for_reading(tid))
            if where is None:
                continue
            rows = self.db.records.find({"type": tid, **where}, fields=["data"])
            out.update(self.in_force_states([r["data"] for r in rows]))
        return out

    def _revising_where(self, rt) -> dict | None:
        """The query of the type's records that are in a state a revision passes through, by its own states and by those of each
        workflow its records carry that has its own; None when there is none."""
        if rt is None:
            return None
        by_path: dict[str, list] = {}
        for own in (rt, *self.states_by_workflow(rt)):
            lc = own.lifecycle
            if lc and lc.get("in_use") and lc.get("revising"):
                by_path.setdefault(lc["path"], []).extend(lc["revising"])
        if not by_path:
            return None
        ways = [{f"data.{path}": {"$in": list(dict.fromkeys(states))}} for path, states in by_path.items()]
        return ways[0] if len(ways) == 1 else {"$or": ways}

    def revising_refs(self, member: dict, rtype: str, held: dict[str, str] | None = None) -> list[str]:
        """The records of the type being revised whose draft this member is shown (``sees_draft``): what a list's
        "being revised" filter finds. ``held``: ``in_force_refs`` of the type, when the caller has it."""
        held = self.in_force_refs(rtype) if held is None else held
        kinds = {ref.split("/", 1)[0] for ref in held}
        every = {t for t in kinds if member.get("kind") == "automation" or self.may_everywhere(member, "edit", t)}
        some = [ref for ref in held if (t := ref.split("/", 1)[0]) not in every and self.may_write(member, t)]   # (in one space, and not in another)
        writes = self.those(member, "edit", list(self.records.read_many(some).values())) if some else ()
        return [ref for ref in sorted(held) if ref.split("/", 1)[0] in every or ref in writes or self.holds_work_on(member, ref)]

    def only_in_force_files(self, member: dict, rtype: str, rid: str) -> str | None:
        """While a record is revised, a member who has no part in the revision (``sees_draft``: they neither write the
        record nor have work on it) is given the files of the version in use, not the draft's: the in_use state whose
        versions' files they may read, or None (no such limit)."""
        rec = self.records.read(rtype, rid)
        rt = self.as_held(self.record_type_for_reading(rtype), rec)
        lc = rt.lifecycle if rt else None
        if not lc or not lc.get("in_use") or member.get("kind") == "automation":
            return None
        return lc["in_use"] if rec and self._in_force_for(member, rec) else None

    def hand_links(self, member: dict, ref: str) -> dict[str, list[str]]:
        """The links made by hand from this record to those the member may open, by rel: {rel: [Type/id]}. What it leaves out is what
        ``linked`` does, from the other end."""
        out, reach = {}, self.reach(member)
        for r in self.db.links.find({"from_ref": ref, "hand": True}, sort=[("rel", ASC), ("to_ref", ASC)]):
            rt = self.record_type(r["to_ref"].split("/")[0])
            if rt and self.may(member, "view", r["to_ref"], reach=reach):
                out.setdefault(r["rel"], []).append(r["to_ref"])
        return out

    def link(self, member: dict, ref: str, rel: str, to: str, *, cause: int | None = None,
             run_id: str | None = None) -> dict:
        """A person links a record to another, by a link its type allows (``[[link]]``): one that is not made by
        filling in a field. Whoever may write the record may link it, to a record they may read, while it is not
        locked; a link it allows once replaces none (unlink the one there first)."""
        return self._hand_link(member, ref, rel, to, True, cause, run_id)

    def unlink(self, member: dict, ref: str, rel: str, to: str, *, cause: int | None = None,
               run_id: str | None = None) -> dict:
        return self._hand_link(member, ref, rel, to, False, cause, run_id)

    def _hand_link(self, member, ref, rel, to, make, cause, run_id) -> dict:
        rtype, rid = ref.split("/", 1)
        rt = self._type(rtype)
        if member.get("kind") != "automation" and not is_view_type(rt):   # (a view's own answer: ``_check_view_write``)
            self.require_writer(member, ref, f"link {self.records_words(rtype)}", run_id=run_id)
        # both ends are in the member's reach, and one that is missing is refused as one out of reach is: a link
        # or an unlink must not tell which records exist (nor what is linked to them)
        rec = self.reached_record(member, ref, f"{'link' if make else 'unlink'} this {self._label_of(rtype)}")
        if rec is not None and self.reach(member).change_kept_from(rec):
            self._refuse_change(member, ref, f"{'link' if make else 'unlink'} this {self._label_of(rtype)}")
        self._check_view_write(member, rt, rec, rec)
        x = rt.link(rel)
        if not x:
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} has no link {rel!r}"
                          + (f" (its links: {', '.join(y['rel'] for y in rt.allowed_links())})" if rt.allowed_links() else ""))
        if x.get("field"):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))}'s {x['label'].lower()} is a field: fill it in on the record instead")
        if not schema.REF_TEXT.fullmatch(to or ""):
            raise Invalid("link to a record (Type/id)")
        ttype, tid = to.split("/", 1)
        trt = self.record_type(ttype)
        if not trt or ("*" not in x["to"] and ttype not in self.concrete(x["to"])):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))}'s {x['label'].lower()} is {schema.a_an(' or '.join(self._labels(x['to'])))}, "
                          f"not {schema.a_an(schema.mid_sentence(trt.label) if trt else ttype)}")
        self.reached_record(member, to, f"{'link to' if make else 'unlink from'} this {self._label_of(ttype)}")
        with self.db:
            rec = self.records.read(rtype, rid)
            if not rec:
                raise NotFound(f"there is no {ref}")
            if make:
                self.require_listed(member, "view", to, f"read {ttype} records") \
                    if member.get("kind") != "automation" else None
                target = self.records.read(ttype, tid)
                if not target:
                    raise NotFound(f"there is no {to}")
                if to == ref:
                    raise Invalid("a record is not linked to itself")
                self.refuse_deleted(target, "linked to")
                self._link_target_problem(rt, rec, x, trt, target, to)
            self.refuse_deleted(rec, "linked")
            self._link_frozen(rt, rec, member, run_id)
            key = f"{ref}|{rel}|{to}"
            there = self.db.links.find_one({"_id": key})
            if make:
                if there:
                    return {"ref": ref, "rel": rel, "to": to, "changed": False}
                if not x["many"] and self.db.links.count({"from_ref": ref, "rel": rel}):
                    raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} has one {x['label'].lower()}: unlink the one it has first")
                self.db.links.insert({"_id": key, "from_ref": ref, "rel": rel, "to_ref": to, "hand": True})
            else:
                if not there or not there.get("hand"):
                    raise NotFound(f"{ref} is not linked to {to} as {x['label'].lower()}")
                self.db.links.delete({"_id": key})
            self._note_link(member, rt, "record.linked" if make else "record.unlinked", ref, rel, to, cause, run_id)
        return {"ref": ref, "rel": rel, "to": to, "changed": True}

    def _note_link(self, member: dict, rt, action: str, ref: str, rel: str, to: str, cause: int | None, run_id: str | None = None) -> None:
        first = self.track.append(member, action, ref, cause=cause, run_id=run_id, data={"rel": rel, "to": to})
        # and on the record it points at, which shows the link too (its backlink): the same change, its other end
        x = rt.link(rel) or {}
        self.track.append(member, action, to, cause=first, run_id=run_id,
                          data={"rel": rel, "from": ref, "back": x.get("back") or x.get("label") or rel})

    def _link_frozen(self, rt, rec: dict, member: dict, run_id: str | None) -> None:
        """A record that is sealed (final) or locked is not linked or unlinked (a workflow's own run may, while locked).
        Raises ``Invalid`` in words."""
        st = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
        if schema.sealed(rt, st):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(st))} is final: nothing links "
                          f"or unlinks it")
        if rt.lifecycle and st in rt.lifecycle.get("locked", []) and not self._by_workflow(member, run_id):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(st))} is not linked or unlinked")

    def may_unlink(self, member: dict, ref: str, rec: dict | None = None) -> bool:
        """Whether an unlink from the record ``ref`` would be allowed now, for a page that offers it only then: the
        member may write the type and the record is neither final nor locked (``_hand_link`` refuses the rest in words).
        ``rec``: the record as it is stored, when the caller has read it."""
        rtype, _, rid = ref.partition("/")
        rt = self.record_type(rtype)
        rec = (rec or self.records.read(rtype, rid)) if rt is not None else None
        if not rec or not self.may(member, "edit", rec):
            return False
        try:
            self._link_frozen(rt, rec, member, None)
        except Invalid:
            return False
        return True

    def _link_target_problem(self, rt, rec: dict, x: dict, trt, target: dict, to: str) -> None:
        """A hand link may refuse a record in some states (``refuse_states``) and, when it says ``same_owner``, one
        that is not the same owner's as this record (a referral's results are its patient's). Raises ``Invalid`` in words."""
        label = x["label"].lower()
        st = schema.first(target, trt.lifecycle["path"]) if trt.lifecycle else None
        if st is not None and st in (x.get("refuse_states") or []):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))}'s {label} is never linked to {schema.a_an(schema.mid_sentence(trt.label))} "
                          f"that is {schema.mid_sentence(trt.state_label(st))}: {self.title(target)} is")
        owner = self.owner_of(rec) if x.get("same_owner") else None
        if owner and self.owner_of(target) != owner and not self.db.links.exists({"from_ref": to, "to_ref": owner}):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))}'s {label} is linked only to {schema.a_an(schema.mid_sentence(trt.label))} of "
                          f"the same {self._label_of(owner.split('/', 1)[0])}: {self.title(target)} is not")

    def _labels(self, types: list[str]) -> list[str]:
        return [(schema.mid_sentence(self.record_type(t).label) if self.record_type(t) else t) for t in types]

    def linked(self, member: dict, ref: str) -> list[dict]:
        """Records that point at this one, that the member may read and reach: (rel, ref). One out of their reach
        under scopes is not among them, nor counted; nor is one put aside. A space's views are the tabs of its page
        (``views_of_space``), not records linked to it. None, for a record that is itself out of their reach."""
        out, reach = [], self.reach(member)
        if reach.keeps_from(ref):
            return out
        rows = self.db.links.find({"to_ref": ref}, sort=[("from_ref", ASC), ("rel", ASC)])
        gone = self.gone_among(r["from_ref"] for r in rows)
        for r in rows:
            t = r["from_ref"].split("/")[0]
            rt = self.record_type(t)
            if t == self.view_type() and r["rel"] == "space":
                continue
            if rt and r["from_ref"] not in gone and self.may(member, "view", r["from_ref"], reach=reach):
                out.append({"rel": r["rel"], "ref": r["from_ref"], "hand": bool(r.get("hand"))})
        return out

    # ------------------------------------------------------------------ formatted text and trees of records
    def mention_ref(self, rt: schema.RecordType | None, target: str) -> str | None:
        """The record a ``[[target]]`` in a record of ``rt`` points at: ``Type/id`` as written (a type above the
        record's own finds it), the record of the same family (the types from the top of ``rt``'s chain down)
        titled ``target`` (case and accents aside; for a type under a core base that makes one tree of its types, the
        page of any kind under it: its own kind's first, else the oldest), else the record of any type that people name
        so: its key (DOC-7),
        its own number or its identifier (SOP-014; :meth:`find_key`). None when there is none: a link not yet made."""
        from .records import fold
        if target.startswith("work:"):
            return None
        if schema.REF_TEXT.fullmatch(target):
            return self.resolve_ref(target) if self.record_type(target.partition("/")[0]) else None
        key = fold(target).strip()
        kin = self._titled_family(rt) if rt is not None else []  # text outside a record (a draft): keys only
        if key and kin:
            own = self.family(self.root_of(rt))
            if rt is not None and schema.tree_base(rt):
                # a page of a tree by a base: its own kind's page first, else the oldest of the other kinds' pages
                for among in (own, [t for t in kin if t not in own]):
                    rows = self.db.titles.find({"type": {"$in": among}, "key": key}) if among else []
                    if rows:
                        return self._oldest([r["_id"] for r in self.there_among(rows)])
            else:
                rows = self.there_among(self.db.titles.find({"type": {"$in": kin}, "key": key}, sort=[("_id", 1)]))
                if rows:
                    return rows[0]["_id"]
        found = self.find_key(None, target.strip()) if key else None  # linked for everyone; shown to who may read it
        return (found or {}).get("ref")

    def _oldest(self, refs: list[str]) -> str:
        """The record of ``refs`` made first: its first version's time (to the second), then the place of its creation
        on the track; the ref only decides what neither does."""
        def made(ref):
            row = self.db.record_versions.get(f"{ref}@1")
            at = (row or {}).get("at") or ""
            return at, ref
        refs = sorted(refs)
        best = min(made(r)[0] for r in refs)
        tied = [r for r in refs if made(r)[0] == best]
        if len(tied) == 1:
            return tied[0]

        def placed(ref):
            ev = self.db.events.find_one({"subject": {"$in": self.refs_of(ref)}, "action": "record.created"},
                                         sort=[("seq", 1)])
            return ((ev or {}).get("seq") or 1 << 62, ref)
        return min(tied, key=placed)

    def _titled_family(self, rt: schema.RecordType, skip: str | None = None) -> list[str]:
        """The types whose titles a ``[[title]]`` in a record of ``rt`` is looked up among (its family, from the top
        of its chain; for a type under a core base that makes one tree of its types, every type under that base),
        each with its titles indexed."""
        base = schema.tree_base(rt)
        kin = self.family(base.id) if base is not None else self.family(self.root_of(rt))
        for t in kin:
            krt = rt if t == rt.id else self.record_type(t)
            if krt is not None:
                self._index_titles(krt, skip=skip)
        return kin

    def _index_titles(self, rt: schema.RecordType, skip: str | None = None) -> None:
        """Fill the title index, and the titles each record names, for a type whose records were written before it
        had one (once per type). ``skip``: the record being written now, which its own write indexes."""
        from .records import fold
        # indexed again once (.2): a choice in a title is said by its words now (Repair 2026, not repair 2026)
        if self.db.get_setting(f"titles.indexed.2.{rt.id}"):
            return
        self.db.set_setting(f"titles.indexed.2.{rt.id}", True)
        for r in self.records.search(rt.id, limit=None):
            ref = f"{rt.id}/{r['id']}"
            if ref == skip:
                continue
            self.db.titles.replace({"_id": ref, "type": rt.id, "key": fold(self.title_to_match(r)).strip()})
            for key in {fold(t).strip() for t in self.mention_targets(rt, r)
                        if not t.startswith("work:") and not schema.REF_TEXT.fullmatch(t)} - {""}:
                self.db.mention_names.replace({"_id": f"{ref}|{key}", "from_ref": ref, "type": rt.id, "key": key})

    def mention_links(self, rt: schema.RecordType, rec: dict) -> list[tuple[str, str]]:
        """("mentions", Type/id) for every ``[[...]]`` in the record's formatted text that names a record."""
        out = set()
        for target in self.mention_targets(rt, rec):
            ref = self.mention_ref(rt, target)
            if ref and ref != f"{rt.id}/{rec.get('id')}":
                out.add(("mentions", ref))
        return sorted(out)

    @staticmethod
    def mention_targets(rt: schema.RecordType, rec: dict) -> list[str]:
        return [t for f in rt.fields if f["type"] == "markdown" for v in schema.get(rec, f["path"])
                if isinstance(v, str) for t, _ in markup.mentions(v)]

    def parent_of(self, rt: schema.RecordType, rec: dict) -> str | None:
        return schema.ref_of(schema.first(rec, rt.parent)) if rt.parent else None

    def tree_types(self, rtype: str) -> list[str]:
        """The types that share a tree with this one: it, then each type whose parent may be one of this type and
        which this type may sit under (a document folder's documents and its templates). One tree, one navigator."""
        rt = self.record_type(rtype)
        if not rt or not rt.parent:
            return [rtype] if rt else []
        if rt.owner and rt.parent == rt.owner["path"]:  # the owners are the tree: the types of one family walk it as one
            kin = {rtype, *rt.ancestors} - {schema.ROOT} - set(schema.bases())
            return [rtype] + [tid for tid, other in sorted(self.record_types().items())
                              if tid != rtype and not other.abstract and other.owner and other.parent == other.owner["path"]
                              and kin & ({tid, *other.ancestors} - {schema.ROOT} - set(schema.bases()))]
        mine = rt.field(rt.parent)["target"]
        base = schema.tree_base(rt)  # under a core base that names a parent: every type under it has the one tree
        out = [rtype]
        for tid, other in sorted(self.record_types().items()):
            if tid == rtype or not other.parent or other.abstract:  # an abstract type holds no records
                continue
            if (base is not None and other.is_a(base.id)) or \
                    (any(other.is_a(m) for m in mine) and any(rt.is_a(t) for t in other.field(other.parent)["target"])):
                out.append(tid)
        return out

    def _rt_of(self, rec: dict):
        return self.record_type(rec.get("resourceType", ""))

    def ancestors(self, member: dict, ref: str) -> list[dict]:
        """The records above this one in its tree, top first, that the member may read (``resourceType`` says which
        type each is). A record in no tree of its own that another owns (a picture in a space) is under its owner."""
        t, _, rid = ref.partition("/")
        rt = self.record_type(t)
        out, seen = [], {ref}
        rec = self.records.read(t, rid) if rt and (rt.parent or rt.owner and not rt.part_of) else None
        while rec:
            rrt = self._rt_of(rec)
            up = self.parent_of(rrt, rec) if rrt else None
            if not up and rrt and rrt.owner:  # at the top of its owner (a folder at the top of its space): the owner
                up = schema.ref_of(schema.first(rec, rrt.owner["path"]))
            if not up or up in seen or len(out) > 50:
                break
            seen.add(up)
            rec = self.records.read(*up.split("/", 1))
            if rec and self.may_read(member, rec["resourceType"]):
                shown = self.face_of(member, rec)
                if not self.reachable([shown]):  # above one they may not reach: the way up ends there
                    break
                out.append(shown)
            elif rec is None or not self.may_read(member, up.split("/", 1)[0]):
                break
        return list(reversed(out)) if self.may_read(member, t) else []

    def children(self, member: dict, ref: str) -> list[dict]:
        """The records directly under this one in its tree, of any type in the tree that the member may read, in their order there
        (``in_order``: by title until somebody arranges them)."""
        t = ref.split("/", 1)[0]
        rt = self.record_type(t)
        if not rt or not rt.parent or not self.may_read(member, t):
            return []
        kids = []
        for kt in self.tree_types(t):
            krt = self.record_type(kt)
            if not self.may_read(member, kt):
                continue
            rel = krt.field(krt.parent)["rel"] or krt.parent
            kids += [self.records.read(*r["from_ref"].split("/", 1)) for r in self.db.links.find(
                {"to_ref": ref, "rel": rel, "from_ref": {"$regex": f"^{re.escape(kt)}/"}})]
        return self.in_order(self.reachable(self.redact_all(member, [k for k in kids if k and not self.is_gone(k)])))

    # ------------------------------------------------------------------ parts and links
    def part_types(self, rtype: str) -> list[schema.RecordType]:
        """The types whose records are parts of a record of ``rtype`` (``part_of`` naming it), by ``order``."""
        out = [rt for rt in self.record_types().values()
               if rt.part_of and not rt.abstract and rtype in self.concrete(rt.part_of["target"])]
        return sorted(out, key=lambda rt: (rt.order, rt.id))

    def owner_of(self, rec: dict) -> str | None:
        """The record that owns a part (``Type/id``), or None when its type is not part of another."""
        rt = self.record_type(rec.get("resourceType") or "")
        if not rt or not rt.part_of:
            return None
        return schema.ref_of(schema.first(rec, rt.part_of["path"]))

    def owner_ref(self, ref: str) -> str | None:
        """The record that owns the part ``ref`` names, by reference. A part never changes owner (``update_record``
        refuses it), so what is found once is kept."""
        cache = self.__dict__.setdefault("_owners", {})
        if ref in cache:
            return cache[ref]
        t, _, rid = ref.partition("/")
        rt = self.record_type(t)
        if not rt or not rt.part_of or not rid:
            return None
        rec = self.records.read(t, rid)
        owner = self.owner_of(rec) if rec else None
        if owner:
            cache[ref] = owner
        return owner

    def part_slugs(self, rtype: str) -> dict[str, schema.RecordType]:
        """The part types of ``rtype`` by their slug: the words that follow its address for its parts."""
        return {rt.slug: rt for rt in self.part_types(rtype)}

    def parts(self, member: dict, ref: str) -> tuple[dict[str, list[dict]], int]:
        """A record's parts, per part type (every part type of its type, even with none yet), newest first, that
        the member may read; and how many it may not."""
        out, hidden = {}, 0
        for rt in self.part_types(ref.split("/", 1)[0]):
            if not self.may_read(member, rt.id):
                f = rt.field(rt.part_of["field"])
                kept = {x["from_ref"] for x in self.db.links.find({"to_ref": ref, "rel": f["rel"] if f else rt.part_of["field"],
                                                                  "from_ref": {"$regex": f"^{re.escape(rt.id)}/"}})}
                hidden += len(visibility.kept_quiet(self.reach(member), kept - self.gone_among(kept)))
                continue
            recs = self.without_gone(self._part_records(ref, rt, exact=True))
            shown = self.reachable(self.redact_all(member, recs))
            for r in shown:
                if not visibility.withheld(r) or not visibility.withheld(r).get("whole"):
                    self.note_view(member, f"{rt.id}/{r['id']}", how=f"part of {ref}")
            out[rt.id] = sorted(shown, key=lambda r: schema.record_date(rt, r), reverse=True)
        return out, hidden

    def tree(self, member: dict, rtype: str, where=None) -> list[tuple[int, dict]]:
        """Every record in a tree, as (depth, record) in reading order: each under its parent, each level by title (the numbers in it
        by value: Stage 2 before Stage 10), or as somebody has put that parent's records in order (``in_order``).
        A record whose parent is missing or filtered out sits at the top. The tree holds every type that shares
        it (``tree_types``) that the member may read; ``resourceType`` says which each is."""
        rt = self.record_type(rtype)
        if not rt or not self.may_read(member, rtype):
            return []
        recs = [r for t in self.tree_types(rtype) if self.may_read(member, t)
                for r in self.redact_all(member, self.records.search(t, limit=None, **self._reach_arg(member, [t])))
                if where is None or where(r)]
        ids = {f"{r['resourceType']}/{r['id']}" for r in recs}
        under: dict = {}
        for r in recs:
            rrt = self._rt_of(r)
            up = self.parent_of(rrt, r) if rrt and rrt.parent else None
            under.setdefault(up if up in ids else None, []).append(r)
        out, seen = [], set()

        def walk(key, depth):
            for r in self.in_order(under.get(key, [])):
                ref = f"{r['resourceType']}/{r['id']}"
                if ref in seen:
                    continue
                seen.add(ref)
                out.append((depth, r))
                walk(ref, depth + 1)
        walk(None, 0)
        for r in recs:  # a loop no write lets in, but never hidden if one is there
            if f"{r['resourceType']}/{r['id']}" not in seen:
                out.append((0, r))
        return out

    def _tree_host(self, member: dict, rtype: str, ref: str | None) -> tuple[schema.RecordType, str] | None:
        """The type that says how the tree of ``rtype``'s records is shown, and its id: the first type in the tree that has a navigator. None: there
        is no such tree, or the member may not read it. ``ref``: the record that is open, where one is."""
        rt = self.record_type(rtype)
        if rt and not rt.navigator and not rt.parent:  # a space, or a record kept in one that is in no tree of its own: the tree of what spaces hold
            homes = [rt.id] if rt.space or not rt.owner else self.concrete(rt.owner["target"]) if ref else []   # (its own list stays a list)
            host = next((t for t in self.record_types().values() if t.navigator and t.navigator.get("says_tops") and t.owner
                         and not t.part_of and not rt.part_of and self.may_read(member, t.id)
                         and any(self.is_a(h, x) for h in homes for x in t.owner["target"])), None)
            if host is not None and rt.id not in self.tree_types(host.id):
                rtype, rt = host.id, host
        if rt and (not rt.navigator or (schema.tree_base(rt) and not rt.navigator["says_tops"])):
            # the type that gives the tree's tops: in a tree of several types by one base, the one that says them
            # (the others only hide their own states); else the first with a navigator
            tree = [self.record_type(t) for t in self.tree_types(rtype)]
            gives = self._navigator_host(rt, [t for t in tree if t.navigator and t.navigator["says_tops"]])
            rtype = gives.id if gives else next((t.id for t in tree if t.navigator and not schema.tree_base(t)), rtype)
            rt = self.record_type(rtype)
        if not rt or not rt.navigator or (schema.tree_base(rt) and not rt.navigator["says_tops"]) \
                or not self.may_read(member, rtype):
            return None
        return rt, rtype

    def in_the_panel(self, member: dict, rtype: str, ref: str | None = None) -> tuple[str, ...]:
        """The kinds of what a space holds that the member may read, for a type whose records are in the tree of a space, which the left panel
        shows (``nova/panel.py``): what the page of one need not list again. Empty for a type that is in no space's tree."""
        host = self._tree_host(member, rtype, None if ref and self.reach(member).keeps_from(ref) else ref)
        spaces = self._navigator_spaces(*host) if host else []
        return tuple(t for t in dict.fromkeys([*self.tree_types(host[1]), *(k for s in spaces for k in self.outline_kinds(s))])
                     if self.may_read(member, t)) if spaces else ()

    def navigator(self, member: dict, rtype: str, ref: str | None = None) -> dict | None:
        """The second column beside a page of a tree that no space holds, for the member: its tops, and the tree of the top the open
        record is in. Records in their type's hidden states are left out, but the open one and those above it
        never. Opened from any type in the tree, it is the tree of the first type in it that has a navigator. None for a tree of
        what spaces hold: that is in the left panel (``nova/panel.py``). A record the member may not open is as none: nothing of
        where it is kept."""
        ref = None if ref and self.reach(member).keeps_from(ref) else ref
        host = self._tree_host(member, rtype, ref)
        if host is None or self._navigator_spaces(*host):
            return None
        rt, rtype = host
        refof = lambda r: f"{r['resourceType']}/{r['id']}"
        above = self.ancestors(member, ref) if ref else []
        keep = {refof(a) for a in above}
        if ref and not self._open_is_gone(member, ref):   # the open record is never hidden, unless it is put aside (``is_gone``)
            keep.add(ref)

        def shown(r):
            if refof(r) in keep:
                return True
            trt = self._rt_of(r)
            if not trt or not trt.lifecycle:
                return True
            # a kind in a tree by a base hides only the states its own type names; any other tree: the one navigator's
            # (and a kind another module keeps in the spaces hides its own)
            hide = set((trt.navigator or ({"hide": []} if schema.tree_base(trt) or trt.id not in family else rt.navigator))["hide"]) \
                | set(trt.lifecycle.get("gone") or ())   # a state it puts a record aside in is left out too
            return schema.first(r, trt.lifecycle["path"]) not in hide
        family = set(self.tree_types(rtype))
        rows = self.tree(member, rtype, where=shown)
        tops = [r for d, r in rows if d == 0]
        top = next((refof(a) for a in above), ref) if ref else None
        tree, inside = [], False
        for d, r in rows:
            if d == 0:
                inside = refof(r) == top
            if inside and d > 0:
                tree.append((d - 1, r))
        return {"label": rt.navigator["tops"], "type": rtype, "tops": tops, "top": top, "tree": tree, "open": keep,
                "rows": rows}

    def _open_is_gone(self, member: dict, ref: str) -> bool:
        """Whether the record the navigator is opened on is put aside (``is_gone``): such a record is never listed or counted
        in the tree, even on its own page."""
        try:
            rec = self.records.read(*ref.split("/", 1))
        except Exception:  # noqa: BLE001 - not a record: nothing put aside
            return False
        return rec is not None and self.is_gone(rec)

    def _navigator_host(self, rt: schema.RecordType, hosts: list):
        """Which of the types that give a tree's tops gives them for a page of ``rt``. A tree may hold several families of
        pages, each owned by spaces of its own (one module's pages by its spaces, another's by its own), and a
        page's navigator lists its own family's spaces and pages only. The host is the one whose owners ``rt`` shares; a kind
        with no owner is the host it may sit under (its ``parent`` names it), else the first."""
        if not hosts:
            return None
        mine = set(self.concrete(rt.owner["target"])) if rt.owner and not rt.part_of else set()
        for h in hosts:
            if mine & set(self.concrete(h.owner["target"]) if h.owner else ()):
                return h
        pf = rt.field(rt.parent) if rt.parent else None
        for h in hosts:
            if pf and any(self.is_a(h.id, t) for t in pf["target"]):
                return h
        return hosts[0]

    def _navigator_spaces(self, rt: schema.RecordType, rtype: str) -> list[str]:
        """The types that own the pages of a tree and are not in it (spaces, ``owner = ["Space",
        "DocumentFolder"]``): what the navigator lists as tops when a type has some, in place of its top pages."""
        if not rt.owner or rt.part_of:
            return []
        tree = set(self.tree_types(rtype))
        return [t for t in self.concrete(rt.owner["target"]) if t not in tree]

    def _member_ids(self) -> set[str]:
        return set(self.db.members.distinct("_id"))

    def _role_problems(self, rt: schema.RecordType, rec: dict, before: dict | None) -> list[str]:
        """A field with ``roles`` (a member field, or a reference to members, or a table's column of either) names only
        members holding one of them. Checked for the members a write adds: a record kept from before (someone who has
        since left the role) still saves."""
        out, members = [], self.member_types()

        def named(f, r) -> list[str]:  # the members the field names, by id
            ids = []
            for v in schema.get(r, f["path"]) if r else []:
                for x in v if isinstance(v, list) else [v]:
                    if f["type"] == "member":
                        ids += [x.removeprefix("member:")] if isinstance(x, str) and x else []
                    else:
                        t, _, mid = (schema.ref_of(x) or "").partition("/")
                        ids += [mid] if t in members and mid else []
            return ids
        for f in [*rt.fields, *rt.cells()]:
            if f["type"] not in ("reference", "member") or not f.get("roles"):
                continue
            had = set(named(f, before))
            for mid in named(f, rec):
                if mid in had:
                    continue
                if not set(f["roles"]) & set(self.roles_of(mid)):
                    names = [self.role(r)["name"] for r in f["roles"] if self._role_known(r)] or f["roles"]
                    out.append(f"{f['label']}: only someone who is {schema.a_an(' or '.join(names).lower())} may be chosen")
        m = reachmod.plan_of(self).scopes.get(rt.id)  # the groups a scope record lists: each one a group some definition offers
        if m is not None and m.roles_path:
            known = set(self.db.roles.distinct("_id")) - self.undefined_role_ids()
            field = rt.field(m.roles_path)
            label = field["label"] if field else m.roles_path
            added = [r for r in reachmod._words(rec, m.roles_path) if r not in reachmod._words(before or {}, m.roles_path)]
            unknown = [r for r in added if r not in known]
            if unknown:
                out.append(f"{label}: there is no group {' or '.join(repr(r) for r in unknown)}: choose from the groups the "
                           f"organization has")
        return out

    def _same_problems(self, rt: schema.RecordType, rec: dict, before: dict | None) -> list[str]:
        """A reference with ``same`` names a record that has the same value of that field as this one (a parcel's
        crate is one at its own site: ``same = "site"``). Checked when a write adds the reference or changes
        the field it shares: one kept from before, with the field as it was, still saves, and so does a record a pack
        upgrade carries over. A record the reference names that does not exist is the references' problem."""
        if getattr(self, "_upgrading", False):
            return []
        out = []
        for f in rt.fields:
            if f["type"] != "reference" or not f.get("same") or f.get("list") or "*" in f["path"]:
                continue
            sf = rt.field(f["same"])
            if sf is None:
                continue
            to = schema.ref_of(schema.first(rec, f["path"]))
            mine = schema.ref_of(schema.first(rec, sf["path"])) if sf["type"] == "reference" \
                else schema.first(rec, sf["path"])
            if not to or (before and to == schema.ref_of(schema.first(before, f["path"]))
                          and mine == (schema.ref_of(schema.first(before, sf["path"])) if sf["type"] == "reference"
                                       else schema.first(before, sf["path"]))):
                continue
            t, _, tid = to.partition("/")
            tt, there = self.record_type(t), self.records.read(t, tid) if self.record_type(t) else None
            tsf = tt.field(f["same"]) if tt else None
            if not there or tsf is None:
                continue
            theirs = schema.ref_of(schema.first(there, tsf["path"])) if tsf["type"] == "reference" \
                else schema.first(there, tsf["path"])
            if theirs != mine:
                name = self.title(there)
                one = schema.mid_sentence((self.record_type(f["target"][0]) or tt).label) if len(f["target"]) == 1 else schema.mid_sentence(tt.label)
                label, scope = f["label"], sf["label"].lower()
                if not mine:
                    out.append(f"{label}: this {schema.mid_sentence(rt.label)} has no {scope}, so it has no {one} to choose")
                    continue
                # the field it shares changed while the reference stayed: say what to do about the one it kept
                kept = bool(before) and to == schema.ref_of(schema.first(before, f["path"]))
                out.append(f"{label}: {name} is not of the same {scope} as this {schema.mid_sentence(rt.label)}: "
                           + (f"clear {label.lower()} or " if kept else "") + f"choose {schema.with_article(one)} of its own {scope}")
        return out

    def _same_held_problems(self, rt: schema.RecordType, rec: dict, before: dict | None,
                            member: dict | None = None) -> list[str]:
        """The other way round from ``_same_problems``: a record that others name through a reference with ``same``
        (a crate its parcels are in) does not change the field it shares (its site) while any of them is left at
        the old value, for they would then name one that is no longer of their own. Refused in words, naming the
        first few and what to do: clear the reference on them first. Checked when a write changes the shared field
        of a record that already is; a pack upgrade is taken as it was. One of them out of the ``member``'s reach (a scope
        they are not in, a limit) is not named, only counted: "a record you may not open"."""
        if not before or not rec.get("id") or getattr(self, "_upgrading", False):
            return []
        me, out = f"{rt.id}/{rec['id']}", []

        def value(r, fld):
            v = schema.first(r, fld["path"])
            return schema.ref_of(v) if fld["type"] == "reference" else v
        for ot in sorted(self.record_types().values(), key=lambda t: t.id):
            if ot.abstract:
                continue
            for f in ot.fields:
                if f["type"] != "reference" or not f.get("same") or f.get("list") or "*" in f["path"] \
                        or not any(rt.is_a(t) for t in f["target"]):
                    continue
                sf, osf = rt.field(f["same"]), ot.field(f["same"])
                if sf is None or osf is None or value(rec, sf) == value(before, sf):
                    continue
                mine, stale, apart = value(rec, sf), [], 0
                for row in self.db.links.find({"to_ref": me, "rel": f["rel"] or f["name"],
                                               "from_ref": {"$regex": f"^{re.escape(ot.id)}/"}}):
                    other = self.records.read(*row["from_ref"].split("/", 1))
                    if other and value(other, osf) != mine:
                        if self._out_of_writers_reach(member, row["from_ref"]):
                            apart += 1
                            continue
                        key = (other.get("meta") or {}).get("key")
                        stale.append(f"{key} {self.title(other)}" if key else self.title(other))
                if apart and not stale:  # nothing of them said: not their type, nor the field that names this one
                    out.append(f"{sf['label']}: {'a record' if apart == 1 else f'{apart} records'} you may not open "
                               f"{'has' if apart == 1 else 'have'} this {schema.mid_sentence(rt.label)} in its old "
                               f"{sf['label'].lower()}, so it cannot change until someone who may open "
                               f"{'it' if apart == 1 else 'them'} clears that")
                elif stale:
                    stale.sort()
                    shown = ", ".join(stale[:3]) + (f" and {len(stale) - 3} more" if len(stale) > 3 else "")
                    if apart:
                        shown += f" and {'a record' if apart == 1 else f'{apart} records'} you may not open"
                    many = len(stale) + apart > 1
                    out.append(f"{sf['label']}: {shown} {'have' if many else 'has'} this {schema.mid_sentence(rt.label)} as "
                               f"{'their' if many else 'its'} {f['label'].lower()}, in its old {sf['label'].lower()}: "
                               f"clear {f['label'].lower()} on {'them' if many else 'it'} first")
        return out

    def _check_refs_readable(self, member: dict, rt: schema.RecordType, rec: dict, before: dict | None) -> None:
        """A person or an agent adds a reference only to a record they may read: its type's data class, and not one a
        restriction withholds from them whole. Said the same way whether or not there is such a record, and before
        anything says whether there is, so a write never tells someone what they may not read (a reference to any
        record takes an address typed by hand). What the record had before, and what a workflow writes, are kept. A
        service (an integration a policy owner set up, such as a feed filing results into a client's file) may
        write what it may not read: it names records it was given, not ones it types."""
        if member.get("kind") in ("automation", "service") or getattr(self, "_upgrading", False):
            return
        had = {to for _, to in schema.links(rt, before)} if before else set()
        members, problems = self.member_types(), []
        for rel, to in schema.links(rt, rec):
            t, _, tid = to.partition("/")
            if to in had or t in members or to == SETUP_REF or not self.record_type(t):   # (Setup is always there: Nova put it so)
                continue
            ok = self.may_read(member, t) or t in specifications.KINDS and specifications.offered(self, to)   # (named to whoever makes a space)
            if ok:
                there = self.records.read(t, tid)
                seen = self.redact(member, there) if there else None
                ok = not (seen and (visibility.withheld(seen) or {}).get("whole"))
            if not ok:
                problems.append(f"{rt.label}: {rel} names {to}, which is not a record you may read")
        if problems:
            raise Invalid(f"the {schema.mid_sentence(rt.label)} has problems", problems)

    def _check_people_named(self, member: dict, rt: schema.RecordType, rec: dict, before: dict | None,
                            run_id: str | None) -> None:
        """A member field, or a table's member column, names a person: a write by hand (a form, a tool) that adds an
        agent, a service or the hub's own automation to one is refused, unless the field says an agent may be
        chosen for it (``agents = true``). Under a scope record that limits who may read (or lists its members), a
        field names only those who reach it, and only its members where it lists them; a field that stamps who raised
        the record (``default = "me"``) is bound by reach alone, not by the team. Who a workflow writes (a run's write, a
        ``by = "workflow"`` field, a move's stamp: whoever made the move), what a service writes (an import run by one) and what the record had
        before are kept; a pack upgrade brings a record in as it was."""
        if member.get("kind") in ("automation", "service") or getattr(self, "_upgrading", False) or run_id is not None:
            return

        def named(r, f, col=None):
            out = []
            for v in schema.get(r, f["path"]) if r else []:
                for x in v if isinstance(v, list) else [v]:
                    if col is not None:
                        x = x.get(col["name"]) if isinstance(x, dict) else None
                    if isinstance(x, str) and x:
                        out.append(x.removeprefix("member:"))
            return out
        problems, kinds = [], {"agent": "an agent", "service": "a service", "automation": "Nova's own automation"}
        scope, limited = self.scope_to_name_in(rt, rec), limitsmod.in_use(self)   # who is on it, where that is listed; who may open it, where that is limited
        for f in rt.fields:
            if f.get("by") == "workflow" or (rt.members and f["name"] == rt.members.field):
                continue
            cols = ([(c, c["label"]) for c in f.get("columns") or [] if c["type"] == "member"]
                    if f["type"] == "table" else [(None, f["label"])] if f["type"] == "member" else [])
            for col, label in cols:
                agents = (col or f).get("agents")
                stamp = (col or f).get("form_default") == "me"  # who raised it: no work goes to them, so no team limits it
                if agents and not scope and not limited:
                    continue
                had = set(named(before, f, col))
                for mid in dict.fromkeys(named(rec, f, col)):
                    m = self.db.members.get(mid) if mid not in had else None
                    if m and m.get("kind", "person") != "person" and not agents:
                        problems.append(f"{label} is for a person: {m.get('name') or mid} is "
                                        f"{kinds.get(m['kind'], m['kind'])}")
                    elif m and scope and not stamp and self.reach(m).off_scope_team(scope) \
                            and not (col is None and f.get("roles") and not set(f["roles"]) & set(self.roles_of(mid))):
                        # (someone outside the field's roles is refused for that, by ``_role_problems``)
                        problems.append(f"{label}: {m.get('name') or mid} is not a member of this "
                                        f"{self._scope_label(rt.id)}, so cannot be picked")
                    elif m and self.reach(m).limit_kept_from({**rec, "resourceType": rt.id}):
                        problems.append(f"{label}: {m.get('name') or mid} may not open it, so cannot be picked")
        if problems:
            raise Invalid(f"the {schema.mid_sentence(rt.label)} has problems", problems)

    def scope_to_name_in(self, rt: schema.RecordType, rec: dict) -> str | None:
        """The scope record a record of a scoped type is in, when it lists the people who are in it (a project), open or not: a member field of
        the record then names only these, or who holds an override role. None: the record is in none that lists anyone. (Who may open the
        record is asked beside this: a field names nobody whom a limit keeps from it.)"""
        plan = reachmod.plan_of(self)
        if rt.members or rt.id not in plan.scoped or not any(plan.scopes.values()):
            return None
        scope = reachmod.scope_ref(self, {"resourceType": rt.id, **rec})
        return scope if scope and self.reach(None).team(scope)[0] else None

    def may_be_named_in(self, member: dict, scope: str) -> bool:
        """Whether a member field of a record in the scope record ``scope`` may name ``member``: where it lists its members, they are one of
        them or hold its override role (``Reach.off_scope_team``)."""
        return not self.reach(member).off_scope_team(scope)

    def _check_change_by(self, member: dict, rt: schema.RecordType, rec: dict, before: dict, run_id: str | None) -> None:
        """A field with ``change_by`` is changed, once its record exists, only by a member named in one of the fields
        it names (as the record stood before this write) or one holding one of its roles. Nova's own automation, a
        workflow's write (``run_id``) and a pack upgrade are kept as they are."""
        if member.get("kind") == "automation" or getattr(self, "_upgrading", False) or run_id is not None:
            return
        for f in rt.fields:
            if (f.get("change_by") or f["type"] == "reference") and schema.get(before, f["path"]) != schema.get(rec, f["path"]) \
                    and (why := self.change_by_refusal(member, rt, f, before)):
                raise Denied(why)

    def change_by_refusal(self, member: dict, rt: schema.RecordType, f: dict, rec: dict) -> str | None:
        """Why ``member`` may not change the field ``f`` of the record as it stands (``rec``) by its ``change_by``, or None:
        the one question a save and a list that offers the field to be changed both ask."""
        by = f.get("change_by")
        if why := specifications.settled(rt, f, rec):
            return why
        if not by:
            return None
        named = {str(x).removeprefix("member:") for n in by["fields"] for v in schema.get(rec, rt.field(n)["path"])
                 for x in (v if isinstance(v, list) else [v]) if x}
        if member["id"] in named or set(by["roles"]) & set(self.roles_of(member["id"])) or self.key_for(member, by["roles"]):
            return None
        who = [rt.field(n)["label"].lower() for n in by["fields"]] + [
            (self.role(r)["name"] if self._role_known(r) else r).lower() for r in by["roles"]]
        return f"{f['label']}: only the {' or a '.join(who)} may change it"

    def _check_edit_by(self, member: dict, rt: schema.RecordType, ref: str, before: dict, after: dict,
                       run_id: str | None) -> None:
        """A record in a state its lifecycle's ``edit_by`` names (a draft) is edited, by a person or an agent, only by
        someone it names: a member a field of it names, one holding one of its roles, or (``authors``) one who wrote
        what it says so far. Others comment. A write that moves the record is held to it as much as any other: only the
        move itself (the state, what its dialog asks for, what it stamps, what its code writes) is the mover's own, so
        a person outside it still makes a move they may make, but changes nothing else with it. A workflow's own write
        (a run's step), Nova's own automation and a pack upgrade are kept as they are."""
        lc = rt.lifecycle or {}
        by = lc.get("edit_by")
        if not by or member.get("kind") == "automation" or getattr(self, "_upgrading", False) or run_id is not None:
            return
        state = schema.first(before, lc["path"])
        if state not in by["states"]:
            return
        new = schema.first(after, lc["path"])
        t = rt.transition(state, new) if new != state else None
        paths = [lc["path"]]
        if t:  # the move's own: the state, what its dialog asks for (but for what a screen does), what it stamps, and what its code writes (if it is)
            paths += [rt.field(n)["path"] for n in [*t.get("asks", []), *t.get("stamp", [])] if rt.field(n) and n not in t.get("edits", ())]
            if t.get("writes") and t["by"] != "workflow":
                for n, v in self.code_move_writes(rt, t, ref, after).items():
                    if schema.first(after, rt.field(n)["path"]) == v:
                        paths.append(rt.field(n)["path"])

        def bare(r):
            r = {k: v for k, v in r.items() if k != "meta"}
            for path in paths:
                r = schema.put(r, path, None)
            return r
        if bare(before) == bare(after):
            return
        why = self.edit_by_refusal(member, rt, ref, before)
        if why:
            raise Denied(why)

    def edit_by_refusal(self, member: dict, rt: schema.RecordType, ref: str, rec: dict) -> str | None:
        """Why ``member`` may not edit the record ``rec`` as it stands, when its lifecycle's ``edit_by`` names its state
        (a draft) and they are not one it names (a member a field of it names, one holding one of its roles, or, with
        ``authors``, one who has written it); the words say who may and that they can comment instead. None when it
        says nothing of this state or they are one of them. The one question a write, an office-suite session and a
        record page's Edit all ask."""
        lc = rt.lifecycle or {}
        by = lc.get("edit_by")
        state = schema.first(rec, lc["path"]) if by else None
        if not by or state not in by["states"] or member.get("kind") == "automation":
            return None
        named = {str(x).removeprefix("member:") for n in by["fields"] if rt.field(n)
                 for v in schema.get(rec, rt.field(n)["path"]) for x in (v if isinstance(v, list) else [v]) if x}
        if member["id"] in named or set(by["roles"]) & set(self.roles_of(member["id"])):
            return None
        if by["authors"] and member["id"] in self.revision_authors(ref):
            return None
        if by.get("work") and self._holds_step_on(member, ref, by["work"]) or self.key_for(member, by["roles"]):
            return None
        who = [f"its {rt.field(n)['label'].lower()}" for n in by["fields"] if rt.field(n)] \
            + (["whoever has written it"] if by["authors"] else []) \
            + (["whoever it was given to"] if by.get("work") else []) \
            + [f"{schema.a_an(schema.mid_sentence(self.role(r)['name'] if self._role_known(r) else r))}" for r in by["roles"]]
        words = ", ".join(who[:-1]) + (" or " if len(who) > 1 else "") + who[-1]
        return (f"Only {words} edits {schema.a_an(schema.mid_sentence(rt.label))} while it is "
                f"{schema.mid_sentence(rt.state_label(state))}: you can comment on it instead")

    def comment_state(self, rt: schema.RecordType, rec: dict) -> bool:
        """Whether the record is in a state its lifecycle's ``comment_by`` names (a document in review): its file is
        opened by those the review is given to with editing, and what is saved is kept only as comments."""
        lc = rt.lifecycle or {}
        by = lc.get("comment_by")
        return bool(by) and schema.first(rec, lc["path"]) in by["states"]

    def may_comment(self, member: dict, rt: schema.RecordType, ref: str, rec: dict) -> bool:
        """Whether ``member`` may comment in the record's file as it stands: it is in a ``comment_by`` state and open work of
        one of its steps on it is theirs (given to them or taken by them). Someone who may only read it comments on the
        record's page."""
        if member.get("status") != "active" or member.get("kind") != "person" or not self.comment_state(rt, rec) \
                or not self.listed(member, "comment", rec):
            return False
        return self._holds_step_on(member, ref, rt.lifecycle["comment_by"]["work"])

    def only_by_refusal(self, member: dict, rt: schema.RecordType, t: dict, before: dict) -> str | None:
        """Why ``member`` may not make the move ``t`` of a record as it stands (``before``), when the move says
        ``only_by``: only a member named in one of its fields, or one holding one of its roles, makes it. The words name
        who may. None when the move says nothing, or ``member`` is one of them."""
        who = self.who_only(member, rt, t.get("only_by"), before)
        return who and f"only the {who} may move it to {schema.mid_sentence(rt.state_label(t['to']))} ({t['label']})"

    def who_only(self, member: dict, rt: schema.RecordType, by: dict | None, before: dict) -> str | None:
        """Whom ``by`` (an ``only_by``: member fields of the record as it stands, groups) leaves an act to, in words ("owner or the
        Document controllers group"), when ``member`` is none of them; None when they are, or it says nothing."""
        if not by:
            return None
        esc = self.organization.get("escalation_role") if by.get("escalation") else None
        roles = list(by["roles"]) + ([esc] if esc and esc not in by["roles"] else [])
        if self.gate_holds(member, rt, gates.of_only_by(by, *([esc] if esc else [])), before):
            return None
        who = [rt.field(n)["label"].lower() for n in by["fields"] if rt.field(n)] + [
            self.group_words(r) + " group" for r in roles]
        return " or the ".join(who)

    def _check_record(self, rt: schema.RecordType, rec: dict, before: dict | None = None,
                      member: dict | None = None) -> None:
        """The record as it would be written is valid. ``member``: who writes it, so what a check says of other records
        (those a reference change would leave stale, the ones on a loop) names only those they reach."""
        rt = self.as_held(rt, rec)   # its states are its workflow's, where they are not its type's
        problems = schema.validate(rt, rec, members=self._member_ids(), is_a=self.is_a, before=before)
        problems += self._role_problems(rt, rec, before) + schema.provided_problems(rt, rec, before) + schema.accept_problems(rt, rec, before) \
            + self._same_problems(rt, rec, before) + self._same_held_problems(rt, rec, before, member) \
            if not problems else []
        for a in _files_in(rec):  # a file is added first (``add_file``); a record names only one the hub has
            if (meta := self.db.file_meta(a["blob"])) is None or before is None and self._file_not_there(member, meta):
                problems.append(f"{rt.label}: no file {a['blob'][:12]}… was added to this organization")
        had = {to for _, to in schema.links(rt, before)} if before else set()
        members = self.member_types()
        for rel, to in schema.links(rt, rec) if not problems else []:  # a reference points at a record that exists
            t, _, tid = to.partition("/")
            if t in members:  # a member, by its id: one the write adds is one the hub has, or the hub's own actor
                if to not in had and not tid.startswith(BUILT_IN_ACTORS) and (
                        tid not in self._member_ids() or t in self.types_of_members() and to != self.member_ref_of(tid)):   # (an agent is no Person)
                    problems.append(f"{rt.label}: {rel} points at {to}: there is no such member")
            elif self.record_type(t):
                there = self.records.read(t, tid)
                if not there and not specifications.to_come(self, to):
                    problems.append(f"{rt.label}: {rel} points at {to}, which does not exist")
                elif there and to not in had and self.deleted_mark(there) and not getattr(self, "_upgrading", False):
                    problems.append(f"{rt.label}: {rel} points at {to}, which was deleted")
        up = self.parent_of(rt, rec) if rt.parent and not problems else None
        me, hops = f"{rt.id}/{rec.get('id')}", 0
        while up and hops < 200:  # a record never sits under itself, however far down, whatever types are between
            if up == me:
                problems.append(f"{rt.label}: it cannot sit under itself or under anything below it")
                break
            above = self.records.read(*up.split("/", 1))
            art = self._rt_of(above) if above else None  # each record above is read by its own type's parent field
            up, hops = (self.parent_of(art, above) if art else None), hops + 1
        for g in rt.graph_groups if rec.get("id") and not problems else []:  # a new record: nothing points at it yet
            problem = self._graph_problem(rt, g, rec, before, member)
            if problem:
                problems.append(problem)
        if is_view_type(rt) and not problems:
            problems += self.view_problems(rec, member)
        if rt.is_a("Restriction") and not problems:
            problems += self.restrictions.problems(rt, rec)
        if rt.is_a(pictures.PICTURE) and not problems and member and not getattr(self, "_upgrading", False):
            problems += [f"{rt.label}: {p}" for p in pictures.problems(self, member, rt, rec, before)]
        if (rt.space or rt.id in specifications.KINDS) and not problems and not getattr(self, "_upgrading", False):
            problems += [f"{rt.label}: {p}" for p in specifications.problems(self, rt, rec, before, member)]
        if rt.owner and not problems and not getattr(self, "_upgrading", False) \
                and (why := specifications.not_taken(self, rt, rec, before, member)):
            raise Invalid(why)
        if not problems and not getattr(self, "_upgrading", False):
            problems += self.place_problems(rt, rec, member)
        if rt.checks and not problems and not getattr(self, "_upgrading", False):
            # the type's own rules ([[check]]), whoever writes it: a person, the API, an agent, a workflow, a convert;
            # records a pack upgrade carries over are taken as they were, as for unique
            ctx = schema.check_context(rt, rec, self.engine.now().date().isoformat())
            problems += [f"{rt.label}: {c['message']}" for c in rt.checks
                         if not c.get("code") and not schema.check_holds(c, ctx)]
            today = ctx["today"]
            for c in rt.checks:  # a rule that names code (``CHECKS``), judged of the change: the record and what it was
                if c.get("code") and expr.holds(c.get("when"), ctx):
                    problems += self.code_check_problems(rt, c["code"], rec, today, before=before, member=member)
        if problems:
            raise Invalid(f"the {schema.mid_sentence(rt.label)} has problems", problems)

    GRAPH_DEPTH = 50  # how far a graph reference is followed: past any real part made of parts
    TRACE_ROWS = 500  # the rows a record's page shows of a trace; the rest are counted, and the export has them all

    def _graph_problem(self, rt: schema.RecordType, g: dict, rec: dict, before: dict | None,
                       member: dict | None = None) -> str | None:
        """Why the record, as it would be written, may not be: a reference it adds through a graph (``g``, one of
        ``graph_groups``) leads back round to it (each record's title on the way, from it round to it again), or
        leads more than ``GRAPH_DEPTH`` levels down. None when neither. Only what the write adds is walked: a loop
        through the record must leave it by one of its references, and one it already had was checked when it was
        added. Breadth first, one read of the links a level; what the others point at is read from the links they
        made, never the record's own stored ones (reaching it ends the walk). A record on the loop that is out of the
        ``member``'s reach is named only as "a record you may not open"."""
        me = f"{rt.id}/{rec['id']}"

        def refs(r) -> set:
            return {x for f in g["fields"] for x in (schema.ref_of(v) for v in schema.get(r or {}, f["path"])) if x}

        new = sorted(refs(rec) - refs(before))
        came: dict[str, str] = {}

        def loop(last: str) -> str:
            way = [last]
            while way[-1] != me:
                way.append(came[way[-1]])
            way = way[::-1] + [me]    # from it, down the way it came, round to it again
            titles = {x: self.title(rec) if x == me else
                      "a record you may not open" if self._out_of_writers_reach(member, x) else
                      self.title(self.records.read(*x.split("/", 1)) or {}) or x for x in way}
            return f"{rt.label}: {g['down']} would lead back to itself: " + " → ".join(titles[x] for x in way)

        if me in new:  # straight to itself
            return f"{rt.label}: {g['down']} would lead back to itself: {self.title(rec)} → {self.title(rec)}"
        frontier = []
        for r in new:
            came[r] = me
            frontier.append(r)
        depth = 1
        while frontier:
            if depth > self.GRAPH_DEPTH:
                return (f"{rt.label}: {g['down']} would go more than {self.GRAPH_DEPTH} levels deep from it: no real "
                        f"{schema.mid_sentence(rt.label)} goes that deep, so a level is likely named twice")
            nxt = []
            for x in self.db.links.find({"from_ref": {"$in": frontier}, "rel": {"$in": g["rels"]}},
                                        fields=["from_ref", "to_ref"]):
                to = x["to_ref"]
                if to == me:
                    return loop(x["from_ref"])
                if to not in came:
                    came[to] = x["from_ref"]
                    nxt.append(to)
            frontier, depth = nxt, depth + 1
        return None

    def graph_reach(self, member: dict, ref: str, rels, way: str = "down", limit: int | None = None) -> dict:
        """Where a graph's references lead from a record, every level: ``down``, what it points at and what those
        point at; ``up``, what points at it, and at those. ``rels``: the graph's rels (one, or the several a type
        shows under the same words: ``graph_groups``), only between records of the record's own type. ``rows``:
        (depth, ref, record as the member may see it, the ref it was reached from, the rel it was reached by), each
        under the one it was reached from, each level by title; a record is walked once on any one way down (a loop
        in older data ends there). ``limit`` rows at most (``TRACE_ROWS``; None: every one), and ``more`` says
        whether some were left out (past the limit, or below ``GRAPH_DEPTH``). ``hidden``: how many records the
        member may not read, each counted once, never shown and not walked past. A record's links are read in one
        go, and the records they lead to in another (each record once)."""
        rels = [rels] if isinstance(rels, str) else list(rels)
        limit = self.TRACE_ROWS if limit is None else limit
        family = ref.split("/", 1)[0]
        near, far = ("from_ref", "to_ref") if way == "down" else ("to_ref", "from_ref")
        out: list = []
        hidden: set = set()
        more = False
        seen_ok: dict[str, dict | None] = {}  # each record read and judged once
        apart: set = set()  # those out of the member's reach under scopes and limits: left out, and not counted as hidden
        reach = self.reach(member)

        def kin(t: str) -> bool:  # a graph is between records of one type (or types of one family)
            return t == family or self.is_a(t, family) or self.is_a(family, t)

        def visible(refs: list[str]) -> None:
            todo = [r for r in refs if r not in seen_ok]
            readable = [r for r in todo if self.record_type(r.split("/", 1)[0])
                        and self.may_read(member, r.split("/", 1)[0])]
            got = self.records.read_many(readable) if readable else {}
            shown = dict(zip(got, self.as_shown(member, got.values())))
            for r in todo:
                rec = self.redact(member, shown.get(r)) if r in got and not self.is_gone(got[r]) else None
                if (visibility.withheld(rec) or {}).get("scope") or r in got and rec is None or r not in got and visibility.not_there(reach, r):   # (one put aside is left out too)
                    apart.add(r)
                seen_ok[r] = None if not rec or (visibility.withheld(rec) or {}).get("whole") else rec

        def walk(cur: str, depth: int, path: frozenset) -> None:
            nonlocal more
            links = [x for x in self.db.links.find({near: cur, "rel": {"$in": rels}}, fields=[far, "rel"])
                     if kin(x[far].split("/", 1)[0])]
            if not links:
                return
            if depth > self.GRAPH_DEPTH:
                more = True
                return
            visible([x[far] for x in links])
            kids = []
            for x in links:
                rec = seen_ok[x[far]]
                if rec is None:
                    if x[far] not in apart:
                        hidden.add(x[far])
                    continue
                kids.append((self.title(rec).lower(), x[far], rec, x["rel"]))
            for _, r, rec, rel in sorted(kids, key=lambda k: (k[0], k[1], k[3])):
                if len(out) >= limit:
                    more = True
                    return
                out.append((depth, r, rec, cur, rel))
                if r not in path:
                    walk(r, depth + 1, path | {r})

        walk(ref, 1, frozenset({ref}))
        return {"rows": out, "hidden": len(hidden), "more": more}

    def _check_unique(self, rt: schema.RecordType, rec: dict, before: dict | None = None,
                      member: dict | None = None) -> None:
        """No two records of a type share one of its ``unique`` keys (a part's code; a serial within its part). Called
        inside the write's transaction, so the check and the write are one step (the store has one writer at a time).
        A key is checked when every field of it is filled in and, on a change, when one of them changed: two records
        that already shared one before the type said unique are not stopped from being edited otherwise. Text is
        compared as a search compares it (no case, no accents, no surrounding spaces); a reference by the record it
        names, whatever else it carries (a display, a pin). A key is the type's that names it first (the top of the
        chain that has it): it is checked across that type's records and those of every type under it. The other
        record is named (its title) only to a ``member`` who may reach it: one out of their reach (a scope they are not
        in, a directive) is only said to hold the value, with no title and no link. Records carried over by a pack
        upgrade are taken as they were."""
        if not rt.unique or getattr(self, "_upgrading", False):
            return
        problems = []
        for key in rt.unique:
            fs = [rt.field(n) for n in key]
            values = [schema.first(rec, f["path"]) for f in fs]
            if before is not None and [_unique_value(schema.first(before, f["path"]), f) for f in fs] == \
                    [_unique_value(v, f) for v, f in zip(values, fs)]:
                continue
            other = self.unique_match(rt, rec, key)
            if other is not None:
                labels = " and ".join(rt.field(n)["label"] for n in key)
                shown = ", ".join(v["reference"] if isinstance(v, dict) and "reference" in v else str(v)
                                  for v in values)
                kind = schema.mid_sentence((self.record_type(self._unique_home(rt, key)) or rt).label)
                ref = f"{other.get('resourceType', rt.id)}/{other.get('id')}"
                if self._out_of_writers_reach(member, ref):
                    problems.append(f"{labels}: {shown} is already taken")  # what it is taken by, they may not see
                    continue
                named = self.title(other) or ref
                ort = self.record_type(other.get("resourceType") or "")
                lc = (ort.lifecycle if ort is not None else None) or {}
                st = schema.first(other, lc["path"]) if lc else None
                if st is not None and ort is not None:  # a holder with a status is named with it, so "withdrawn" says why the number stays taken
                    problems.append(f"{labels}: {shown} is held by '{named}', which is {schema.mid_sentence(ort.state_label(st))}")
                else:
                    problems.append(f"{labels}: another {kind} already has {shown} ({named})")
        if problems:
            raise Invalid(f"the {schema.mid_sentence(rt.label)} is not unique", problems)

    def _check_key_code(self, rt: schema.RecordType, rec: dict, before: dict | None = None,
                        member: dict | None = None) -> None:
        """The code a record holds in a field marked ``key_code`` (``WEB``: it starts the keys of the records keyed
        from it) is one to eight capital letters and digits, starting with a letter; no two records share one, and it
        is never a type's key (one a type has or had) nor the organization's code. Writing one claims it at once (the
        counter ``key:WEB``, at 0, which ``type_keys`` lists), in the write's own transaction, and gives up the code it
        replaces. It changes only while no record is keyed by it: once one is (``WEB-1``), it stays. Records carried
        over by a pack upgrade are taken as they were. A code held by a record out of the ``member``'s reach (a private
        scope) is only said to be taken: no title, and no word of what starts its keys."""
        f = rt.code_field
        code = schema.first(rec, f["path"]) if f else None
        if not isinstance(code, str) or not code:
            return
        old = schema.first(before, f["path"]) if before else None
        ref = f"{rt.id}/{rec['id']}" if rec.get("id") else None
        if code == old:
            self._claim_code(rt, f, code, ref, refuse=False, member=member)  # a field made a code later: claimed at its next write
            return
        if not getattr(self, "_upgrading", False):
            problems, label = [], f["label"]
            held = self.db.counters.get(f"key:{old}") if old else None
            if held and held.get("n"):
                problems.append(f"{label}: records are keyed {old} ({old}-1, {old}-2...), so it stays {old}")
            elif not schema.TYPE_KEY.fullmatch(code):
                problems.append(f"{label}: one to eight capital letters and digits, starting with a letter "
                                f"(WEB, OPS2), not {code!r}")
            elif code == self.organization_code():
                problems.append(f"{label}: {code} is the organization's code, which begins the key of work on no record "
                                f"({code}-12); choose another")
            else:
                other = self.code_holder(code, skip=ref)
                typed = next((o for o in self.record_types().values() if o.key == code), None)
                used = self.db.counters.get(f"key:{code}")
                if other and self._out_of_writers_reach(member, other[1]):
                    problems.append(f"{label}: {code} is already taken")
                elif other:
                    problems.append(f"{label}: {other[0]} already has the code {code}")
                elif typed:
                    problems.append(f"{label}: {code} is the key of {typed.label} records ({code}-12); choose another")
                elif used and used.get("n"):  # keys were made from it, and nothing holds it now: whose, not said
                    problems.append(f"{label}: {code} is already taken; choose another" if member is not None
                                    and member.get("kind") != "automation" else
                                    f"{label}: {code} already starts the keys of other records ({code}-1...); "
                                    f"choose another")
            if problems:
                raise Invalid(f"the {schema.mid_sentence(rt.label)} cannot have that code", problems)
        self._claim_code(rt, f, code, ref, refuse=not getattr(self, "_upgrading", False), member=member)
        if old:
            self.db.counters.delete({"_id": f"key:{old}", "n": 0})

    def _with_code(self, rt: schema.RecordType, rec: dict, before: dict | None = None) -> dict:
        """``rec`` as it is written, with a code of its own where its type makes one of the record's name and it was given none
        (``made_from``, ``nova/codes.py``): the one it had ``before``, when that was taken away."""
        f = rt.code_field
        if not f or not f.get("made_from") or schema.first(rec, f["path"]) or not isinstance(self.records, LocalRecordStore):
            return rec
        if had := schema.first(before, f["path"]) if before else None:
            return schema.put(rec, f["path"], had)
        keys = {o.key for o in self.record_types().values()}
        ref = f"{rt.id}/{rec['id']}" if rec.get("id") else None

        def taken(code: str) -> bool:
            has = self.db.counters.get(f"key:{code}") or {}
            return code in keys or code == self.organization_code() or bool(has.get("n")) or self.code_holder(code, skip=ref) is not None
        return schema.put(rec, f["path"], codes.made_from(schema.first(rec, rt.field(f["made_from"])["path"]), rt.label, taken))

    def _give_code(self, rt: schema.RecordType, rec: dict) -> bool:
        """The record above ``rec`` that its key would start with was made before its type had a code: it is given one now, from its
        name, by Nova and in this write's transaction, so nobody who only adds something there has to be able to change it. False
        where no such record is there, or its type makes no code."""
        found = self.owner_scope(rec, rt.key_from.get("code"), rt) if rt.key_from.get("owner") else None
        if found is None or not (found[2].code_field or {}).get("made_from"):
            return False
        ref, before, srt = found
        after = self._with_code(srt, before)
        if after is before:
            return False
        self._check_key_code(srt, after, before)
        now = self.records.update(*ref.split("/", 1), after)
        self._write_version(srt, now, approved.HUB, None, comment="Given a code, which the records kept here are numbered by")
        self.track.append(approved.HUB, "record.updated", ref, data={"changed": [srt.code_field["path"].split(".")[0]]})
        return True

    def _claim_code(self, rt: schema.RecordType, f: dict, code: str, ref: str | None, *, refuse: bool,
                    member: dict | None = None) -> None:
        """Take the code for the record ``ref``: the counter ``key:<code>`` is inserted naming its holder, in one
        operation, so the claim itself is the guard (not the read before it): a second record claiming the same code
        finds the first's, in this transaction or, were the two concurrent, as a write conflict that runs the write
        again, and is refused in words. A claim whose holder no longer holds the code is taken over; one with no holder
        (made before claims named one) is given it. ``refuse`` false: records carried over as they were, and one
        that already held its code, are not refused."""
        key = f"key:{code}"
        if ref and (self.db.counters.get(key) or {}).get("holder") == ref:
            return  # already its own: a write that keeps its code writes nothing to the claim
        got = self.db.counters.find_one_and_update(
            {"_id": key}, {"$setOnInsert": {"n": 0, **({"holder": ref} if ref else {})}}, upsert=True)
        holder = got.get("holder")
        if not ref or holder == ref:
            return
        if holder:
            row = self.db.records.get(holder)
            crt = self.record_type(holder.split("/", 1)[0]) if row else None
            cf = crt.code_field if crt else None
            if row and cf and schema.first(row["data"], cf["path"]) == code:  # its holder still holds it
                if refuse:
                    if self._out_of_writers_reach(member, holder):  # a record they do not reach: taken, by whom not said
                        raise Invalid(f"the {schema.mid_sentence(rt.label)} cannot have that code", [f"{f['label']}: {code} is already taken"])
                    raise Invalid(f"the {schema.mid_sentence(rt.label)} cannot have that code", [
                        f"{f['label']}: the {schema.mid_sentence(crt.label)} {self.title(row['data'])} already has the code {code}"])
                return
        self.db.counters.update({"_id": key}, {"$set": {"holder": ref}})

    def _unique_home(self, rt, key) -> str:
        """The type that names the unique key ``key`` first (the top of the chain that has it)."""
        return next((t for t in (*reversed(rt.ancestors), rt.id)
                     if key in getattr(rt if t == rt.id else self.record_type(t), "unique", ())), rt.id)

    def unique_match(self, rt: schema.RecordType, rec: dict, key) -> dict | None:
        """The record that already has ``rec``'s values of the unique key ``key`` (field names: one of
        ``rt.unique``), compared as :meth:`_check_unique` compares them, among the records of the type that names the
        key and every type under it. None: there is none, or a field of the key is empty in ``rec``. ``rec`` itself
        (its id) is never its own match, and neither is a record in a ``gone`` state of its lifecycle (put aside, never in
        use: a discarded draft's value is free again; a record that was in use and is now superseded or withdrawn keeps
        its value). An import finds the record a row is for by it (``importer``)."""
        fs = [rt.field(n) for n in key]
        values = [schema.first(rec, f["path"]) for f in fs]
        if any(v in (None, "", [], {}) for v in values):
            return None
        mine = [_unique_value(v, f) for v, f in zip(values, fs)]
        text = " ".join(str(v) for v, f in zip(values, fs)
                        if isinstance(v, (str, int, float)) and not isinstance(v, bool) and f["type"] != "reference")
        for other in self.records.search(self.family(self._unique_home(rt, key)), text=text or None, limit=None):
            if other.get("id") != rec.get("id") and [_unique_value(schema.first(other, f["path"]), f)
                                                     for f in fs] == mine:
                ort = self.record_type(other.get("resourceType") or "")
                lc = (ort.lifecycle if ort is not None else None) or {}
                if lc.get("gone") and schema.first(other, lc["path"]) in lc["gone"]:
                    continue  # put aside (a discarded draft, never in use): its value is free again
                return other
        return None

    # ------------------------------------------------------------------ the calendar: no member booked twice
    def may_overbook(self, member: dict, rt: schema.RecordType) -> bool:
        """Whether this member may book over another booking (an urgent squeeze-in): a person holding a role the
        booking type's ``[booking] overbook`` names. Nobody, when it names none."""
        roles = set((rt.booking or {}).get("overbook") or [])
        return bool(roles) and member.get("kind") == "person" and not acting.is_model(member) \
            and member.get("status", "active") == "active" \
            and bool(roles & set(self.roles_of(member["id"])))

    def _check_clashes(self, rt: schema.RecordType, rec: dict, member: dict, overbook: str | None) -> list:
        """The clashes this write may make: none, unless the member may book over another booking and says why
        (``overbook``). Called inside the write's transaction, so two people booking the same time are not both told
        it is free."""
        clashes = self.booking_clashes(rt, rec)
        if not clashes:
            return []
        texts = [self._clash_text(c, who) for c, who in clashes]
        if overbook and overbook.strip():
            if not self.may_overbook(member, rt):
                roles = [self.role(r)["name"] for r in (rt.booking or {}).get("overbook") or [] if self._role_known(r)]
                raise Denied(f"{member.get('name') or member.get('id')} may not book over another booking"
                             + (f" (only: {', '.join(roles)})" if roles else "") + ": " + "; ".join(texts))
            return clashes
        hint = (rt.booking or {}).get("overbook_label") if self.may_overbook(member, rt) else ""
        raise Invalid(f"the {schema.mid_sentence(rt.label)} clashes with another booking"
                      + (f": to book it anyway, choose {hint!r} and say why" if hint else ""), texts)

    def _role_known(self, rid: str) -> bool:
        return self.db.roles.exists({"_id": rid})

    def _overbooked(self, rt: schema.RecordType, rec: dict, reason: str) -> dict:
        """The booking with why it was booked over another, and the priority the type gives such a booking."""
        b = rt.booking or {}
        values = {"overbooked": reason.strip()[:500]}
        if b.get("overbook_priority") and "priority" in rt.base_map:
            values["priority"] = b["overbook_priority"]
        return schema.compose(rt, values, self.ref_to_member, rec)

    def _note_overbook(self, member: dict, rt: schema.RecordType, ref: str, clashes: list, reason: str, *,
                       cause: int | None, run_id: str | None) -> int:
        """On the track: who booked whom over which bookings, and why (shown to those who may read the reason)."""
        f = rt.field(((rt.base_map.get("overbooked") or {}).get("fields") or [""])[0])
        return self.track.append(member, "booking.overbooked", ref, cause=cause, run_id=run_id, data={
            "over": [f"{b['type']}/{b['record']['id']}" for b, _ in clashes],
            "with": sorted({who for _, who in clashes}), "reason": reason.strip()[:500],
            "classes": [rt.field_class(f)] if f else [rt.data_class]})

    def _held_time(self, rt: schema.RecordType, rec: dict) -> tuple:
        """What of a booking decides whom it holds and when: its time, its members, whether it still holds them."""
        seen = schema.project(rt, rec, self.member_types())
        return (seen.get("start"), seen.get("end"), sorted(seen.get("with") or []), bool(seen.get("cancelled")),
                schema.is_active(rt, rec))

    @staticmethod
    def booking_span(seen: dict, slot_minutes: int = 15) -> tuple[datetime, datetime] | None:
        """When a booking (as ``schema.project`` reads it through ``Booking``) holds its members: start to end, or one
        slot when it has no end. None when its start is not a time."""
        try:
            start = datetime.fromisoformat(str(seen.get("start") or "")[:16])
        except ValueError:
            return None
        try:
            end = datetime.fromisoformat(str(seen.get("end") or "")[:16])
        except ValueError:
            end = None
        if end is None or end <= start:
            end = start + timedelta(minutes=slot_minutes)
        return start, end

    def slot_minutes(self) -> int:
        return int(((self.pack.calendar if self.pack else None) or {}).get("slot_minutes", 15))

    def booking_clashes(self, rt: schema.RecordType, rec: dict) -> list[tuple[dict, str]]:
        """The other bookings that hold a member this one holds at an overlapping time, as ``(booking, member id)``.
        Only bookings that still hold time count: not cancelled, and active by their type (a finished visit filed
        afterwards clashes with nothing). Records carried over by a pack upgrade are taken as they were."""
        if not rt.is_a("Booking") or getattr(self, "_upgrading", False):
            return []
        seen = schema.project(rt, rec, self.member_types())
        if seen.get("cancelled") or not seen.get("with") or not schema.is_active(rt, rec):
            return []
        span = self.booking_span(seen, self.slot_minutes())
        if span is None:
            return []
        from .engine import bookings
        out = []
        for b in bookings(self, since=(span[0] - timedelta(days=1)).isoformat(timespec="minutes"),
                          until=span[1].isoformat(timespec="minutes")):
            if b["type"] == rt.id and b["record"].get("id") == rec.get("id"):
                continue
            if not schema.is_active(self.record_type(b["type"]), b["record"]):
                continue
            other = self.booking_span(b, self.slot_minutes())
            if other is None or not (other[0] < span[1] and span[0] < other[1]):
                continue
            for who in seen["with"]:
                if who in b["with"]:
                    out.append((b, who))
                    break
        return out

    def _clash_text(self, b: dict, who: str) -> str:
        """Which member is booked when: never whom for (the person booking may not read the other booking)."""
        try:
            name = self.member(who)["name"]
        except Exception:  # noqa: BLE001 - a member since removed is still named by id
            name = who
        start, end = self.booking_span(b, self.slot_minutes())
        return (f"{name} is already booked on {start.strftime('%a %b %d')} from {start.strftime('%H:%M')} to "
                f"{end.strftime('%H:%M')}: choose another time or another member")

    def _as_copied(self, rt, before: dict, after: dict, original: str | None) -> dict:
        """``after``, saying that it is a copy of ``original`` (``schema.COPIED_FROM``) when it is one. Nothing else writes that, changes it or takes
        it away: not a person, not a workflow, not an import. (A pack upgrade carries a record over as it was.)"""
        at = schema.COPIED_FROM
        if original:
            return {**after, at: {"reference": original}}
        if rt.base_field(at) and schema.ref_of(before.get(at)) != schema.ref_of(after.get(at)) and not getattr(self, "_upgrading", False):
            raise Denied(f"{rt.base_field(at)['label']}: Nova writes it when it makes a copy, and nobody else does")
        return after

    def _workflow_fields(self, rt, member: dict, run_id: str | None, before: dict, after: dict) -> None:
        """A field marked ``by = "workflow"`` (stock on hand) changes only in a workflow step: a person who could set it
        directly would make its history, the moves that explain it, untrue."""
        if self._by_workflow(member, run_id):
            return
        for f in rt.fields:
            if f.get("by") == "workflow" and schema.get(before, f["path"]) != schema.get(after, f["path"]):
                raise Denied(f"{f['label']} changes only through a workflow (it is not edited by hand)")
        # a table's columns only a workflow writes (what came in against an order's line): the rows are a person's to
        # add and take out, so by hand each row's values in them stay as they were, in their order, but for a row
        # taken out with them (a row holding none of them may be a new one)
        for t in rt.fields:
            hubs = [c for c in t.get("columns") or [] if c.get("by") == "workflow"]
            if not hubs:
                continue
            held = lambda rec: [w for r in schema.get(rec, t["path"] + ".*") if isinstance(r, dict)  # noqa: E731
                                for w in [tuple(r.get(c["name"]) for c in hubs)] if any(v not in (None, "") for v in w)]
            was = iter(held(before))
            if not all(any(w == v for v in was) for w in held(after)):
                one = len(hubs) == 1
                raise Denied(f"{t['label']}: {' and '.join(c['label'] for c in hubs)} change{'s' if one else ''} only "
                             f"through a workflow ({'it is' if one else 'they are'} not edited by hand)")

    def _moved_fields(self, rt, member: dict, run_id: str | None, before: dict, after: dict, screen=()) -> None:
        """A field marked ``by = "move"`` (a decision a later step makes, and signs) is given by the lifecycle move
        that asks for it, in that move's own write; a workflow step or an import may write it too. A new record or a
        plain edit that changes it is refused, so what a signed move decided stays as it was signed. ``screen``: the fields a way
        out of its workflow asked of whoever takes it."""
        decided = schema.decided_by_move(rt)
        if not decided or self._by_workflow(member, run_id) or getattr(self, "_upgrading", False):
            return
        old = schema.first(before, rt.lifecycle["path"]) if before else None
        new = schema.first(after, rt.lifecycle["path"])
        t = rt.transition(old, new) if before and old != new else None
        said = lambda rec, path: [v for v in schema.get(rec, path) if v not in (None, "", [], {})]
        for n, moves in decided.items():
            f = rt.field(n)
            if said(before, f["path"]) != said(after, f["path"]) and not (t and n in t["asks"]) and n not in screen:
                raise Invalid(f"{f['label']} is given by the move that asks for it ({' or '.join(moves)}), not "
                              f"written by hand")

    def _check_number_kept(self, rt, before: dict | None, after: dict) -> None:
        """A type's own number (``[number]``) is the hub's to give, once: nobody writes it (no person, workflow or
        import), it never changes once given, and a record numbered by its date keeps that date. So no number is ever
        skipped or given twice. Records carried over by a pack upgrade are taken as they were."""
        n = rt.number
        if not n or getattr(self, "_upgrading", False):
            return
        had = schema.first(before, n["path"]) if before else None
        if schema.first(after, n["path"]) != had:
            raise Invalid(f"{rt.field(n['field'])['label']}: Nova gives {schema.a_an(schema.mid_sentence(rt.label))} its number"
                          + (f" ({had}), and it is not changed" if had else ", and nobody writes it"))
        df = rt.field(n["date"]) if n["date"] else None
        if had and df and schema.number_reads_date(n["pattern"]) \
                and _day(schema.first(before, df["path"])) != _day(schema.first(after, df["path"])):
            raise Invalid(f"{df['label']}: {had} is numbered by its date, which it keeps")
        if had and n.get("scope") and self._number_scope(rt, before) != self._number_scope(rt, after):
            raise Invalid(f"{rt.field(n['scope'])['label']}: {had} is numbered in its "
                          f"{rt.field(n['scope'])['label'].lower()}'s series, which it keeps")

    def _take_number(self, rt, before: dict | None, after: dict) -> dict:
        """``after`` with its number, when this write is the one that numbers it: the write that makes it, or, for a
        type that numbers its records in some states (``when``), the write that moves it into one. The number is the
        next in its series (a year's, for a pattern with {year}), taken in this write's transaction: a write undone
        gives it back. The series is the numbering type's, which the types under it share; a scoped type's is its
        scope record's (``[number] scope``), each counting from 1."""
        n = rt.number
        if not n or getattr(self, "_upgrading", False) or schema.first(after, n["path"]):
            return after
        if n["when"]:
            state = schema.first(after, rt.lifecycle["path"])
            if state not in n["when"] or before is not None and schema.first(before, rt.lifecycle["path"]) == state:
                return after
        elif before is not None:
            return after
        df = rt.field(n["date"]) if n["date"] else None
        d = _day(schema.first(after, df["path"])) if df else None
        if d is None and schema.number_reads_date(n["pattern"]):
            raise Invalid(f"to number {schema.a_an(schema.mid_sentence(rt.label))}, fill in {df['label'] if df else 'its date'}")
        series = schema.number_series(n["pattern"], d)
        root = self.root_of(rt)  # the type that numbers: the types under it number in its series
        scope = self._number_scope(rt, after)
        if n.get("scope") and not scope:
            raise Invalid(f"to number {schema.a_an(schema.mid_sentence(rt.label))}, fill in {rt.field(n['scope'])['label']}")
        name = f"number:{root}:{scope + ':' if scope else ''}{series}"
        if not self.db.counters.exists({"_id": name}):  # a series goes on after the numbers its records already carry
            head = series.partition("{seq}")[0]
            top = 0
            for row in self.db.records.find({"type": {"$in": self.family(root)},
                                             f"data.{n['path']}": {"$regex": "^" + re.escape(head)}},
                                            fields=["type", "data"]):
                if scope and self._number_scope(self.record_type_for_reading(row["type"]), row["data"]) != scope:
                    continue
                top = max(top, schema.number_in_series(series, schema.first(row["data"], n["path"])) or 0)
            if top:
                self.db.counters.replace({"_id": name, "n": top})
        return schema.put(after, n["path"], schema.render_number(n["pattern"], d, self.db.next_seq(name)))

    def state_move_refusal(self, rt, ref: str, t: dict, after: dict, run_id: str | None) -> str | None:
        """Why a move of a record whose type names its workflow is refused, or None. That workflow alone moves its
        state while a run of it walks the record: its own run, or a person or another workflow's run (an import, the
        portal, a review revising the documents it names) only through a move the run is waiting on now (a wait whose
        ``until`` holds of the record as moved, or a state the open step lists in ``moves``). A correction open from
        every state (``from = ["*"]``, entered in error) stays anyone's who may write the record.

        When no run of it walks the record (one filed or approved before its type named a workflow, or one whose
        run is over), the record is moved as any record is, and its workflow picks it up where it lands
        (``_owner_follows_move``); a run moving it then must be about what the record is about
        (``_unwalked_move_refusal``)."""
        owner = (rt.workflow or {}).get("id")
        if not owner or "*" in t["from"]:
            return None
        label = schema.mid_sentence(rt.label)
        walked = self.db.runs.find_one({"workflow_id": owner, "record": ref, "status": "running"}, fields=["id"])
        run = self.db.runs.get(run_id) if run_id else None
        if run and run["workflow_id"] == owner and run.get("record") == ref:
            return None
        if not walked:
            return self._unwalked_move_refusal(rt, ref, after, run) if run else None
        how = self.state_move_waited_on(rt, ref, after, t["to"])
        if how == "step" and run:  # the move a person's step makes is that person's: no other run makes it
            return f"only its own workflow moves the {label}'s {rt.lifecycle.get('field')}, not another workflow"
        if how:
            return None
        if run:
            return f"only its own workflow moves the {label}'s {rt.lifecycle.get('field')}, not another workflow"
        return (f"the workflow makes this move itself, so nobody moves it to "
                f"“{rt.state_label(t['to'])}” by hand now")

    def move_not_open_yet(self, rt, t: dict, rec: dict, member: dict | None, run_id: str | None) -> str | None:
        """Why a person may not make a move yet, or None: a move with ``opens`` waits for a time the record keeps (a
        visit's check-in from two hours before it is booked for, a no-show only once that time has come). A workflow or
        an import moves it whenever it must."""
        if not t.get("opens") or (member is not None and self._by_workflow(member, run_id)):
            return None
        at = schema.opens_at(rt, t, rec)
        if at is None or self.engine.now() >= at:
            return None
        return (f"{t['label']} opens at {at.strftime('%H:%M')} on {at.strftime('%Y-%m-%d')}: "
                f"not before then")

    def _unwalked_move_refusal(self, rt, ref: str, rec: dict, run: dict) -> str | None:
        """A run moving a record its type's workflow is not walking (a review opening a document approved before the
        upgrade, a renewal closing the order it replaces): only one about the same subject as the record, when the
        record is about one (a renewal run never moves another client's order)."""
        about = self.subject_of({**rec, "resourceType": rt.id, "id": ref.split("/", 1)[1]})
        if not about or about == ref:
            return None
        mine = run.get("subject")
        if not mine and "/" in str(run.get("record") or ""):
            got = self.records.read(*run["record"].split("/", 1))
            mine = self.subject_of(got) if got else None
        if mine != about:
            return f"this {schema.mid_sentence(rt.label)} is about someone else than the work moving it"
        return None

    def state_move_waited_on(self, rt, ref: str, after: dict, new: str) -> str | None:
        """Whether the open run of the type's workflow about ``ref`` is waiting on the record moving to ``new``: how
        ("until", a wait that then goes on; "moves", a state the open step lets people move it to; "step", the state
        the open person's step makes with its ``state``, so the move does that step), or None."""
        from . import expr
        owner = (rt.workflow or {}).get("id")
        field = (rt.lifecycle or {}).get("field")
        for run in self.db.runs.find({"workflow_id": owner, "record": ref, "status": "running"}):
            try:
                wf = self.workflow_of(run)[0]
            except NotFound:
                continue
            for s in wf.steps:
                st = (run["steps"].get(s.id) or {}).get("state")
                if st not in ("active", "waiting"):
                    continue
                if s.kind == "wait" and s.until and field and not s.for_each:
                    moved = person_paths.People(self).reading({**after, field: new}, rt)
                    try:
                        if expr.holds(s.until, {**run["ctx"], "record": moved}):
                            return "until"
                    except Exception:  # noqa: BLE001 - a wait that cannot be read waits on nothing
                        pass
                if new in s.moves:
                    return "moves"
                if st == "active" and self.step_makes_move(s, new) and not s.for_each:
                    return "step"
        return None

    def record_workflow(self, rt) -> str | None:
        """The workflow walking records of ``rt`` now: the one its type names, once that workflow's active version is
        about ``rt`` and does not start itself on ``rt``'s record events. Until then (a module upgrade whose new
        type is approved before its new workflow) the older version goes on starting itself, and nothing else
        starts it."""
        wid = (rt.workflow or {}).get("id")
        if not wid:
            return None
        try:
            wf = self.workflow(wid)[0]
        except NotFound:
            return None
        event = wf.event or ""
        # about the type or one above it (a workflow about an abstract type walks each type under it), and not one
        # that starts itself on the record events of the type or of one above it (as one that gives way here does not)
        if not (wf.record and rt.is_a(wf.record)) \
                or (event.startswith("record.") and rt.is_a(event.rpartition(":")[2]) and not self.runs_instead(rt, wid)):
            return None
        return wid

    def _owner_follows_move(self, rt, ref: str, rec: dict, member: dict, run_id: str | None, t: dict,
                            cause: int) -> None:
        """The record moved: its own workflow's open run follows, in this same transaction, so the record's state and
        the run's step change together or not at all (never the savepoint that lets a run that cannot go on fail
        alone). A move its run made itself needs nothing more. Otherwise (a person, another workflow's run):

        - a correction open from every state (entered in error), or a move to a state that only a correction leaves
          (cancelled), that no wait of the run was waiting for, stops the open run (``run.stopped``): nothing is
          left to do (a run that waits for it, a visit's no-show, goes on to its own ending);
        - else the run takes the step the move finished (a wait's ``until``);
        - and when no run of its workflow is walking it now but the type's ``when`` holds of where it is (a record
          sent back and revised, or one filed before its type named a workflow), or it was pulled back, its workflow
          starts about it again: every pass of a lifecycle that loops is walked."""
        owner = rt.workflow["id"]
        if run_id:
            run = self.db.runs.get(run_id)
            if run and run["workflow_id"] == owner and run.get("record") == ref and run["status"] == "running":
                return  # its own run moved it; a run cancelled part way (its abandoned move) is walked on below
        how = self.state_move_waited_on(rt, ref, rec, t["to"])
        closing = not any(t["to"] in x["from"] for x in rt.lifecycle["transition"]
                          if "*" not in x["from"] and not x.get("entry") and not x.get("pull_back"))  # a workflow starting again is no way on
        runs = [r["id"] for r in self.db.runs.find({"workflow_id": owner, "record": ref, "status": "running"},
                                                   fields=["id"])]
        walked = bool(runs)
        if how == "step" and self._step_by_move(rt, ref, rec, member, t, cause):
            runs = []  # the move was the step: its run has gone on from it
        if runs and how not in ("until", "step") and ("*" in t["from"] or closing):
            why = f"moved to {schema.mid_sentence(rt.state_label(t['to']))}" + (" (a correction)" if "*" in t["from"] else "")
            for r in runs:
                self.engine.stop(member, r, why, cause)
            return
        for r in runs:
            if how == "moves":  # a move its open step let through: the step it finished, or one it made moot
                self.engine.follow_let_through(member, r, t["to"], cause)
            self.engine.advance(r, cause)
        if walked:
            return  # a run walked it when it moved: that run's own end walks the next pass, if any (``_re_enter``)
        rec = self.records.read(*ref.split("/", 1)) or rec  # as it is now, not as the move wrote it
        back = self._back_at(rt, owner, t, rec)   # (pulled back by a way of the workflow's own, it goes on there whatever ``when`` says of a new one)
        if getattr(self, "_upgrading", False) or self.record_workflow(rt) != owner \
                or not (back and t.get("pull_back")) and schema.starts_workflow(rt, rec) != owner \
                or self.db.runs.find_one({"workflow_id": owner, "record": ref, "status": "running"}, fields=["id"]):
            return
        starter = member if member.get("kind") in ("person", "agent", "service") else \
            {"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"}
        last = self.db.runs.find_one({"workflow_id": owner, "record": ref}, sort=RUNS_NEWEST,
                                     fields=["id"])
        self.engine.start(starter, owner, record=ref, cause=cause, via_automation=True, on_create=True,
                          previous=last["id"] if last else None, at_state=back)

    def _others_follow_move(self, rt, ref: str, member: dict, run_id: str | None, to: str, cause: int) -> None:
        """The record moved: every other run about it (not its own workflow's, not the run that moved it, such as a
        review the clock started) withdraws its open task or decision whose ``when`` no longer holds of the record
        as it is now, and goes on without it: a document made obsolete is not reviewed. Each in a savepoint, like a
        wait woken by the write: a run that cannot go on never fails the move."""
        owner = (rt.workflow or {}).get("id")
        for r in self.db.runs.find({"record": ref, "status": "running"}, fields=["id", "workflow_id"]):
            if r["workflow_id"] == owner or r["id"] == run_id or r["id"] in self.engine._advancing:
                continue
            try:
                with self.db:
                    if self.engine.follow_let_through(member, r["id"], to, cause, companion=True):
                        self.engine.advance(r["id"], cause)
            except Exception as exc:  # noqa: BLE001
                self.track.append({"id": "engine", "kind": "automation"}, "run.stuck", r["id"], cause=cause,
                                  data={"error": str(exc)})

    @staticmethod
    def _filed_before_lifecycle(rt, after: dict, new):
        """A record filed before its type had a lifecycle has no state: it is in the type's first state, and is
        written with it the next time it is changed (a module upgrade's migration, record by record, idempotent)."""
        first = rt.lifecycle["initial"]
        if new is None:
            return first, schema.put(after, rt.lifecycle["path"], first), first
        return first, after, new

    def _owner_picks_up(self, rt, ref: str, rec: dict, member: dict, cause: int, *, before: dict | None = None) -> None:
        """A record filed before its type named a workflow (or before the version that walks it was approved), changed
        now, is picked up by that workflow where it is: the module upgrade's migration, done record by record as each
        is next written. It starts only where the type's ``when`` holds, nothing of its workflow is open about it and
        the active version has never walked it, so it is idempotent; it is retried on every write until it starts; and
        a start that fails is noted on the track (``trigger.failed``) without failing the write."""
        owner = rt.workflow["id"]
        if getattr(self, "_upgrading", False) or self.record_workflow(rt) != owner:
            return
        if not self._pick_up(rt, ref, rec, member, cause) and before is not None:
            self._start_again(rt, ref, before, rec, member, cause)

    def _start_again(self, rt, ref: str, before: dict, rec: dict, member: dict, cause: int) -> bool:
        """A write that did not move the record made its type's ``workflow.again`` hold (a lab correcting a result
        already reviewed): its workflow starts about it again, from where it is, unless a run of it walks it now.
        A start that fails is noted (``trigger.failed``) in a savepoint of its own, as a pick-up's is."""
        owner = rt.workflow["id"]
        if schema.starts_again(rt, before, rec) != owner or self._governed(rt, rec) \
                or self.db.runs.find_one({"workflow_id": owner, "record": ref, "status": "running"}, fields=["id"]):
            return False
        last = self.db.runs.find_one({"workflow_id": owner, "record": ref}, sort=RUNS_NEWEST,
                                     fields=["id"])
        starter = member if member.get("kind") in ("person", "agent", "service") else \
            {"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"}
        try:
            with self.db:
                self.engine.start(starter, owner, record=ref, cause=cause, via_automation=True, on_create=True,
                                  previous=last["id"] if last else None)
            return True
        except Exception as exc:  # noqa: BLE001
            self.track.append(starter, "trigger.failed", ref, cause=cause,
                              data={"workflow": owner, "error": f"starting it again: {exc}"})
            return False

    def _pick_up(self, rt, ref: str, rec: dict, member: dict, cause: int | None, again: bool = False) -> bool:
        """Start the workflow ``rt`` names about ``ref`` where it is, if its ``when`` holds, nothing of it is open
        about the record and its active version has never walked it (idempotent). A record in a state where the
        workflow starts (its start edge's) is walked from the start edge; one in a state with work of its own is taken
        up in that state, with its work, not sent back to the start; one in a locked state the workflow has no work in
        is left as it is (a type that starts naming a workflow moves no signed record). A start that fails is noted
        (``trigger.failed``) in a savepoint of its own. ``again``: also where this version walked it before (a record restored).
        Whether it started."""
        owner = rt.workflow["id"]
        if schema.starts_workflow(rt, rec) != owner or self._governed(rt, rec):
            return False
        last = self.db.runs.find_one({"workflow_id": owner, "record": ref}, sort=RUNS_NEWEST,
                                     fields=["id", "status", "version"])
        wf, row = self.workflow(owner)
        if last and (last["status"] == "running" or not again and last["version"] >= row["version"]):
            return False
        at = None
        takes = self.engine.takes_up_in(wf, rt)
        from .states import no_edge_leaves
        if takes is not None:
            state = schema.first(rec, rt.lifecycle["path"])
            if state not in takes[0]:
                if state in takes[1]:
                    at = state
                elif state in no_edge_leaves(wf.shape or {}) or state in (rt.lifecycle.get("locked") or []):
                    return False  # no edge leaves it, or a locked state it has no work in: kept as it is
        starter = member if member.get("kind") in ("person", "agent", "service") else \
            {"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"}
        try:
            with self.db:  # a savepoint: a record its workflow cannot pick up is still written
                self.engine.start(starter, owner, record=ref, cause=cause, via_automation=True, on_create=True,
                                  previous=last["id"] if last else None, at_state=at)
            return True
        except Exception as exc:  # noqa: BLE001
            self.track.append(starter, "trigger.failed", ref, cause=cause,
                              data={"workflow": owner, "error": f"picking it up: {exc}"})
            return False

    WALKED = "records_walked"  # setting: {type id: "workflow@version" whose sweep over the type's records is done}

    def walk_unwalked(self, actor: dict | None = None) -> dict:
        """Every record of a type whose workflow walks it now (``record_workflow``) that nothing walks yet (filed or
        approved before its type named a workflow, a locked one included) is picked up where it is (``_pick_up``),
        not only when it is next written: run in the transaction of an upgrade (``upgrades.one_step``), and when a type or a
        workflow is approved and when the hub opens, outside any other transaction, a batch per transaction. Each type's sweep is done once per version of its workflow
        (``records_walked``), and a sweep cut short goes on next time (a record already walked is skipped)."""
        if self.db.in_transaction() and not self._in_step:
            raise RuntimeError("the sweep runs in batches, each its own transaction: call this outside one")
        member = {"id": "hub", "kind": "automation", "name": "Nova"}
        started: dict[str, int] = {}
        self.give_workflows()
        for rt in self.record_types().values():
            owner = (rt.workflow or {}).get("id")
            if not owner or not rt.lifecycle or self.record_workflow(rt) != owner:
                continue
            chosen = [owner, *(self._scope_choices(rt, {})[0] if schema.scope_of(rt) else [])]  # the scope's too
            chosen += sorted(self.carried_workflows(rt) - set(chosen))  # and each its records go on with
            mark = ";".join(f"{w}@{self.workflow(w)[1]['version']}" for w in dict.fromkeys(chosen)
                            if self._active_workflow(w) is not None)
            if (self.db.get_setting(self.WALKED) or {}).get(rt.id) == mark:
                continue
            recs = self.records.search(rt.id, limit=None)
            for i in range(0, len(recs), self.UPGRADE_BATCH):
                def batch(chunk=recs[i:i + self.UPGRADE_BATCH]):
                    n = 0
                    for rec in chunk:
                        if schema.scope_of(rt) and not (rec.get("meta") or {}).get("workflow"):
                            # filed before its type's workflow was chosen by a scope: it follows that choice now, if
                            # its workflow has a state for where the record is, else the default it has been walked by
                            new = self._chosen_workflow(rt, rec)
                            state = schema.first(rec, rt.lifecycle["path"])
                            if new != owner and not schema.sealed(rt, state) \
                                    and not self._hand_over_refusal(rt, rec, new):
                                self._hand_over(member, rt, f"{rt.id}/{rec['id']}", rec, owner, new, None)
                            else:
                                self.records.pin(rt.id, rec["id"], owner)
                            rec = self.records.read(rt.id, rec["id"])
                        as_is = self.type_for(rt, rec)
                        if (rec.get("meta") or {}).get("workflow") not in (None, as_is.workflow["id"]):
                            self.records.pin(rt.id, rec["id"], as_is.workflow["id"])  # the one it carried was taken away
                        if self.record_workflow(as_is) == as_is.workflow["id"]:
                            n += self._pick_up(as_is, f"{rt.id}/{rec['id']}", rec, member, None)
                    return n
                got = batch() if self._in_step else self.db.atomic(batch)
                if got:
                    started[rt.id] = started.get(rt.id, 0) + got
            self.db.atomic(lambda: self.db.set_setting(self.WALKED, {**(self.db.get_setting(self.WALKED) or {}),
                                                                     rt.id: mark}))
            if started.get(rt.id):
                self.track.append(member, "organization.records_walked", f"type:{rt.id}",
                                  data={"workflow": mark, "started": started[rt.id], "after": (actor or {}).get("id")})
        return started

    def _by_workflow(self, member: dict, run_id: str | None) -> bool:
        return member.get("kind") == "automation" or run_id is not None

    def _write_version(self, rt: schema.RecordType, rec: dict, member: dict, run_id: str | None, *,
                       comment: str | None = None, authors: list[str] | None = None, commented: bool = False,
                       comment_links: list[dict] | None = None, version: int | None = None, limits: bool = True) -> None:
        """A version of the record, the next one (``version``: the number of the first, for one whose history goes on from elsewhere). ``comment``: what the change was, in words (``comment_links``: the keys in it that the history
        links, as ``keylinks.clean`` keeps them for the words as stored); ``authors``: everyone who wrote it,
        when several people wrote it together (a live editing session), besides the member who saved it.
        ``commented``: the save only added comments in its file (``may_comment``): its member wrote none of the
        record (``Owners.writers_of``), so a review that is "not by the record's editors" still lets them approve it.
        ``limits``: who may see it, where its own fields say so, is its limit from now on (``limit_as_said``); False where the caller does that
        once the write is on the track."""
        ref = f"{rt.id}/{rec['id']}"
        version = version or (self.db.record_versions.max("version", {"type": rt.id, "id": rec["id"]}) or 0) + 1
        row = {"_id": f"{ref}@{version}", "type": rt.id, "id": rec["id"], "version": version, "data": rec,
               "refs": _refs_in(rec), "actor": member.get("id", ""), "run_id": run_id, "at": utcnow()}
        if comment and comment.strip():
            row["comment"] = comment.strip()[:500]
            if links := keylinks.clean(row["comment"], keylinks.shift(comment_links, -(len(comment) - len(comment.lstrip())))):
                row["comment_links"] = links
        if authors:
            row["authors"] = list(dict.fromkeys(authors))
        if commented:
            row["commented"] = True
        via = getattr(getattr(self, "engine", None), "_via", None) if run_id else None
        if via and via[0] == run_id and via[1] is not None:
            row["via"] = via[1]  # the event that set this automation going: ``writers_of`` finds whose action it was
        self.db.record_versions.insert(row)
        if any(f["type"] == "markdown" for f in rt.fields):
            self._retitle(rt, rec)
        self._relink(rt, rec)
        self._renamed(rt, rec, version)
        if limits:
            self.limit_as_said(member, rec)

    def _write_first_versions(self, made: list[tuple[schema.RecordType, dict]], member: dict) -> None:
        """``_write_version`` of several records just made, in one write for them all: of types whose records hold no formatted text,
        which Nova itself makes (nova/definition_records.py)."""
        at = utcnow()
        self.db.record_versions.insert_many([
            {"_id": f"{rt.id}/{rec['id']}@1", "type": rt.id, "id": rec["id"], "version": 1, "data": rec, "refs": _refs_in(rec),
             "actor": member["id"], "run_id": None, "at": at} for rt, rec in made])
        self.db.links.insert_many([
            {"_id": f"{ref}|{rel}|{to}", "from_ref": ref, "rel": rel, "to_ref": to}
            for rt, rec in made for ref in [f"{rt.id}/{rec['id']}"] for rel, to in sorted(set(schema.links(rt, rec)))])

    def _renamed(self, rt: schema.RecordType, rec: dict, version: int) -> None:
        """When a record is made, or what people name it by changes (its own number, given when it reaches a numbering
        state; its identifier, a document's number), the records whose text names it so ([[DOC-7]], [[SOP-014]]) link
        afresh: to it, or no longer."""
        from .records import fold
        ref = f"{rt.id}/{rec['id']}"
        names = set(self.names_of(rt, rec))
        if version > 1:
            if not rt.number and not rt.key_from and not any(f.get("identifier") for f in rt.fields):
                return  # its key stays what it was given
            prev = self.db.record_versions.get(f"{ref}@{version - 1}")
            before = set(self.names_of(rt, (prev or {}).get("data") or {}))
            if before == names:
                return
            names |= before
        keys = sorted({fold(n).strip() for n in names} - {""})
        sources = {m["from_ref"] for m in self.db.mention_names.find({"key": {"$in": keys}})} - {ref} if keys else set()
        for src in sorted(sources):
            ot, oid = src.split("/", 1)
            ort, other = self.record_type_for_reading(ot), self.records.read(ot, oid)
            if ort is not None and other:
                self._relink(ort, other)

    def _retitle(self, rt: schema.RecordType, rec: dict) -> None:
        """Keep the title index; when a record gets a new title (or is created), the records that name the old title
        or the new one link afresh."""
        from .records import fold
        ref = f"{rt.id}/{rec['id']}"
        if self.deleted_mark(rec):
            return
        kin = self._titled_family(rt, skip=ref)
        key = fold(self.title_to_match(rec)).strip()
        row = self.db.titles.get(ref)
        before = row["key"] if row else None
        if before == key:
            return
        self.db.titles.replace({"_id": ref, "type": rt.id, "key": key})
        names = [k for k in (before, key) if k]
        for m in self.db.mention_names.find({"type": {"$in": kin}, "key": {"$in": names}}):
            if m["from_ref"] != ref:
                ot, oid = m["from_ref"].split("/", 1)
                ort, other = self.record_type_for_reading(ot), self.records.read(ot, oid)
                if ort is not None and other:
                    self._relink(ort, other)

    def _relink(self, rt: schema.RecordType, rec: dict) -> None:
        """The record's links, from what it holds now: its references, and the ``[[...]]`` in its formatted text.
        The titles it names are kept too, so that a record given one of those titles later links back."""
        from .records import fold
        ref = f"{rt.id}/{rec['id']}"
        if self.deleted_mark(rec):
            return self._out_of_indexes(ref)
        self.db.links.delete({"from_ref": ref, "hand": {"$ne": True}})  # links made by hand are not in the record
        self.db.links.insert_many([{"_id": f"{ref}|{rel}|{to}", "from_ref": ref, "rel": rel, "to_ref": to}
                                   for rel, to in sorted(set(schema.links(rt, rec)) | set(self.mention_links(rt, rec)))])
        self.db.mention_names.delete({"from_ref": ref})
        self.db.mention_names.insert_many([
            {"_id": f"{ref}|{key}", "from_ref": ref, "type": rt.id, "key": key}
            for key in sorted({fold(t).strip() for t in self.mention_targets(rt, rec)
                               if not t.startswith("work:") and not schema.REF_TEXT.fullmatch(t)} - {""})])

    def _made_by_its_workflow(self, member: dict, rt, run_id: str | None) -> bool:
        """Whether a record of a type that names its ``made_by`` workflow may be made now: by a step of a run of that
        workflow, not of any other (a template's copy, a ``record.create`` of another workflow), or by the organization's
        own automation outside any run (an import)."""
        if run_id:
            row = self.db.runs.get(run_id)
            return bool(row) and row.get("workflow_id") == rt.made_by["workflow"]
        return member.get("kind") == "automation"

    @gates.once()
    def create_record(self, member: dict, rtype: str, data: dict, *, cause: int | None = None,
                      run_id: str | None = None, overbook: str | None = None, start_workflow: bool = True,
                      inputs: dict | None = None, origin: dict | None = None, imported: dict | None = None,
                      authors: list[str] | None = None, as_it_was: bool = False, limit: list[str] | None = None,
                      sent_about: list[str] | None = None, copied_from: str | None = None) -> dict:
        """A new record, by whoever is on the type's Create list, with or without Edit; what is given with it (its files, links, rows and
        owner) is part of making it.

        One made in a state other than its first, and not one its lifecycle ``starts``, is asked all the move that leads there
        asks (``_made_by_move``, ``_ask_move``), whoever makes it. ``as_it_was``: it is not, for it is what Nova itself writes, as somebody
        else said it already (what a module ships); no request and no workflow ever gives it.

        ``authors``: whose writing the record is made from (a workflow that makes a copy of what they wrote names
        them), kept on its first version beside whoever made it, so a two-person rule over it still counts them (a name that is no member is left out).

        ``overbook``: for a booking, why it is booked over another one (a member the type lets do so); it is kept
        on the booking and on the track.

        A type that names its ``workflow`` has that workflow start about the new record, in the same step (whoever
        creates it, however: a form, the calendar, the API, another workflow), with ``inputs`` as its start form;
        its record's lifecycle state is then where that work is. ``start_workflow=False``: the run making it is that
        workflow's own. Made by a run's step (``run_id``), the workflow started on it is that run's child, and
        ``origin`` (``{step, edge}``) says which step, on which edge, made it. ``imported`` (``{import, row}``): an
        import made it, from that row of its file (``importer``); its event says so.

        ``limit``: a space that a person makes on its page is private from the start: who may see it, each ``member:<id>`` or ``group:<id>``
        (``_limit_as_made``). ``sent_about``: the records that somebody outside sent this about (``portal.sent_about``): it starts with their
        limits (``limit_as``). ``copied_from``: the record it is a copy of, which its page links to ("Copied from"). Whatever makes a copy says so
        here. A copy is of the contents alone: no limit comes with it, and where it is kept says who may see or change it."""
        rt = self._creatable(rtype)
        if why := self.automation_refusal(rt, member, run_id):
            raise Denied(why)
        rtype = rt.id   # (asked for by the id it had before a module renamed it: one of the type it is now)
        if rt.made_by and not self._made_by_its_workflow(member, rt, run_id):  # only its workflow makes one
            one = schema.a_an(schema.mid_sentence(rt.label))
            raise Denied(f"{one[0].upper()}{one[1:]} is made by a workflow, not by hand: {rt.made_by['says']}")
        self._check_view_write(member, rt, None, data)   # a view: its space, or the lists
        data = self._view_named(rt, data)
        if member.get("kind") != "automation" and not is_view_type(rt):
            self.require_writer(member, rtype, f"make {self.records_words(rtype)}", run_id=run_id, action="create")   # (anywhere: what is given may not say yet where it is kept)
        data = schema.exact(rt, limitsmod.not_said_in(rt, dict(data)))  # its decimals exact, at their places
        if member.get("kind") == "person" and run_id is None and not imported and not authors:
            kf = rt.base_field("keeper")  # a keeper left empty, where the type says it starts as whoever makes the record
            if kf and kf.get("form_default") == "me" and schema.first(data, kf["path"]) in (None, "", []):
                data = schema.put(data, kf["path"], member["id"])  # whichever way it was made: the form, the API, a tool
        data = self.references_held(rt, data)  # its references held as {reference}, whoever wrote them
        data = specifications.names_what_is_to_come(self, rt, data) if rt.space else data
        data = self.owner_follows_parent(rt, None, data)  # a page under a page is owned by it
        data = self._fill_from_files(rt, None, data, self._file_words(rt, data))
        # where the workflow it will follow has states of its own, the record is made by the type as it has them (``takes_states``)
        rt = self.as_held(rt, {"resourceType": rtype, **data, "meta": {"workflow": self._chosen_workflow(rt, {"resourceType": rtype, **data})}})
        lc, made = rt.lifecycle, None   # ``made``: the move that leads to the state it is made in, which is asked of whoever makes it
        if lc and lc.get("initial"):
            st = schema.first(data, lc["path"])
            if st is None:
                data = schema.put(data, lc["path"], lc["initial"])
            elif st != lc["initial"] and st not in (lc.get("starts") or ()) and not as_it_was and not getattr(self, "_upgrading", False):
                follows = self._chosen_workflow(rt, {"resourceType": rtype, **data})   # its moves are those of the workflow it will follow
                made = self._made_by_move(member, self.type_for(rt, {"resourceType": rtype, **data, "meta": {"workflow": follows}}), st, run_id)
        self._check_number_kept(rt, None, data)
        if member.get("kind") != "automation":  # an import brings a record in as it was; nobody else stamps one
            self._check_stamps_kept(rt, {}, data)
        data = self._as_copied(rt, {}, data, copied_from)
        self._workflow_fields(rt, member, run_id, {k: v for k, v in data.items() if copied_from and k == schema.COPIED_FROM}, data)
        self._moved_fields(rt, member, run_id, {}, data)
        data = visibility.guard_write(self, member, rt, None, data)  # a field of a class they may not write
        if made and not any(schema.first(data, rt.field(n)["path"]) for n in made.get("stamp", ())):   # (what a workflow brings with its own keeps them)
            data = self.stamped(rt, made, data, member)
        over = overbook.strip() if overbook and overbook.strip() and rt.is_a("Booking") else None
        if over and self.may_overbook(member, rt):
            data = self._overbooked(rt, data, over)
        self._check_reach_create(member, rt, data)
        if member.get("kind") != "automation" and not is_view_type(rt):   # and there, now that it says where that is
            self.require_writer(member, rtype, f"make {self.records_words(rtype)} there", run_id=run_id, action="create", at={"resourceType": rtype, **data})
        self._check_refs_readable(member, rt, {"resourceType": rtype, **data}, None)
        self._check_people_named(member, rt, data, None, run_id)
        self._check_record(rt, {"resourceType": rtype, **data}, member=member)
        named = self._check_files_named(member, data, None)
        if not as_it_was and not getattr(self, "_upgrading", False):   # the start of its workflow, before anything is written
            self.require_start_gates(member, rt, {"resourceType": rtype, **data}, run_id, not start_workflow)
        private = self._limit_as_made(member, rt, limit) if limit is not None else None
        with self.db:  # the clash check and the write are one step: two people booking one time are never both told yes
            born = schema.first(data, lc["path"]) if lc else None
            if born is not None and born != lc.get("initial"):  # made in a state: a move as much as any other
                self._no_model_into_force(rt, None, born)
            data = self._take_number(rt, None, data)
            data = self._ranked_last(rt, data)
            data = self._pinned(rt, None, data)
            if rt.owner and not rt.part_of and (deep := self.too_deep(rt, {"resourceType": rtype, **data})):
                raise Invalid(deep)
            self._check_package_lock(rt, None, data, member, run_id)
            self._check_unique(rt, {"resourceType": rtype, **data}, None, member)
            data = self._with_code(rt, data)
            if rt.code_field and not data.get("id") and schema.first(data, rt.code_field["path"]):
                data = {**data, "id": new_id()}  # the claim on its code names the record that will hold it
            self._check_key_code(rt, {"resourceType": rtype, **data}, None, member)
            self._scoped_key(rt, data)
            if data.get("id"):
                self._check_id_free(rt, str(data["id"]), member)
            clashes = self._check_clashes(rt, {"resourceType": rtype, **data}, member, over)
            follows = self._chosen_workflow(rt, {"resourceType": rtype, **data})  # its scope's choice, kept with it
            rank = self.last_under(rt, data)   # last, where somebody has put its parent's records in order
            rec = self.records.create(rtype, data, **({"workflow": follows} if follows else {}),
                                      **self._with_first(rt, {"resourceType": rtype, **data}, member, cause, run_id),
                                      **self._with_reporter(rt, {"resourceType": rtype, **data}, member, cause, run_id),
                                      **({"rank": rank} if rank else {}))
            for blob in named:
                self.db.note_file(blob, records=f"{rtype}/{rec['id']}")
            self._write_version(rt, rec, member, run_id, authors=[a for a in (authors or []) if self.db.members.get(a)] or None, limits=False)
            ev = self.track.append(member, "record.created", f"{rtype}/{rec['id']}", cause=cause, run_id=run_id,
                                   data={"subject": self.subject_of(rec), "summary": self.title_for_the_record(rec),
                                         **({"key": rec["meta"]["key"]} if (rec.get("meta") or {}).get("key") else {}),
                                         **({"import": imported} if imported else {})})
            self.limit_as_said(member, rec, cause=ev)
            if private:
                self.write_limit(member, f"{rtype}/{rec['id']}", limitsmod.SEE, *private, cause=ev)
            if sent_about:
                self.limit_as(f"{rtype}/{rec['id']}", sent_about, cause=ev)
            if made:   # asked of the record as it is kept, its writer with it, before anything follows from it: refused, none of it was
                its = self.type_for(rt, rec)
                self._ask_move(member, its, f"{rtype}/{rec['id']}", made, schema.put(dict(rec), lc["path"], lc["initial"]), rec, dict, run_id=run_id)
                self._check_said_why(its, (lc["initial"], born), rec, None, member, run_id)
            if clashes:
                ev = self._note_overbook(member, rt, f"{rtype}/{rec['id']}", clashes, over, cause=ev, run_id=run_id)
            self.engine.on_record("created", rt, rec, None, member, ev)
            if start_workflow and not getattr(self, "_upgrading", False):
                self._start_record_workflow(member, rt, rec, ev, inputs, parent=run_id, origin=origin)
            if rt.assignee and self.named_assignee(rec, rt) and not imported and not getattr(self, "_upgrading", False):
                self.given.changed(member, f"{rtype}/{rec['id']}", None, ev)   # (who has it otherwise was not given it by anyone)
        if rt.is_a("Restriction"):
            self._directives_reset()  # in force at once, in this process
            self.credentials_within_reach(member, "a directive changed")
        if rt.members:  # a scope record its maker may not be listed in yet is still what they wrote: shown to them whole
            return visibility.redact(self, member, rec, reach=self.reach({"id": member["id"], "kind": "automation"}))
        return self.redact(member, rec)  # what they wrote, as they may read it

    def _made_by_move(self, member: dict, rt, state: str, run_id: str | None) -> dict | None:
        """The move that leads to ``state`` from wherever a record is, for a record made there instead of in its first state: what it asks is
        asked of the new record (``_ask_move``). Refused, in words, where there is none, where only a workflow makes it, and where it is signed:
        nobody has signed what is not there yet. A workflow, or code of a module's own, may make one in a state that only moves from
        some other state lead to (work done elsewhere, brought in where it got to), and none of those is asked, for it was in none of
        their states; but not where every one of them is signed."""
        t, by_flow = rt.transition(None, state), self._by_workflow(member, run_id)
        label, first = schema.mid_sentence(rt.label), schema.mid_sentence(rt.state_label(rt.lifecycle["initial"]))
        there = schema.mid_sentence(rt.state_label(state))
        ways = [t] if t else [x for x in rt.lifecycle["transition"] if x["to"] == state]
        if ways and all(x.get("sign") for x in ways) and (t or by_flow):
            raise Denied(f"a new {label} starts as {first}, not {there}: it is moved there by {ways[0]['label']!r}, which is signed "
                         f"{ways[0]['sign']!r} by the person who moves it")
        if t is None and (member.get("kind") != "automation"):
            raise Invalid(f"a new {label} starts as {first}, not {there}")
        if t and t["by"] == "workflow" and not by_flow:
            raise Denied(f"only a workflow makes {schema.a_an(label)} {there}")
        return t

    def _start_record_workflow(self, member: dict, rt, rec: dict, cause: int, inputs: dict | None, *,
                               parent: str | None = None, origin: dict | None = None) -> None:
        """The workflow a new record's type names starts about it. Creating the record was the permission (no starter
        role is asked again); a workflow that is not installed yet (a pack still installing) is noted, not fatal."""
        rt = self.type_for(rt, rec)  # with the workflow it was given
        wid = schema.starts_workflow(rt, rec)
        if not wid or self._governed(rt, rec):
            return
        try:
            self.workflow(wid)
            if self.record_workflow(rt) != wid:
                return  # its active version still starts itself (a module upgrade half approved)
        except NotFound:
            self.track.append(member, "trigger.failed", f"{rt.id}/{rec['id']}", cause=cause,
                              data={"workflow": wid, "error": f"there is no workflow {wid!r}"})
            return
        starter = member if member.get("kind") in ("person", "agent", "service") else \
            {"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"}
        self.engine.start(starter, wid, record=f"{rt.id}/{rec['id']}", inputs=inputs or {}, cause=cause,
                          via_automation=True, on_create=True, parent=parent, origin=origin)

    # ------------------------------------------------------------------ a record's workflow chosen by its scope record
    def _chosen_workflow(self, rt, rec: dict) -> str | None:
        """The workflow a new record of ``rt`` is given, and carries from then on: the one its space's workflow specification gives the
        type (``specifications.workflow_of``), else the one its type names, or, where a scope record chooses (``workflow.from``), the
        one that record's choice field holds, else the type's default, when the record names no scope, the scope has no choice or holds
        one it no longer lists. None for a type that names none, and in a store of another kind, which keeps none (its records follow
        what their type names)."""
        scope = schema.scope_of(rt)
        if not scope:
            if not hasattr(self.records, "give_workflow"):
                return None
            return specifications.workflow_of(self, rt, rec) or (rt.workflow or {}).get("id")
        default = rt.workflow.get("default") or rt.workflow["id"]
        if rt.workflow.get("owner"):  # the nearest owner up the chain that lists workflows chooses
            return self._owner_workflow_choice(rt, rec) or default
        ref = self.resolve_ref(schema.ref_of(schema.first(rec, rt.field(scope[0])["path"])))
        srt = self.record_type(ref.split("/", 1)[0]) if ref else None
        field = srt.field(scope[1]) if srt else None
        if not field:
            return default
        value = schema.first(self.records.read(*ref.split("/", 1)), field["path"])
        return value if isinstance(value, str) and value in (field.get("choices") or []) else default

    def _workflow_as_converted(self, rt, old_rt, before: dict, after: dict, into) -> str | None:
        """The workflow a record converted into one of ``rt`` is given: its new type's, as any new record's is, but where its old
        type names the same one it keeps what it carries, and the record it becomes part of (``into``) keeps its own."""
        if schema.scope_of(rt):
            return self._chosen_workflow(rt, after)
        if into:
            return None
        carried = (before.get("meta") or {}).get("workflow")
        same = old_rt is not None and not schema.scope_of(old_rt) and (old_rt.workflow or {}).get("id") == (rt.workflow or {}).get("id")
        return carried if carried and same else self._chosen_workflow(rt, after)

    def give_workflows(self, tid: str | None = None) -> int:
        """Give each record that holds no workflow the one its type names now, which it follows already: those made before
        records held one, and those made while their type named none. No new version, and nothing on the track: the record says
        nothing different. Run when the hub opens and after an approval (``walk_unwalked``), and for ``tid`` and the types under
        it before another version of that type is in force, so what is there keeps what it follows. A type whose workflow a
        scope record chooses is the sweep's (``walk_unwalked``). How many were given one."""
        if not hasattr(self.records, "give_workflow"):
            return 0
        types = self.record_types()
        return sum(self.records.give_workflow(t, rt.workflow["id"])
                   for t, rt in ([(x, types.get(x)) for x in self.family(tid)] if tid else list(types.items()))
                   if rt is not None and rt.workflow and not schema.scope_of(rt))

    def _handing_over(self, rt, before: dict, after: dict) -> tuple[str, str] | None:
        """(the workflow ``before`` follows, the one its scope chooses for ``after``) for a record whose type's
        workflow is chosen by a scope record, else None; the two differ when the scope chose another or the record
        moves to a scope that has. Refused, in words, when the new workflow has no state for where the record is
        then (``_hand_over_refusal``). A record kept before it was given a workflow follows the type's default."""
        scope = schema.scope_of(rt)
        if not scope:
            return None  # its workflow is no scope's choice: nothing to read
        old = (before.get("meta") or {}).get("workflow") or rt.workflow.get("default") or rt.workflow["id"]
        path = rt.field(scope[0])["path"]
        if schema.ref_of(schema.first(before, path)) == schema.ref_of(schema.first(after, path)):
            return old, old  # the same scope: what it chose changes only when it is written (``_scope_followed``)
        new = self._chosen_workflow(rt, after)
        if new != old:
            why = self._hand_over_refusal(rt, after, new)
            if why:
                raise Invalid(why)
        return old, new

    def _hand_over_refusal(self, rt, rec: dict, wid: str, whose: str | None = None) -> str | None:
        """Why a record cannot be handed to the workflow ``wid``: it has no state for where the record is, in words;
        None when it has, or the record is final (no work is started on it, and it keeps the workflow it has)."""
        wf = self._active_workflow(wid)
        lc = rt.lifecycle
        state = schema.first(rec, lc["path"]) if lc else None
        if wf is None or not state or schema.sealed(rt, state) \
                or state in {st["id"] for st in (wf.shape or {}).get("states", [])}:
            return None
        said = f"{whose} is" if whose else f"this {schema.mid_sentence(rt.label)} is"
        return (f"{wf.title} has no “{rt.state_label(state)}” state, where {said} now: move it to a state "
                f"{wf.title} has first")

    def _hand_over(self, member: dict, rt, ref: str, rec: dict, old: str, new: str, cause: int | None, *,
                   pinned: bool = False) -> int | None:
        """A record's scope chose another workflow, or it moved to a scope that did: its open run of the old one is
        stopped, with the reason, it follows the new one (``records.workflow``: ``pinned``, when the write that did
        this already gave it), and the new one starts where the record is, in the state it is in, with its work
        there. Returns the event that says so."""
        rtype, rid = ref.split("/", 1)
        if not pinned:
            self.records.pin(rtype, rid, new)
        rec = self.records.read(rtype, rid) or rec
        ev = self.track.append(member, "record.handed_over", ref, cause=cause, data={"from": old, "to": new})
        wf = self._active_workflow(new)
        for r in self.db.runs.find({"workflow_id": old, "record": ref, "status": "running"}, fields=["id"]):
            self.engine.stop(member, r["id"], f"this {schema.mid_sentence(rt.label)} now follows {wf.title if wf else new}", ev)
        try:
            with self.db:  # a savepoint: a record its workflow cannot start on is still handed over
                self._starts_handed(member, rt.as_named or rt, ref, old, new, schema.first(rec, rt.lifecycle["path"]), ev)
        except Exception as exc:  # noqa: BLE001
            self.track.append(self._starter(member, rt), "trigger.failed", ref, cause=ev,
                              data={"workflow": new, "error": f"handing it over: {exc}"})
        return ev

    @staticmethod
    def _starter(member: dict, rt) -> dict:
        """Who starts a record's own workflow about it, when ``member`` changed the record: they, or its type."""
        return member if member.get("kind") in ("person", "agent", "service") else \
            {"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"}

    def move_run_to_version_in_force(self, actor: dict, run_id: str, reason: str = "") -> dict:
        """A policy owner moves a run still on an older (or broken) version of its workflow to the version in force,
        matched by state id: the run is stopped, and a run of the version in force takes the record up in the state it
        is in (``Engine.start`` ``at_state``), with the work there. Refused, in words, when the record's state is not a
        state of the version in force (the states it has are named), when the run is on the version in force already,
        or when the workflow is not written as states and edges. On the track (``run.moved_version``: who, from which
        version to which, why) and in the record's history, the old run's stop saying the same."""
        if actor.get("kind") != "person":
            raise Denied("a run is moved to another version by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", "move a run to the version in force")
        if not (reason or "").strip():
            raise Invalid("say why this work is moved to the version in force: the history keeps the reason")
        run = self.engine.run(run_id)
        if run["status"] != "running":
            raise Invalid("only work under way is moved to another version")
        ref, wid = str(run.get("record") or ""), run["workflow_id"]
        try:
            wf, row = self.workflow(wid)
        except NotFound:
            raise Invalid(f"there is no version of {wid} in force: approve one first") from None
        if run["version"] == row["version"]:
            raise Invalid(f"this work is on version {row['version']} of {wf.title}, the one in force")
        if "/" not in ref or not wf.shape or not wf.shape.get("states"):
            raise Invalid(f"{wf.title} is not written as states and edges about a record, so there is no state to "
                          f"match: let this work finish on version {run['version']}")
        rtype, rid = ref.split("/", 1)
        rt = self.record_type(rtype)
        rec = self.records.read(rtype, rid)
        if rt is None or rec is None or not rt.lifecycle:
            raise Invalid(f"there is no {ref} to match against {wf.title}")
        have = [st["id"] for st in wf.shape["states"]]
        state = next((x for x in (run.get("at"), schema.first(rec, rt.lifecycle["path"])) if x in have), None)
        if state is None:
            now = schema.first(rec, rt.lifecycle["path"])
            names = ", ".join(rt.state_label(x) if x in rt.states() else str(
                next((st.get("label") for st in wf.shape["states"] if st["id"] == x), None) or x) for x in have)
            raise Invalid(f"{wf.title} version {row['version']} has no “{rt.state_label(now)}” state, where this "
                          f"{schema.mid_sentence(rt.label)} is now (its states: {names}): move the "
                          f"{schema.mid_sentence(rt.label)} to one of them first, or let this work finish on "
                          f"version {run['version']}")
        said = (f"moved by {actor.get('name') or actor['id']} from version {run['version']} to version {row['version']} "
                f"of {wf.title}" + (f": {reason.strip()}" if reason and reason.strip() else ""))
        # what the new run takes over, as the run that walks the next pass does (``Engine._re_enter``: the start form's
        # input): who the work in this state was given to (picked in the move that set it going, or held by an item
        # still open), and what its tasks here already gave
        picks = dict(run.get("picks") or {})
        steps = {s.id: s for s in wf.steps}
        for item in self.db.items.find({"run_id": run_id, "status": {"$in": ["open", "claimed", "waiting"]}}):
            s = steps.get(item.get("step_id"))
            if s is not None and item.get("assignee") and not s.assign_to:
                picks[f"{wid}/{s.id}"] = item["assignee"]
        given = {sid: (st, (run.get("ctx") or {}).get(sid)) for sid, st in (run.get("steps") or {}).items()
                 if st.get("state") == "done" and sid in steps
                 and (steps[sid].at_state == state or (steps[sid].answers and steps[steps[sid].answers].at_state == state))}
        with self.db:
            self.engine.stop(actor, run_id, said, None)
            with self.engine.holding(picks):
                new = self.engine.start(actor, wid, record=ref, via_automation=True, on_create=True, previous=run_id,
                                        inputs=dict((run.get("ctx") or {}).get("input") or {}), at_state=state,
                                        carry=given)
            self.track.append(actor, "run.moved_version", ref, run_id=new["id"],
                              data={"workflow": wid, "from_version": run["version"], "to_version": row["version"],
                                    "from_run": run_id, "to_run": new["id"], "state": state,
                                    "reason": (reason or "").strip()})
        return new

    def _scope_followed(self, member: dict, rt, ref: str, before: dict, rec: dict, cause: int | None) -> None:
        """A record some types name as their scope (``workflow.from``) changed the field that lists the workflow its
        records follow: each of those records that follows another now is handed over (``_hand_over``), all or none:
        one the new workflow has no state for refuses the change. Nothing is read (no query) unless the field that
        lists them changed, and none is for a record no type names as its scope."""
        self._owned_follow(member, ref, rec, before, cause)  # the types whose workflow their owner chooses
        for u in self.from_types():
            if (u.workflow or {}).get("owner"):
                continue
            ref_name, choice = schema.scope_of(u)
            f, cf = u.field(ref_name), rt.field(choice)
            if cf is None or not any(t != "*" and rt.is_a(t) for t in f["target"]) \
                    or schema.first(before, cf["path"]) == schema.first(rec, cf["path"]):
                continue
            names = [f"{t}/{rec['id']}" for t in dict.fromkeys([rt.id, *rt.ancestors])]
            todo = []
            froms = {x["from_ref"] for x in self.db.links.find(  # a reference as written in either form: a string or a dict
                {"to_ref": {"$in": names}, "rel": f["rel"], "from_ref": self.family_rx(u.id)}, fields=["from_ref"])}
            for row in (self.db.records.get(r) for r in sorted(froms)):
                if row is None or not any(schema.ref_of(v) in names for v in schema.get(row["data"], f["path"])):
                    continue
                crt = self.record_type(row["type"])
                if crt is None or not crt.lifecycle:
                    continue
                if not schema.scope_of(crt):
                    continue
                crt = self.type_for(crt, row["data"])
                new = self._chosen_workflow(crt, row["data"])
                old = (row["data"].get("meta") or {}).get("workflow") or crt.workflow.get("default") \
                    or crt.workflow["id"]
                if new != old and not schema.sealed(crt, schema.first(row["data"], crt.lifecycle["path"])):
                    why = self._hand_over_refusal(crt, row["data"], new, whose=self.title(row["data"]))
                    if why:
                        raise Invalid(f"{why}, then change {self.title(rec)}'s {cf['label'].lower()}")
                    todo.append((crt, row["_id"], row["data"], old, new))
            for crt, rref, data, old, new in todo:
                self._hand_over(member, crt, rref, data, old, new, cause)

    def _only_own_office_saves(self, member: dict, rtype: str, rid: str, expected_version) -> bool:
        """Whether every version of the record after ``expected_version`` is a save of its open office document made by
        ``member`` (the page saves the document before a move, so the form's version is one behind). A version made by
        anyone else, or any other change, is a change they did not see. A save may also credit people whose own saves
        of the document the form already holds (a sitting that has not ended carries them as authors): their words
        were seen. Anyone else it credits wrote something the form did not show."""
        edited_by = tuple(hooks.edited_by(self.pack))  # what a viewer's save says it is (``VIEWERS[...]["edited_by"]``)
        try:
            seen = int(str(expected_version))
        except ValueError:
            return False
        later = list(self.db.record_versions.find({"type": rtype, "id": rid, "version": {"$gt": seen}}))
        if not later:
            return False
        held = {member["id"]}  # whose words the form shows: its own person, and each who saved the document before it
        for v in self.db.record_versions.find({"type": rtype, "id": rid, "version": {"$lte": seen}},
                                              fields=["actor", "authors", "comment"]):
            if str(v.get("comment") or "").startswith(edited_by):
                held |= {v.get("actor"), *(v.get("authors") or [])}
        return all(
            v.get("actor") == member["id"] and set(v.get("authors") or [member["id"]]) <= held
            and str(v.get("comment") or "").startswith(edited_by) for v in later)

    def _ask_move(self, member: dict, rt, ref: str, t: dict, before: dict, after: dict, stamp, *, run_id: str | None = None,
                  along: tuple | None = None, signature: int | None = None, asked: bool = False, comment: str | None = None) -> dict:
        """What the move ``t`` asks of whoever puts a record in the state it leads to, whichever way they do: a move by hand, a
        workflow's, a plain write of the state (``update_record``), or a record made there (``create_record``: ``before`` is then the
        record as it would stand in its first state). ``after``: the record as it would be; ``stamp``: gives it as the move stamps it,
        which is returned, for its checks read that. Refused in words. Who writes the state by hand is asked all a move by hand is
        (``move_refusal``: its groups, who holds the open step), unless they were (``asked``: ``_move_record``)."""
        old, new = schema.first(before, rt.lifecycle["path"]), t["to"]
        upgrading = getattr(self, "_upgrading", False)
        by_hand = member.get("kind") != "automation" and run_id is None and not upgrading   # a workflow's own move and Nova's are not limited to some people
        why = self.state_move_refusal(rt, ref, t, after, run_id) if signature is None else None
        if why is None:   # a move that is the workflow's alone is refused as that, before anything its gates read is said
            self.require_gates(member, rt, ref, before, after, run_id, along)
        if why is None and by_hand:
            why = self.only_by_refusal(member, rt, t, before)
        if why is None and new in (rt.lifecycle.get("gone") or []) and signature is None and run_id is None \
                and member.get("kind") != "automation" and not self.listed(member, "delete", before):
            # put aside: the Delete list's, whichever way the move is written (its page, the API, a tool)
            why = self._who_words("delete", self.lists_or_none(rt.id, before), f"putting {schema.with_article(schema.mid_sentence(rt.label))} aside")
        if why is None and signature is None and acting.reads_as_model(member) \
                and not self._by_workflow(member, run_id) \
                and self.state_move_waited_on(rt, ref, after, new) == "moves":
            # a state the open work lists in ``moves`` is a person's to move it to, by hand
            why = (f"moving it to {schema.mid_sentence(rt.state_label(new))} while its work is open is a person's "
                   f"to do, by hand")
        if why:
            raise Denied(why)
        early = self.move_not_open_yet(rt, t, before, member, run_id)
        if early:
            raise Invalid(early)
        # the move's own rule (a transition's requires), whoever makes it: a person, a workflow, a signature
        why = self.move_requires_refusal(rt, t, after)
        if why:
            raise Invalid(why)
        after = stamp(after)  # before its checks read them
        why = self.move_check_refusal(rt, ref, t, after, member=member)  # the move's own checks, whoever makes it
        if why:
            raise Invalid(why)
        if rt.package and not upgrading:  # waits on work open below; needs its signature
            why = self.package_move_refusal(member, rt, ref, after, new, signature=signature, signs=t.get("sign"))
            if why:
                raise Invalid(why)
        self._move_signed(rt, t, signature)
        if signature is None:  # a signature is a person's own act
            self._no_model_into_force(rt, old, new)
            if by_hand and not asked:
                if why := self.move_refusal(member, rt, ref, after, t):
                    raise Denied(why)
                if why := self.setup_comment_refusal(rt, t, comment):
                    raise Invalid(why)
        return after

    def _no_model_into_force(self, rt, old, new) -> None:
        """A model never puts anything into force (``nova/acting.py``). Held here, where a record's state is written,
        so it holds however the write was reached: by the model's own call or by anything that call set going (the
        whole call is then undone), or by later work it set going (refused as any write is: the step fails and a
        person tries it again)."""
        if not acting.cause():
            return
        from .mcp import puts_in_force
        if not puts_in_force(rt, rt.transition(old, new) or {"to": new, "label": ""}):
            return
        exc = Denied(acting.INTO_FORCE)
        if acting.current():
            self.db.veto(exc)
        raise exc

    @gates.once()
    def update_record(self, member: dict, ref: str, data: dict, *, cause: int | None = None,
                      run_id: str | None = None, _signature: int | None = None,
                      expected_version: str | None = None, comment: str | None = None,
                      authors: list[str] | None = None, overbook: str | None = None,
                      _files: tuple = (), _repin: dict | None = None, _mover: dict | None = None,
                      _stamp_at: datetime | None = None, imported: dict | None = None,
                      placed: bool = False, _moved: bool = False, _commented: str | None = None,
                      _reply: bool = False, comment_links: list[dict] | None = None,
                      wrote: dict | None = None, tell: bool = True, _along: tuple | None = None,
                      _screen: tuple | None = None, agreed: str | None = None, keep_listed: bool = False, copied_from: str | None = None) -> dict:
        """``agreed``, ``keep_listed``: for a change that keeps the record in another space, as ``place`` has them.

        ``copied_from``: the record whose contents this write brings into one that is there already, as ``create_record`` has it.

        ``_along``: ``(edge, who)``, the way out a run takes its record along with this write (None: a move that is no
        edge's, as where cancelled work goes) and whose act set it going, for the gates (``move_gates``).

        ``_screen``: ``(names, run)``: the change is what ``member`` filled in on a screen of the record as they ended their work in
        that run (``Engine._write_typed``: they may take that way out, and the screen names those fields). It is written in a locked state
        too, and to a field only a move gives. Every other check of a person's change is asked, the Edit list too: a screen gives no
        access (``asked_refusal``, asked as their answer was taken, while the work was still theirs).

        ``tell``: False for a write that gives whoever follows the record nothing to look at (the clock's note that it
        looked and found nothing new): they are not told of it, and it is on the track as any other.

        ``wrote``: what the writer says this write put where (whatever a module needs to read back from the history),
        kept as ``wrote`` on its ``record.updated`` event and nowhere on the record. ``comment``: why, kept on the version (and on the move, if the record moves). ``comment_links``: where the comment
        names a record by its key (``nova/keylinks.py``), for the history to link for a reader who may open it; those that do not
        match the comment's own words are dropped. ``authors``: who wrote the
        change, when several people did (each must be a member who may write the record). ``_files``: files the hub
        itself vouches for in this change (``_check_files_named``).

        ``_signature``: the move is made by a signature the record type allows (``moves_to``), which the signer's
        role was checked for; it may make moves reserved to workflows. ``expected_version``: the version the editor
        saw; when someone changed the record since, nothing is saved (their change is never silently overwritten).
        ``overbook``: a booking moved over another one, and why (as for ``create_record``). ``_repin``: the pins to
        move to their records' versions now (``repin``), {field: [refs] or None for all of it}. ``_mover``: who made
        a workflow's move (whoever did its step), for its ``stamp``; ``_stamp_at``: the time a signed move's stamp
        reads, the one its signature covers. ``imported`` (``{import, row}``): an import changed it, from that row of
        its file; its event says so. ``placed``: the write is a drag to a place in a manual order (``place_record``);
        its event says so, and the History folds and words it as "placed".

        A record in a final state changes for no one: a write that would change it is refused, one that changes
        nothing writes nothing (``schema.sealed``). A record in a locked state is changed by a person only by a move:
        an edit is refused, and a write that changes nothing writes nothing, so its signatures still cover it.

        A write of nothing but where the record is listed (its rank, its section: ``schema.listed_paths``) is no change of what
        it says, in whatever state it is: it makes no version, and is ``record.placed`` on the track (``_write_listed``).

        ``_commented``: the top-level key of an attachment: the one change is that file, a save that only added comments
        (the office host checked that the words are as they were, and that its saver was a member the record's
        ``comment_by`` names, ``may_comment``) while the record is in one of its states. It is made in a locked state, by someone who need not write the record, and the version it
        makes is marked so (``_write_version``: ``commented``): it makes its member no author of the revision.

        ``_reply`` (with ``_commented``): the save is an agent's reply written into a comment thread of the file
        (``reply`` of ``EDITING``, which checked that the words are as they were). It is allowed outside review, for an agent
        only, and then only if its grant lets it edit this type, and a locked record refuses it. An agent with internet access
        holds no such grant: its reply is let through only while the office host writes it (``web_file_reply``)."""
        rtype, rid = ref.split("/", 1)
        rt = self._type(rtype)
        if rtype in self.split_types() and (own := self.resolve_ref(ref)):   # named by the type of them all
            ref, rt = own, self._type(rtype := own.partition("/")[0])
        if rt.abstract:  # records from before it was: kept as they are, each moved to a type under it (convert)
            raise Invalid(f"{rt.label} is abstract: its records are kept as they are, and change only by moving each "
                          f"to a type under it")
        if _reply and (_commented is None or member.get("kind") != "agent"):
            raise Denied("only an agent's reply in a comment thread of a file is written this way")
        if _reply and self.is_web_agent(member):  # it holds no write: only the reply the office host is writing for it now
            if not self.web_file_reply(member, "record.updated", ref):
                raise Denied(web_access.barred_words(member, "change a file", self.answer_only_why(member)))
        elif _reply:  # an agent is let change what its grant says; it writes no record directly, and this is a comment
            self.require_listed(member, "edit", ref, f"reply in a comment of {self.records_words(rtype)}")
        if member.get("kind") != "automation" and _signature is None and _commented is None and not is_member_type(rt) \
                and not is_view_type(rt):   # (a member's record and a view's are asked for below, as themselves)
            self.require_writer(member, ref, f"write {self.records_words(rtype)}", run_id=run_id or (_screen[1] if _screen else None),
                                action=self._move_list(rt, data) if _moved else "edit")   # a move of the record is the Move list's
        if self._nova_writes(rt):   # whoever writes, a workflow too (nova/definition_records.py)
            raise Denied(self.kept_record_refusal(rt, "changed"))
        if why := self.automation_refusal(rt, member, run_id):
            raise Denied(why)
        data = limitsmod.not_said_in(rt, data)
        words = self._file_words(rt, data)  # a file's words, read before the transaction
        if hooks.commits(self.pack) and (was := self.records.read(rtype, rid)) and (lc := self.type_for(rt, was).lifecycle) \
                and schema.first(data, lc["path"]) is not None:
            if schema.first(was, lc["path"]) != schema.first(data, lc["path"]):
                out = self.type_for(rt, was).transition(schema.first(was, lc["path"]), schema.first(data, lc["path"]))
                if not out or out["by"] != "workflow" or self._by_workflow(member, run_id) or _signature is not None:
                    self.require_gates(member, self.type_for(rt, was), ref, was, {**was, **data}, run_id, _along)
                # a move: what an office editor has saved into a working copy is made a version first, so the record
                # does not lock on text the editor already holds (refused, in words, when it cannot be)
                for commit in hooks.commits(self.pack):  # each viewer's (nova/hooks.py)
                    commit(self, member, ref)
        with self.db:  # read, check and write as one step: a change made in between is never lost or skipped
            before = self.records.read(rtype, rid)
            if not before:
                raise NotFound(f"there is no {ref}")
            rt = self.type_for(rt, before)  # the moves of the workflow this record follows
            self._check_reach_before(member, rt, ref, before, comments=_commented is not None)  # a record out of reach is not written
            self.refuse_deleted(before)
            before = self.put_in_setup(rt, before)   # one from before it was kept there: no change of whoever writes it now
            if _commented is not None:
                # (that its saver held the review's work was checked when they saved: it may be done by now, a decision
                # that moves the record first makes their save a version)
                if set(data) != {_commented} or not (_reply or self.comment_state(rt, before)):
                    raise Denied("only the file changes in a save that adds comments, and only while the record is in review")
            now = str((before.get("meta") or {}).get("versionId", ""))
            if expected_version is not None and str(expected_version) != now and rt.lifecycle \
                    and schema.first(data, rt.lifecycle["path"]) not in (None, schema.first(before, rt.lifecycle["path"])) \
                    and self._only_own_office_saves(member, rtype, rid, expected_version):
                expected_version = None  # a move after the person's own save of the open document: not another's change
            if expected_version is not None and str(expected_version) != now:
                last = self.db.record_versions.find_one({"type": rtype, "id": rid}, sort=[("version", DESC)])
                who = self.member(last["actor"])["name"] if last and self.db.members.exists(
                    {"_id": last["actor"]}) else "someone"
                raise Conflict(f"{who} changed this record while you were editing it (it is now version {now}; you "
                               f"started from version {expected_version}). Nothing was saved: open it again, then make "
                               f"your change.", who=who)
            if not self._by_workflow(member, run_id):   # to another space: asked first, and moved as any move is; the rest is written there
                before, data, went = self._moved_first(member, rt, ref, before, data, agreed=agreed, keep_listed=keep_listed,
                                                       more={"import": imported} if imported else None)
                rt = self.type_for(rt.as_named or rt, before) if went else rt
                if went and all(before.get(k) == v for k, v in data.items() if k not in ("resourceType", "id", "meta")):
                    return self.redact(member, before)
            after = {**before, **{k: v for k, v in data.items() if k not in ("resourceType", "id", "meta")}}
            after = {k: v for k, v in after.items() if v is not None}  # None clears a field
            after = schema.exact(rt, after)
            after = self.references_held(rt, after)
            after = {k: v for k, v in self.owner_follows_parent(rt, before, after).items() if v is not None}
            after = self._section_left_behind(rt, before, after)
            after = self._fill_from_files(rt, before, after, words)
            self._check_number_kept(rt, before, after)
            self._check_stamps_kept(rt, before, after)
            after = visibility.rows_put_back(self, member, rt, before, after)   # rows they were not shown are not theirs to take out
            if not self._by_workflow(member, run_id):   # nor is anything else that names a record they may not open
                after = visibility.put_back(self, member, rt, before, after, names=data)
            after = self._as_copied(rt, before, after, copied_from)
            self._workflow_fields(rt, member, run_id, before, after)
            self._moved_fields(rt, member, run_id, before, after, _screen[0] if _screen else ())
            after = visibility.guard_write(self, member, rt, before, after)  # untouched: kept; changed: refused
            if rt.part_of and schema.first(before, rt.part_of["path"]) != schema.first(after, rt.part_of["path"]):
                raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} stays part of the record it was made in: "
                              f"make a new one there instead")
            moved, locked = None, False
            listed = self._only_listed(rt, before, after)
            if rt.lifecycle and not listed:
                old, new = schema.first(before, rt.lifecycle["path"]), schema.first(after, rt.lifecycle["path"])
                if old is None and rt.lifecycle.get("initial"):
                    old, after, new = self._filed_before_lifecycle(rt, after, new)
                if schema.sealed(rt, old):  # for everyone: a person, a workflow, a signature, an upgrade
                    if self._sealed_write(rt, old, before, after):
                        return self.redact(member, before)
                if old in rt.lifecycle.get("locked", []) and not self._by_workflow(member, run_id) and _signature is None \
                        and (_commented is None or (_reply and not self.comment_state(rt, before))):
                    # a locked record is not edited, but a person still moves it on: the move writes what its dialog
                    # asks for (why it is made obsolete, the date the client authorised it) and nothing else
                    locked = True
                    out = rt.transition(old, new) if old != new else None
                    asked = ([rt.field(n)["path"] for n in out.get("asks", []) if rt.field(n)]
                             if out and out["by"] != "workflow" and not out.get("entry") else [])
                    if _screen:
                        asked = [rt.field(n)["path"] for n in _screen[0]]
                    if asked is not None and out and out.get("writes") and out["by"] != "workflow":
                        # and what its code writes: never what the person sent for those fields, but what the code says
                        # (as the move's own write does), so a plain write making the move cannot set them to anything
                        for n, v in self.code_move_writes(rt, out, ref, after).items():
                            asked.append(rt.field(n)["path"])
                            after = schema.put(after, rt.field(n)["path"], v)

                    def strip(r):
                        for path in (rt.lifecycle["path"], *asked):
                            r = schema.put(r, path, None)
                        return {k: v for k, v in r.items() if k != "meta"}
                    if strip(before) != strip(after):  # say what reopens it, not a move that only moves it on
                        raise Invalid(self._not_edited_words(rt, old))
                if old != new:
                    t = rt.transition(old, new)
                    # a workflow's entry (where a run starting on the record again puts it) is no move of a person's
                    if t is None or t.get("entry") and not self._by_workflow(member, run_id) and _signature is None:
                        raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} does not move from "
                                      f"{schema.mid_sentence(rt.state_label(old))} to {schema.mid_sentence(rt.state_label(new))}")
                    if t["by"] == "workflow" and not self._by_workflow(member, run_id) and _signature is None:
                        raise Denied(f"only a workflow moves {schema.a_an(schema.mid_sentence(rt.label))} to "
                                     f"{schema.mid_sentence(rt.state_label(new))}")
                    after = self._ask_move(
                        member, rt, ref, t, before, after, lambda rec: self.stamped(rt, t, rec, _mover or member, _stamp_at),
                        run_id=run_id, along=_along, signature=_signature, asked=_moved, comment=comment)
                    moved = (old, new)
            clashes, over = [], None
            if rt.is_a("Booking"):
                held, now_held = self._held_time(rt, before), self._held_time(rt, after)
                if held != now_held and not (held[4] and not held[3]) and now_held[:3] != held[:3] \
                        and not getattr(self, "_upgrading", False):
                    raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} that no longer holds its time (cancelled or over) is not "
                                  f"moved: book a new one")
                over = overbook.strip() if overbook and overbook.strip() else None
                if over and self.may_overbook(member, rt):
                    after = self._overbooked(rt, after, over)
                    now_held = self._held_time(rt, after)
            after = self._take_number(rt, before, after)
            after = self._pinned(rt, before, after, _repin)
            handed = self._handing_over(rt, before, after)  # (the workflow it follows, the one its scope chooses)
            if not listed and not (handed and handed[0] != handed[1]):   # (or its space's, if it was kept as it was when it was moved there)
                handed = self._then_followed(rt, before, after, run_id) or handed
            self._check_reach_after(member, rt, ref, before, after)
            self._check_someone_left(member, rt, before, after)
            self._check_refs_readable(member, rt, after, before)
            self._check_people_named(member, rt, after, before, run_id)
            self._check_change_by(member, rt, after, before, run_id)
            self._check_view_write(member, rt, before, after, moved=bool(_moved))
            if is_member_type(rt):   # who may, field by field (nova/people.py), in place of the Edit list
                self._check_member_write(member, rt, ref, before, after, run_id)
            if not _reply:  # a reply in a comment is a comment, which the draft's keepers need not be asked for
                self._check_edit_by(member, rt, ref, before, after, run_id if not _screen else _screen[1])
            self._check_record(rt, after, before, member)
            named = self._check_files_named(member, after, before, _files)
            self._check_package_lock(rt, before, after, member, run_id)
            governed_by = self.package_of(before, rt) if self.package_types() and not rt.package else None
            self._check_owner_kept(rt, ref, before, after)
            self._check_unique(rt, after, before, member)
            after = self._with_code(rt, after, before)
            self._check_key_code(rt, after, before, member)
            rekey = self._rekeyed(rt, before, after)
            if rt.is_a("Booking") and held != now_held:  # only a change of time, members or state can make a clash
                clashes = self._check_clashes(rt, after, member, over)
            if authors:
                for a in authors:
                    if a != member.get("id") and not self.listed(self.member(a), "edit", before):
                        raise Denied(f"{a} may not write {self.records_words(rtype)}")
            if ((locked or self._by_workflow(member, run_id) and not (comment and comment.strip()))
                    and not moved and _signature is None and not named and not clashes
                    and {k: v for k, v in after.items() if k != "meta"} == {k: v for k, v in before.items() if k != "meta"}):
                # a workflow's write that changes nothing writes nothing; nor does a person's to a locked record (a
                # new version there would only leave the signatures on it not covering it), a note with it or not
                return self.redact(member, before)
            if listed and not (rekey or (handed and handed[0] != handed[1])):
                return self.redact(member, self._write_listed(member, rt, ref, before, after, cause, run_id))
            self._check_said_why(rt, moved, after, comment, member, run_id)
            # a store replaces the record: store what was validated
            # what it follows already (``rt`` is the type as this record has it), wherever it is kept now: its type's, when the one it
            # carried was taken away
            follows = handed[1] if handed else (rt.workflow or {}).get("id") if hasattr(self.records, "give_workflow") else None
            rec = self.records.update(rtype, rid, after, **({"key": rekey[1]} if rekey else {}),
                                      **({"workflow": follows} if follows else {}),
                                      **({} if self.assignee_of(before) else self._with_first(rt, after, member, cause, run_id)),
                                      **({} if kept_at(rt, after) == kept_at(rt, before) else {"rank": self.last_under(rt, after)}))
            # a person's own write is them acting on what a model changed (not a drag to a place, nor a comment in a file)
            if member.get("kind") == "person" and not acting.cause() and not placed and _commented is None:
                self.records.person_acted(ref)
            others_open = self._parts_follow_scope(rt, ref, before, rec)
            if rekey:  # before its version is written: [[WEB-12]] in other records' text then finds it by its old key
                self.track.append(member, "record.rekeyed", ref, cause=cause, run_id=run_id,
                                  data={"from_key": rekey[0], "key": rekey[1],
                                        "from_scope": rekey[2], "scope": rekey[3]})
            for blob in named:
                self.db.note_file(blob, records=ref)
            note = comment.strip()[:500] if comment and comment.strip() else None
            if is_member_type(rt):
                self._account_follows(ref, before, rec)
            run_id = run_id or (_screen[1] if _screen else None)
            self._write_version(rt, rec, member, run_id, comment=comment, authors=authors, commented=_commented is not None,
                                comment_links=comment_links, limits=False)
            changed = sorted(k for k in set(before) | set(rec) if k != "meta" and before.get(k) != rec.get(k))
            ev = self.track.append(member, "record.updated", ref, cause=cause, run_id=run_id,
                                   data={"changed": changed, **({"comment": note} if note and not moved else {}),
                                         **({"import": imported} if imported else {}),
                                         **({"placed": True} if placed else {}),
                                         **({"wrote": wrote} if wrote else {})})
            if moved:
                ev = self.track.append(member, "record.transitioned", ref, cause=ev, run_id=run_id,
                                       data={"from": moved[0], "to": moved[1], **({"pulled_back": True} if rt.pulls_back(*moved) else {}),
                                             **({"comment": comment.strip()} if comment and comment.strip() else {})})
            self.work_goes_back(member, others_open, cause=ev)
            self.limit_as_said(member, rec, cause=ev)
            if clashes:
                ev = self._note_overbook(member, rt, ref, clashes, over, cause=ev, run_id=run_id)
            noted = self._note_owner_changed(member, rt, ref, before, rec, ev, run_id)
            if noted != ev:
                self._keys_below(member, ref, noted, run_id)
            ev = noted
            handing = bool(handed and handed[0] != handed[1])
            # a move and a change of scope in one write: the move was judged on the workflow the record followed when
            # the write began (above), its run is not walked on by it, but stopped by the hand-over just below, and the
            # new workflow starts where the move left the record
            # what this write starts or walks on about a record a model changed, with no person since, is the model's:
            # its own workflow picked up, started again, handed over or moved on does not put it into force
            with acting.caused_by(self.records.changed_by_model(ref)):
                if handing:
                    pass
                elif moved and (rt.workflow or {}).get("id"):
                    self._owner_follows_move(rt, ref, rec, member, run_id, rt.transition(*moved), ev)
                elif (rt.workflow or {}).get("id"):
                    self._owner_picks_up(rt, ref, rec, member, ev, before=before)
                if handing:  # its scope chose another workflow, or it moved to a scope that did
                    ev = self._hand_over(member, rt, ref, rec, *handed, ev, pinned=True)
                    rt = self.type_for(rt, rec)
                if moved:
                    self._others_follow_move(rt, ref, member, run_id, moved[1], ev)
                    self._power_follows(member, rt, ref, moved, rec, ev)
            if self.package_types() and (rt.package and moved or governed_by is not None):
                self._package_follows(member, rt, ref, before, rec, governed_by,
                                      self.package_of(rec, rt) if governed_by is not None else None, ev)
            self.engine.on_record("transitioned" if moved else "updated", rt, rec, before, member, ev,
                                  event={"pulled_back": True} if moved and rt.pulls_back(*moved) else None)
            self._scope_followed(member, rt, ref, before, rec, ev)
            given = self.given.changed(member, ref, self.assignee_of(before), ev, tell=not imported) \
                if self.assignee_of(before) != self.assignee_of(rec) and not getattr(self, "_upgrading", False) else ()
            if tell:
                self.following.changed(member, ref, rec, cause=ev, besides=given)
        if rt.is_a("Restriction"):
            self._directives_reset()
            self.credentials_within_reach(member, "a directive changed")
        return self.redact(member, rec)

    def _check_someone_left(self, member: dict, rt: schema.RecordType, before: dict, after: dict) -> None:
        """A record whose own fields say who may see it, and that is closed to the others, keeps one person at least, unless it lists a group or
        the writer holds an override role of its type: it would be seen by no one else."""
        m = reachmod.plan_of(self).scopes.get(rt.id)
        if m is None or member.get("kind") == "automation":
            return
        now = limitsmod.said(self, {**after, "resourceType": rt.id})
        if now and not now["people"] and not set(now["groups"]) - set(m.override) and reachmod._ids(before, m.path) \
                and not set(m.override) & set(self.roles_of(member["id"])):
            raise Invalid(f"{schema.a_an(self._scope_label(rt.id))} needs at least one member: "
                          f"add someone before taking the last one off")

    def _parts_follow_scope(self, rt: schema.RecordType, ref: str, before: dict, rec: dict) -> set[str]:
        """A record that changed scope takes its parts with it, in the same transaction: a part's ``scope`` column is
        its owner's, so each part (and each part of a part) is given the new one. So does one that comes under other limits. Returns
        the records that others may open now, or fewer (``work_goes_back``, once the move is on the track)."""
        moved, plan = self._limits_follow(ref, before, rec), reachmod.plan_of(self)
        if rt.id not in plan.scoped or rt.id in plan.scopes:
            return moved
        was, now = reachmod.scope_ref(self, before, plan), reachmod.scope_ref(self, rec, plan)
        if was == now:
            return moved
        for below in self.owned_below(ref):  # whatever it owns, parts or not, to any depth
            self.db.records.update({"_id": below}, {"$set": {"scope": now}})
            moved.add(below)
        moved.add(ref)
        self.db.records.update({"view_in": ref}, {"$set": {"scope": now}}, many=True)   # and the views of a space
        self._deleted_follow_scope(was)
        return moved

    def _rekeyed(self, rt: schema.RecordType, before: dict, after: dict) -> tuple[str, str, str | None, str] | None:
        """A record of a type keyed from a record (``key = { from = ... }``) that now points at another one is keyed
        anew by that one's code, the next number of its counter, taken in this write's transaction (a write undone
        gives it back): ``(its key, its new key, the scope it left, the scope it is in)``. None: it keeps its key. The
        old key still finds it (``find_key``, by the ``record.rekeyed`` event this write puts on the track)."""
        if not rt.key_from or getattr(self, "_upgrading", False):
            return None
        path = rt.key_from["path"]
        was = self.resolve_ref(schema.ref_of(schema.first(before, path)))
        now = self.resolve_ref(schema.ref_of(schema.first(after, path)))
        key = (before.get("meta") or {}).get("key")
        if was == now or not key:
            return None
        self._scoped_key(rt, after)
        code = self.scope_code(rt, after)
        if key.rsplit("-", 1)[0] == code:
            return None
        return key, f"{code}-{self.db.next_seq(f'key:{code}')}", was, now

    # ------------------------------------------------------------------ manual order (nova/ranks.py)
    def _ranked_last(self, rt, data: dict) -> dict:
        """A new record of a type with a manual order (a field with ``rank = true``) that is given no place comes
        last, so a list in that order has a place to drop a row beside each of them. The order is the chain's, not one
        type's: a record is last among the records of every kind in the family it belongs to."""
        rf = schema.rank_field(rt)
        if rf is None or schema.first(data, rf["path"]) not in (None, "") or not isinstance(self.records, LocalRecordStore):
            return data
        kin = self.family(self.root_of(rt))
        top = self.db.records.find({"type": {"$in": kin}, f"data.{rf['path']}": {"$type": "string"}},
                                   sort=[(f"data.{rf['path']}", DESC)], limit=1, fields=["data"])
        try:
            last = schema.first(top[0]["data"], rf["path"]) if top else ""
            return schema.put(data, rf["path"], ranks.after(last if ranks.valid(last) else ""))
        except ValueError:
            return data  # a rank that cannot be split further: left unplaced, to be dragged

    def place(self, member: dict, ref: str, to: str, *, after: str | None = None, before: str | None = None, agreed: str | bool | None = None,
              keep_listed: bool = False, locked_out: bool = False) -> dict:
        """Move a record to another place it may be kept in (a space, a folder, or another record it may sit under, as its type says:
        ``places.moves_by_place``): ``to``, a reference ("Type/id"). Where a record is kept is not part of what it says, so a move
        changes only the record's place links, both of them: its owner is the place, and so is its parent, or none where the place
        is no record of its tree (a space). It makes no version, and the version, the content, the signatures, the approvals and
        the state are as they were, for a draft and for a record in force alike. It is one change on the track, ``record.moved``
        (where it was, where it is, by whom). The place's own rule (``Places.problem``) and every check of a write of the record are kept, and the
        member must be able to edit the record and read the place, and, in another space, to make one there. Moving it where it already is
        changes nothing. Refused, in words, and nothing is written. Returns the record as the member may read it.

        To another space it goes with everything under it, and gets the key and the workflow of that space (``nova/move_space.py``). That
        is asked first: ``MoveAsks`` has the question, and nothing has moved. ``agreed``: the mark of the question that the person
        said yes to (True: from Nova's own code, which asks nobody). ``keep_listed``: the space it leaves goes on listing it.
        ``locked_out``: everyone is, meanwhile (``move_locked_out``), so it may be more than one transaction holds.

        Its place among the records there (``nova/order.py``) is part of where it is kept: ``after`` (the record it is put under)
        and ``before`` (the one it is put above), either or both, put it between them, there or where it already is; whoever may
        move a record may do so, and it makes no version either. Put in order where it is, it is one ``record.placed`` on the
        track, and a record of any type kept under another may be (one ``moves_by_place`` never moves, too). With neither, it
        comes last where somebody has put the records in order, and is read by its title where nobody has."""
        ref = self.resolve_ref(ref) or ref
        rtype, rid = ref.split("/", 1)
        rt = self._type(rtype)
        above, below = after, before
        fixed = "" if moves_by_place(self, rt) else (f"{schema.a_an(schema.mid_sentence(rt.label))} does not sit under the record that "
                                                     f"owns it, so it is not moved to a place")
        if fixed and not (above or below):
            raise Invalid(fixed)
        self.require_writer(member, ref, f"move {self.records_words(rtype)} to another place")
        target = self.resolve_ref(to) or to
        with self.db:
            before = self.records.read(rtype, rid)
            if not before:
                raise NotFound(f"there is no {ref}")
            rt = self.type_for(rt, before)
            self._check_reach_before(member, rt, ref, before)
            self.refuse_deleted(before, "moved")
            was = kept_at(rt, before)
            if (above or below) and was and not rt.part_of and self.resolve_ref(was) == target:
                return self._put_in_order(member, rt, ref, before, target, above, below)
            if fixed:
                raise Invalid(fixed)
            self._place_at(member, rt, ref, before, target, above=above, below=below, agreed=agreed, keep_listed=keep_listed, locked_out=locked_out)
            return self.face_of(member, self.records.read(rtype, rid))

    def _place_at(self, member: dict, rt, ref: str, before: dict, target: str, *, above: str | None = None, below: str | None = None,
                  agreed: str | bool | None = None, keep_listed: bool = False, locked_out: bool = False, more: dict | None = None) -> None:
        """``place``, in its transaction, once the record is read and may be written: ``target``, the place by reference. ``more``: what the
        event says beside the move (the import it came with)."""
        rtype, rid = ref.split("/", 1)
        if not isinstance(target, str) or "/" not in target:
            raise Invalid(f"There is no place {target!r} to move it to.")
        after = self._section_left_behind(rt, before, self._kept_in(rt, before, target))
        links = lambda r: (schema.ref_of(schema.first(r, rt.owner["path"])), self.parent_of(rt, r))  # noqa: E731
        if links(after) == links(before):
            return
        self._check_reach_after(member, rt, ref, before, after)   # before anything is said of the place, or that there is none
        self._check_refs_readable(member, rt, after, before)
        if self.records.read(*target.split("/", 1)) is None:
            raise Invalid(f"There is no place {target!r} to move it to.")
        self._check_given_a_place(member, rt, before, after)
        why = self.places(member).problem(rt, target, rec=before)
        if why:
            raise Invalid(why)
        self._check_edit_by(member, rt, ref, before, after, None)
        self._check_owner_kept(rt, ref, before, after)
        self._check_package_lock(rt, before, after, member, None)
        self._check_record(rt, after, before, member)
        going = self._leaving(member, rt, ref, before, after)   # what goes to another space with it, as it is before it goes
        rank = self._rank_between(member, ref, target, above, below)[0] if above or below else self.last_under(rt, after)
        rec = self.records.place(rtype, rid, after, rank=rank)
        self._relink(rt, rec)
        others_open = self._parts_follow_scope(rt, ref, before, rec)
        data = {"from": kept_at(rt, before), "to": target, "field": rt.owner["field"], **({"rank": rank["at"]} if rank else {}), **(more or {})}
        if going is None:
            self.work_goes_back(member, others_open, cause=self.track.append(member, "record.moved", ref, data=data))
        else:
            self._moved_over(member, going, target, data, agreed=agreed, keep_listed=keep_listed, locked_out=locked_out, others_open=others_open)

    def _kept_in(self, rt, rec: dict, place: str) -> dict:
        """``rec`` as it is when it is kept in ``place``: it leaves what it sat under, whatever that was, and sits under the place if that is
        in its tree."""
        rec = schema.put(rec, rt.owner["path"], place)
        if rt.parent and rt.parent != rt.owner["field"]:
            rec = schema.put(rec, rt.field(rt.parent)["path"], None)
        return {k: v for k, v in self.owner_follows_parent(rt, None, rec).items() if v is not None}

    @staticmethod
    def _section_left_behind(rt, before: dict, after: dict) -> dict:
        """``after``, in no section where the record goes to another place and the section it was in is one of the place it leaves: a
        ``section`` field with ``same`` (the owner's sections are the owner's own). One named in the same write is kept, and checked."""
        def ref(r: dict, f: dict):
            v = schema.first(r, f["path"])
            return schema.ref_of(v) if isinstance(v, dict) else v
        for f in rt.fields:
            if not (f.get("section") and f.get("same")) or not ref(after, f) or ref(after, f) != ref(before, f):
                continue
            of = rt.field(f["same"])
            if of and ref(after, of) != ref(before, of):
                after = {k: v for k, v in schema.put(after, f["path"], None).items() if v is not None}
        return after

    @staticmethod
    def _only_listed(rt, before: dict, after: dict) -> bool:
        """Whether a write changes where the record is listed (``schema.listed_paths``), and nothing else of it."""
        def rest(r: dict) -> dict:
            for path in schema.listed_paths(rt):
                r = schema.put(r, path, None)
            return {k: v for k, v in r.items() if k != "meta" and v is not None}
        bare = lambda r: {k: v for k, v in r.items() if k != "meta"}  # noqa: E731
        return bool(schema.listed_paths(rt)) and bare(before) != bare(after) and rest(before) == rest(after)

    def _write_listed(self, member: dict, rt, ref: str, before: dict, after: dict, cause: int | None, run_id: str | None) -> dict:
        """Write where a record is listed: no version, and the version, the signatures and the state are as they were, as ``place``
        leaves them. ``record.placed`` on the track says the fields (``listed``: ``{name: [from, to]}``). Nobody who follows the
        record is told: nothing they would read has changed."""
        rec = self.records.place(*ref.split("/", 1), after, rank=(before.get("meta") or {}).get("rank"))
        self._relink(rt, rec)
        self._parts_follow_scope(rt, ref, before, rec)
        value = lambda r, f: schema.ref_of(v) if isinstance(v := schema.first(r, f["path"]), dict) else v  # noqa: E731
        fields = [f for f in rt.fields if (f.get("rank") or f.get("section")) and value(before, f) != value(rec, f)]
        self.track.append(member, "record.placed", ref, cause=cause, run_id=run_id,
                          data={"listed": {f["name"]: [value(before, f), value(rec, f)] for f in fields}})
        return rec

    def place_record(self, member: dict, ref: str, *, after: str | None = None, before: str | None = None,
                     rank: str | None = None, sections: str | None = None, section: str | None = None,
                     expected_version: str | None = None, list_of: tuple[str, int, str] | None = None, agreed: str | None = None,
                     keep_listed: bool = False) -> dict:
        """Put a record in a place in its type's manual order: between the records it was dropped between, ``after``
        (the one above it) and ``before`` (the one below it), each a record's id (or ``Type/id`` of its family), either
        None at an end of the list. It is given a rank halfway between theirs (``nova/ranks.py``), so it alone changes.
        The order is where the record is, not what it says, so this makes no version (``_write_listed``), and neither does
        another section where the field that says it is a ``section``; any other field it is dropped by is content, and
        makes one. The hub's transactions are one after the other: of two people who drop a row between the same two, the second
        is put between the records as the first left them. ``rank``: the field that keeps the order, when the type's
        is not the only way to say it (None: the type's own). ``sections`` (a reference field) with ``section`` (the
        record it points at, "" for none): the row was dropped in another section, and the field is set in the same
        write. ``expected_version`` is asked only of a write of content: a drag puts nobody's edit away. ``list_of``: the list it was dropped on, ``(view id, the widget's place in it from 1, the record the
        view is of or "")``; a list whose ``sections`` say ``where`` offers only the records that hold it, and a row
        is not moved into another. ``agreed``, ``keep_listed``: as ``place`` has them, for a list whose sections are the places its
        records are kept in. Refused, in words, to someone who may not edit the record, for a type with no
        field that keeps an order, for a ``sections`` field that is not a reference, for a section the list does not
        offer, and for neighbours that do not hold an order."""
        ref = self.resolve_ref(ref) or ref  # named by a type above its own (a list of the family): the record's own
        rtype, _, rid = ref.partition("/")
        rt = self._type(rtype)
        if not self.listed(member, "edit", ref):
            raise Denied(f"{member['name']} may not edit {schema.mid_sentence(rt.label)} records, and putting one in a place is "
                         f"editing it")
        rf = rt.field(rank) if rank else schema.rank_field(rt)
        if rank and (rf is None or not rf.get("rank")):
            raise Invalid(f"{(rf or {}).get('label') or rank} is not a field that keeps an order (\"rank\": true), so "
                          f"{schema.mid_sentence(rt.label)} records are not placed by it")
        if rf is None:
            raise Invalid(f"{rt.label} has no field that keeps an order (a string field with rank = true), so its "
                          f"records are not placed by hand")
        sf, to = None, None
        if sections is not None:
            sf = rt.field(sections)
            if sf is None:
                raise Invalid(f"{rt.label} has no field {sections!r} to split a list by")
            if sf["type"] != "reference" or sf.get("list") or "*" in sf["path"]:
                raise Invalid(f"{sf['label']} is not a reference to one record, so a list cannot be split into "
                              f"sections by it and a row is not dropped into one")
            to = (section or "").strip() or None
            if to and "/" not in to:
                raise Invalid(f"a section is a record ({'/'.join(sf['target'][:1] or ['Type'])}/id), not {to!r}")
        with self.db:
            return self._place_listed(member, rt, ref, rf, sf, to, after, before, expected_version, list_of, agreed=agreed,
                                      keep_listed=keep_listed)

    def _place_listed(self, member: dict, rt, ref: str, rf: dict, sf: dict | None, to: str | None, after: str | None, before: str | None,
                      expected_version: str | None, list_of: tuple[str, int, str] | None, **moved) -> dict:
        """``place_record`` once it is known by which fields (``rf`` the rank, ``sf`` the section): read and write in one step."""
        rid = ref.partition("/")[2]
        rec = self.read_record(member, ref, raw=True)
        if sf is not None and to and list_of and list_of[0] and to != schema.ref_of(schema.first(rec, sf["path"])):
            from . import views as viewmod  # moved to a section: one the list offers
            why = viewmod.section_refusal(self, member, list_of[0], list_of[1], list_of[2], to)
            if why:
                raise Invalid(why)
        mine = [n for n in (after, before) if n]
        if len(set(mine)) != len(mine) or any(n in (rid, ref) for n in mine):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} is put between two other records, not beside itself")

        def neighbour(n: str | None) -> str | None:  # its rank: None when it has none (not yet placed)
            if not n:
                return None
            nref = n if "/" in n else f"{self.root_of(rt)}/{n}"
            nref = self.resolve_ref(nref) or nref  # a bare id, or one named by a type above its own: the record's
            nrt = self.record_type(nref.split("/", 1)[0])
            if nrt is None or not (nf := nrt.field(rf["name"])) or not nf.get("rank") or nf["path"] != rf["path"]:
                # beside a record of the same order: one that keeps its place in the same field (kinds of a family)
                raise Invalid(f"{nref} is not {schema.a_an(schema.mid_sentence(rt.label))}, so {schema.a_an(schema.mid_sentence(rt.label))} is not placed beside it")
            got = self.read_record(member, nref)  # as they may read it: a rank they may not read is none
            v = schema.first(got, rf["path"])
            return v if isinstance(v, str) and v else None
        low, high = neighbour(after), neighbour(before)
        if after and low is None:
            raise Invalid(f"the {schema.mid_sentence(rt.label)} it was dropped under has no place in the order yet, so there is "
                          f"nowhere to put it after that one: drop it at the top, or reload the list")
        if low is not None and high is not None and low >= high:
            raise Invalid(f"the two {schema.mid_sentence(rt.plural)} it was dropped between are no longer in that order (someone "
                          f"placed them since this list was drawn): reload the list and drop it again")
        # what is next to them now, on this list or not: a row put there since the page was read, one its reader is not shown
        path, kin = f"data.{rf['path']}", self.family(self.root_of(rt))

        def beside(at: dict, way: int) -> str | None:
            row = self.db.records.find_one({"type": {"$in": kin}, "_id": {"$ne": ref}, path: {"$type": "string", **at}}, sort=[(path, way)], fields=["data"])
            v = schema.first(row["data"], rf["path"]) if row else None
            return v if ranks.valid(v) else None
        floor = low or (beside({"$lt": high}, DESC) if high else None) or ""
        ceiling = beside({"$gt": low}, ASC) if low else high
        here = schema.first(rec, rf["path"])
        between_them = isinstance(here, str) and ranks.valid(here) and here > floor and (not (high or ceiling) or here < (high or ceiling))
        after_rec = rec
        if not between_them:  # one already between them keeps its rank: only its section may change
            try:
                after_rec = schema.put(after_rec, rf["path"], ranks.between(floor, ceiling) if ceiling else ranks.after(floor))
            except ValueError:
                raise Invalid(f"there is no room left in the order between those two {schema.mid_sentence(rt.plural)} (their "
                              f"places were split too many times): move one of them first") from None
        if sf is not None and to != schema.ref_of(schema.first(rec, sf["path"])):
            after_rec = schema.put(after_rec, sf["path"], {"reference": to} if to else None)
        change = {k: after_rec.get(k) for k in {p["path"].split(".")[0] for p in (rf, sf) if p}
                  if after_rec.get(k) != rec.get(k)}
        if not change:
            return self.redact(member, rec)  # already there: nothing to write
        only_place = self._only_listed(rt, rec, after_rec)
        return self.update_record(member, ref, change, expected_version=None if only_place else expected_version, placed=True,
                                  **moved)

    def stamped(self, rt, t: dict, rec: dict, mover: dict, at: datetime | None = None) -> dict:
        """The record as the move ``t`` stamps it (``stamp``): a member field set to who made the move (none, when no
        member made it: an automation of its own), a date to the organization's today, a time to the instant; ``at``
        (an instant) is the time they read, so a signature computed first covers what the move then writes."""
        if not t.get("stamp"):
            return rec
        from . import clock
        wall = clock.local(at or self.engine.instant(), self.engine.zone())  # as records keep times: wall time
        who = mover.get("id") if mover and mover.get("kind") in ("person", "agent") else None
        for n in t["stamp"]:
            f = rt.field(n)
            value = who if f["type"] == "member" else wall.date().isoformat() if f["type"] == "date" \
                else wall.replace(microsecond=0).isoformat()
            rec = schema.put(rec, f["path"], value)
        return {k: v for k, v in rec.items() if v is not None}

    def _check_stamps_kept(self, rt, before: dict, after: dict) -> None:
        """A field a move stamps (``stamp``) is written by that move alone, in its own write: no person, workflow or
        tool sets it otherwise, so it always names who made the move. Records a pack upgrade carries over are taken
        as they were."""
        if getattr(self, "_upgrading", False):
            return
        for n in sorted(schema.stamped(rt)):
            f = rt.field(n)
            if schema.first(before, f["path"]) != schema.first(after, f["path"]):
                moves = [t["label"] for t in rt.lifecycle["transition"] if n in t.get("stamp", [])]
                raise Invalid(f"{f['label']} is set by the move that stamps it ({' or '.join(moves)}), "
                              f"not written by hand")

    @staticmethod
    def move_requires_refusal(rt, t: dict, rec: dict, *, bare: bool = False) -> str | None:
        """Why a move's ``requires`` refuse it for the record as it would be once moved: the fields it requires that
        are empty there (spaces say nothing), named in words; None when each holds something. ``bare``: only what to
        fill in, without the ``to move a job to done`` that leads it (for a refusal that says its own lead)."""
        blank = lambda v: (v.strip() if isinstance(v, str) else v) in (None, "", [], {})  # noqa: E731
        empty = [rt.field(n)["label"] for n in t.get("requires", []) if blank(schema.first(rec, rt.field(n)["path"]))]
        if not empty:
            return None
        if bare:
            return f"fill in {', '.join(empty)}"
        return (f"to move {schema.with_article(schema.mid_sentence(rt.label))} to {schema.mid_sentence(rt.state_label(t['to']))}, "
                f"fill in {', '.join(empty)}")

    def move_check_refusal(self, rt, ref: str, t: dict, rec: dict, *, bare: bool = False, member: dict | None = None) -> str | None:
        """Why a move's checks (``[[lifecycle.transition.check]]``) refuse it for the record as it would be once
        moved, in the pack's words; None when they hold. The parts and the records pointing at it that a check reads
        are read for the hub, whatever the mover may see: the refusal says only the check's message. A check that
        names code (``code``) is run as :meth:`code_check_problems` runs it, and says its own problems (one it says as a
        ``schema.Sentence`` is a whole sentence, said alone, whatever ``bare`` is). ``bare``: only
        what does not hold, without the ``to move a job to done`` that leads it. ``member``: whom the words are for."""
        checks = t.get("check") or []
        if not checks:
            return None
        named = sorted({p for c in checks for p in c["parts"]})
        parts = {pid: self._parts_for_check(ref, pid) for pid in named}
        linked: dict = {}
        for key in sorted({k for c in checks for k in c.get("linked") or []}):
            tid, fname = key.split(".", 1)
            linked.setdefault(tid, {})[fname] = self._linked_for_check(ref, tid, fname)
        today = self.engine.now().date().isoformat()
        ctx = schema.check_context(rt, rec, today, parts, linked)
        failed = []
        for c in checks:
            if not c.get("code"):
                if not schema.check_holds(c, ctx):
                    failed.append(c["message"])
            elif expr.holds(c.get("when"), ctx):  # while its when holds (none: always)
                failed += self.code_check_problems(rt, c["code"], ctx["record"], today, member=member)
        if not failed:
            return None
        if all(isinstance(p, schema.Sentence) for p in failed):  # each says itself: nothing leads it
            return schema.Sentence(" ".join(failed))
        if bare:
            return "; ".join(failed)
        return (f"to move {schema.with_article(schema.mid_sentence(rt.label))} to {schema.mid_sentence(rt.state_label(t['to']))}: "
                f"{'; '.join(failed)}")

    def code_check_problems(self, rt, code: str, record: dict, today: str, before: dict | None = None,
                            member: dict | None = None) -> list[str]:
        """What a move's check that names code (``code = "<id>"``: ``CHECKS`` in a pack's or module's pack.py) says
        does not hold of ``record`` (the record as it would be once moved, by its field names and as stored), in
        words; [] when it holds. It is given ``hub`` (to read what the organization has on file: its settings, other
        records), ``today``, ``record_type`` (its type) and ``member`` (whom its words are for, so that it names no record they may
        not be told of) when it takes them; it reads, never writes. It fails closed: a check that is not loaded (its code waits for review, or nothing brings it) refuses the move."""
        fn = (self.pack.checks if self.pack else {}).get(code)
        if fn is None:
            why = self.code_not_running("type", rt.id) if self.pack else None
            return [f"it cannot be checked now ({code}): the code that checks it is not running"
                    + (f" ({why})" if why else "")]
        problems = fn(record, **packmod.taken(fn, hub=self, today=today, record_type=rt, before=before, member=member)) or []
        if isinstance(problems, str):
            problems = [problems]
        return [p if isinstance(p, schema.Sentence) else str(p) for p in problems if p]

    def code_move_writes(self, rt, t: dict, ref: str, rec: dict) -> dict:
        """What a move that names code (``writes = "<id>"``: ``WRITES`` in a pack's or module's pack.py) writes besides
        the fields it asks for: ``{field name: value}``, worked out from ``rec`` (the record as it would be once
        moved, by its field names and as stored). It is given ``hub``, ``ref``, ``today`` and ``record_type`` when it
        takes them, and reads, never writes. A field it names must be one of the type's, and not the state. It fails
        closed: code that is not loaded refuses the move."""
        code = t.get("writes")
        if not code:
            return {}
        fn = (self.pack.writes if self.pack else {}).get(code)
        if fn is None:
            why = self.code_not_running("type", rt.id) if self.pack else None
            raise Invalid(f"it cannot be moved now ({code}): the code that works out what it writes is not running"
                          + (f" ({why})" if why else ""))
        today = self.engine.now().date().isoformat()
        said = fn({**schema._named_values(rt, rec), **rec},
                  **packmod.taken(fn, hub=self, ref=ref, today=today, record_type=rt)) or {}
        out = {}
        for n, v in said.items():
            f = rt.field(n)
            if f is None or f["path"] == rt.lifecycle["path"]:
                raise Invalid(f"{code} writes {n!r}, which is not a field of {schema.with_article(schema.mid_sentence(rt.label))} "
                              f"that a move may write")
            out[n] = v
        return out

    def _parts_for_check(self, ref: str, pid: str) -> list[dict]:
        """A record's parts of type ``pid`` as a move's check reads them: each ``{record, signed}``, ``signed``
        the meanings of its signatures that cover it as it is now."""
        prt = self.record_type(pid)
        if prt is None or not prt.part_of:
            return []
        out = []
        for r in self.without_gone(self._part_records(ref, prt)):
            sigs = self._signatures_of(f"{r['resourceType']}/{r['id']}", r)
            out.append({"record": {**schema._named_values(prt, r), **r},
                        "signed": sorted({s["meaning"] for s in sigs if s["current"] and s["valid"] and s["meaning"]})})
        return out

    def _linked_for_check(self, ref: str, tid: str, fname: str, limit: int | None = None) -> list[dict]:
        """The records of type ``tid`` (its family) whose reference field ``fname`` names ``ref`` (one reference, or
        an item of a list), as a move's check reads them: each ``{record, signed}``, as a part is. ``limit``: it
        stops reading after one more than that many, so a caller can tell there are more."""
        lrt = self.record_type(tid)
        f = lrt.field(fname) if lrt else None
        hand = f is None and lrt is not None and any(x["rel"] == fname for x in lrt.links)  # a link made by hand
        if not hand and (f is None or f["type"] != "reference"):
            return []
        out, seen = [], set()
        for x in self.db.links.find({"to_ref": ref, "rel": fname if hand else f["rel"], "from_ref": self.family_rx(tid),
                                     **({"hand": True} if hand else {})}, fields=["from_ref"]):
            if x["from_ref"] in seen:
                continue
            seen.add(x["from_ref"])
            r = self.records.read(*x["from_ref"].split("/", 1))
            if not r or self.is_gone(r) or (not hand and ref not in {schema.ref_of(v) for v in schema.get(r, f["path"])}):
                continue
            if limit is not None and len(out) > limit:
                break
            rrt = self.record_type(r["resourceType"]) or lrt
            sigs = self._signatures_of(x["from_ref"], r)
            out.append({"record": {**schema._named_values(rrt, r), **r},
                        "signed": sorted({s["meaning"] for s in sigs if s["current"] and s["valid"] and s["meaning"]})})
        return out

    def _move_signed(self, rt, t: dict, signature: int | None) -> None:
        """A transition with ``sign`` is made only by a person's signature with that meaning (``move_record`` with
        one, or a ``[[signature]]`` that ``moves_to`` there): never by an agent, a workflow or a plain edit."""
        if not t.get("sign"):
            return
        ev = self.db.events.find_one({"_id": signature}) if signature is not None else None
        sg = ((ev or {}).get("data") or {}).get("signed") or {}
        meant = {t["sign"], *(f"{t['sign']}, approved alone, {how}" for how in (self.ALONE_AS.values() if sg.get("power") else ()))}   # (``approve_record``)
        if not ev or not ev.get("signature") or ev.get("actor_kind") != "person" or sg.get("meaning") not in meant:
            raise Denied(f"moving {schema.a_an(schema.mid_sentence(rt.label))} to {schema.mid_sentence(rt.state_label(t['to']))} is signed "
                         f"{t['sign']!r} by the person who moves it")

    # ------------------------------------------------------------------ signatures on any record
    def _own_digest(self, rec: dict, *, state: bool = False, notes: bool = False, listed: bool = False) -> str:
        """The record's own contents, without its housekeeping (meta) or, unless ``state``, where it is in its
        lifecycle, so the move a signature makes (approved, closed) does not leave it covering nothing; nor, unless
        ``state`` or ``notes``, a workflow's notes on it (``note = true``: what another record's work traces on it, a
        note column left out of each row), which are not what it says; nor, unless ``listed``, where it is listed (its rank,
        its section: a drag makes no version). A record another one pins is hashed whole
        (``state``): its moves and notes are changes the pinning record's signature did not see."""
        from .track import canonical
        rt = self.record_type_for_reading(rec.get("resourceType", "")) if rec.get("resourceType") else None
        if rt:
            rec = schema.exact(rt, rec)  # 12.3 and 12.30 are the same value of a field kept at two places
        if rt and rt.only_aside:   # it goes through no stages: what it says is the same with its first state as with none
            path = rt.lifecycle["path"].split(".")
            rec = schema.set_in(rec, path, None) if not state or rt.state_of(rec) == rt.lifecycle["initial"] else rec
        elif rt and rt.lifecycle and not state:
            rec = schema.put(rec, rt.lifecycle["path"], None)
        if rt and not (state or notes):
            rec = schema.unnoted(rt, rec)
        for path in schema.listed_paths(rt) if not listed else ():
            rec = schema.put(rec, path, None)
        if rt and not notes and rt.dropped_notes:   # a note the type no longer has: signed without it, then and now
            rec = {k: v for k, v in rec.items() if k not in rt.dropped_notes}
        return hashlib.sha256(canonical(self._first_named({k: v for k, v in rec.items() if k != "meta"})).encode()).hexdigest()

    def _record_digests(self, rec: dict) -> set[str]:
        """Every hash a signature on what ``rec`` says now may have: as it is made now, and as it was before its type marked
        its notes, and before a record's rank was left out of it."""
        rt = self.record_type_for_reading(rec.get("resourceType", "")) if rec.get("resourceType") else None
        noted = (False, True) if rt and schema.notes(rt) else (False,)
        return {self._record_digest(rec, notes=n, listed=x) for n in noted for x in ((False, True) if schema.listed_paths(rt) else (False,))}

    def _record_digest(self, rec: dict, *, notes: bool = False, listed: bool = False) -> str:
        """What a signature covers: the record's own contents (its notes aside, unless ``notes``: how a signature
        given before its type marked them was hashed; ``listed``: with its rank, as one given before that was left out), and, for a type that pins records (``pin = true``) or
        covers its parts (``covers``), what each of those says now: a change to a pinned record (a move included) or
        a covered part leaves the signature not current. A record that pins and covers nothing is covered by its own
        digest."""
        from .track import canonical
        own = self._own_digest(rec, notes=notes, listed=listed)
        rt = self.record_type_for_reading(rec.get("resourceType", "")) if rec.get("resourceType") else None
        if not rt or not (schema.pins(rt) or rt.covers or rt.package):
            return own
        pins = {}
        for f in schema.pins(rt):
            for ref in self._pin_refs(f, rec):
                there = self.records.read(*ref.split("/", 1))
                pins[ref] = self._own_digest(there, state=True, listed=listed) if there else None
        parts = {}
        for t in rt.covers:
            prt = self.record_type_for_reading(t)
            if prt and rec.get("id"):
                for p in self._part_records(f"{rec['resourceType']}/{rec['id']}", prt):
                    parts[f"{p['resourceType']}/{p['id']}"] = self._own_digest(p, notes=notes, listed=listed)
        contents = {}
        if rt.package and rec.get("id"):  # a package: what each record it governs says (not where it is in its lifecycle)
            contents = self._content_digests(f"{rec['resourceType']}/{rec['id']}", notes=notes, listed=listed)
        if not pins and not parts and not contents:
            return own
        whole = {"own": own, "pins": pins, "parts": parts, **({"contents": contents} if rt.package else {})}
        return hashlib.sha256(canonical(self._first_named(whole)).encode()).hexdigest()

    def _content_digests(self, ref: str, *, notes: bool = False, listed: bool = False) -> dict[str, str]:
        """What each record a package governs says now, by ref: its own digest (``_own_digest``: not its state)."""
        out = {}
        for c in self.package_contents(ref):
            there = self.records.read(*c.split("/", 1))
            if there is not None:
                out[c] = self._own_digest(there, notes=notes, listed=listed)
        return out

    def _manifest(self, rec: dict) -> dict | None:
        """What a signature on a package covers, by ref: the version of each record it governs and its digest, so the
        contents exactly as signed can be read back (``package_as_signed``) while they are revised again. None: the
        record is no package."""
        rt = self.record_type_for_reading(rec.get("resourceType", "")) if rec.get("resourceType") else None
        if not rt or not rt.package or not rec.get("id"):
            return None
        return {c: {"version": self.record_version(c), "digest": d}
                for c, d in self._content_digests(f"{rec['resourceType']}/{rec['id']}").items()}

    def _signed_extra(self, rec: dict) -> dict:
        """The manifest a signature on a package carries, as the keys to add to what it signs (none for any other)."""
        m = self._manifest(rec)
        return {} if m is None else {"manifest": m}

    def package_as_signed(self, member: dict, ref: str, sig: dict) -> dict[str, dict]:
        """The records a package governed when it was signed (``sig``: one of ``signatures``), each as it stood then (the
        version the manifest pins, where it was kept then), as ``member`` may read them: ``{ref: record}``. A record they
        may not read, or one that has no such version, or is withheld from them (``reachable``), is left out."""
        out = {}
        for c, m in (sig.get("manifest") or {}).items():
            ctype, cid = c.split("/", 1)
            row = self.db.record_versions.find_one({"type": ctype, "id": cid, "version": m["version"]}, fields=["data"])
            if row and self.may_read(member, ctype):
                seen = self.redact(member, self._placed_as_signed(c, row["data"], m, sig.get("seq")))
                if self.reachable([seen]):   # one withheld from the member's reach is left out, as in any list
                    out[c] = seen
        return out

    def _placed_as_signed(self, ref: str, data: dict, m: dict, seq: int | None) -> dict:
        """The version ``data`` of a record a manifest pins (``m``: its ``version`` and ``digest``), kept where it was when the
        signature ``seq`` was given. Moving a record makes no version (``place``), so one moved after its last version is
        still, in that version, where it was before; the digest signed covers where it was. When the version alone is not what
        was signed, the last move before the signature is put on it, and taken only if that is."""
        rt = self.record_type_for_reading(ref.split("/", 1)[0])
        if rt is None or not rt.owner or seq is None or m.get("digest") in (self._own_digest(data), self._own_digest(data, notes=True)):
            return data
        move = self.db.events.find_one({"subject": {"$in": self.refs_of(ref)}, "action": "record.moved", "seq": {"$lt": seq}},
                                       sort=[("seq", DESC)])
        if move is None:
            return data
        moved = schema.put(data, rt.owner["path"], move["data"]["to"])
        moved = {k: v for k, v in self.owner_follows_parent(rt, data, moved).items() if v is not None}
        return moved if m.get("digest") in (self._own_digest(moved), self._own_digest(moved, notes=True)) else data

    def _carried_by(self, ref: str, version: int, run: str | None) -> bool:
        """Whether every version of a record after ``version`` (0: from its first) was written by ``run``: the work
        that carried out a signed decision (a release that dates what it holds)."""
        if not run:
            return False
        ctype, cid = ref.split("/", 1)
        later = self.db.record_versions.find({"type": ctype, "id": cid, "version": {"$gt": version}}, fields=["run_id"])
        return bool(later) and all(v.get("run_id") == run for v in later)

    def _manifest_diff(self, ref: str, manifest: dict, run: str | None = None) -> tuple[list, list, list]:
        """(changed, added, removed): the refs a package governs now that say something other than the manifest it was
        signed with, that are new since, and that are gone (moved out, or never there). What ``run`` (the signing run)
        wrote after the signature is the decision carried out, and counts as signed."""
        now = self._content_digests(ref)
        changed = [c for c, m in manifest.items() if c in now and now[c] != m["digest"]
                   and not self._carried_by(c, m["version"], run)]
        added = [c for c in now if c not in manifest and not self._carried_by(c, 0, run)]
        return changed, added, [c for c in manifest if c not in now]

    def _manifest_words(self, member: dict, ref: str, manifest: dict, run: str | None = None) -> list[str]:
        """``_manifest_diff`` in words, each a clause: ``Budget changed``, ``Notes was added``, ``Old plan was removed``. It names only
        what ``member`` may read; where nothing they may read changed, that what it holds changed."""
        reach, every = self.reach(member), self._manifest_diff(ref, manifest, run)
        changed, added, removed = ([r for r in refs if self.may_read(member, r.split("/", 1)[0]) and not self.kept_from(member, r, reach=reach)]
                                   for refs in every)

        def names(refs: list[str]) -> str:
            got = [self.title(self.records.read(*r.split("/", 1))) or self.key_of(r) or r for r in refs]
            return _and(got) if len(got) <= 3 else f"{', '.join(got[:3])} and {len(got) - 3} more"
        out = []
        if changed:
            out.append(f"{names(changed)} changed")
        if added:
            out.append(f"{names(added)} {'was' if len(added) == 1 else 'were'} added")
        if removed:
            out.append(f"{names(removed)} {'was' if len(removed) == 1 else 'were'} removed")
        return out or (["what it holds changed"] if any(every) else [])

    # ------------------------------------------------------------------ what a record pins and closes
    @staticmethod
    def _pin_items(f: dict, rec: dict | None) -> list:
        v = schema.first(rec, f["path"]) if rec else None
        return [] if v is None else list(v) if f.get("list") and isinstance(v, list) else [v]

    def _pin_refs(self, f: dict, rec: dict | None) -> list[str]:
        return [r for r in (schema.ref_of(x) for x in self._pin_items(f, rec)) if r]

    def _pinned(self, rt, before: dict | None, after: dict, repin: dict | None = None) -> dict:
        """A pinned reference (``pin = true``) keeps the version and hash of the record it points at as it was when
        the reference was given: ``{reference, version, sha256}``. One kept from before keeps its pin, whatever the
        write says; a new one is pinned now; only ``repin`` moves a pin on. Nobody writes a pin by hand."""
        for f in schema.pins(rt):
            items = self._pin_items(f, after)
            if not items:
                continue
            had = {schema.ref_of(x): x for x in self._pin_items(f, before) if isinstance(x, dict) and "version" in x}
            move = (repin or {}).get(f["name"], ()) if repin is not None else ()
            out = []
            for x in items:
                ref = schema.ref_of(x)
                if not ref:
                    out.append(x)
                    continue
                if ref in had and not (f["name"] in (repin or {}) and (move is None or ref in move)):
                    out.append(had[ref])
                    continue
                there = self.records.read(*ref.split("/", 1)) if schema.REF_TEXT.fullmatch(ref) else None
                pin = {"reference": ref, "version": self.record_version(ref) if there else 0,
                       "sha256": self._own_digest(there, state=True) if there else None}
                if isinstance(x, dict) and x.get("display"):
                    pin["display"] = x["display"]
                out.append(pin)
            after = schema.put(after, f["path"], out if f.get("list") else out[0])
        return after

    def pins_behind(self, rt, rec: dict) -> list[dict]:
        """The records ``rec`` pins that have changed since: {field, reference, version, now}."""
        out = []
        for f in schema.pins(rt):
            for x in self._pin_items(f, rec):
                ref = schema.ref_of(x)
                if not ref or not isinstance(x, dict) or "version" not in x:
                    continue
                now = self.record_version(ref)
                if now != x["version"]:
                    out.append({"field": f["name"], "reference": ref, "version": x["version"], "now": now})
        return out

    def refuse_pins_behind(self, rt, rec: dict, member: dict | None = None) -> None:
        """A signature covers the records a record pins as they are now: while one has changed since it was pinned,
        nothing is signed (by ``sign_record`` or a signed move) until the pin is moved on. Each version is named as
        ``member`` knows it (``version_words``)."""
        for b in self.pins_behind(rt, rec):
            word, was = self.version_words(member, b["reference"], b["version"])
            now = self.version_words(member, b["reference"])
            raise Invalid(f"{rt.label} pins {self.key_of(b['reference']) or b['reference']} at {word} {was}; "
                          + (f"it is at {now[0]} {now[1]}" if now != (word, was) else "it has changed since")
                          + ": update the pin, then sign")

    def version_words(self, member: dict | None, ref: str, version: int | None = None, signed: bool = False) -> tuple[str, str]:
        """How a version of a record (None: the one now) is named to ``member``, as (word, value): by the field its
        type numbers its versions by (``version``: a document's revision), as that version held it, ("revision",
        "4"); else, or where they may not read that field, by the hub's own count of the record's writes ("version",
        "3"), which is what a pin keeps. ``signed``: the version is one a signature was given on: a revision is numbered
        by the move the signature approves, so where that version holds no number yet it is the one the record held at
        the next version that does (the first approval of a document signs what becomes its revision 1)."""
        n = self.record_version(ref) if version is None else version
        rtype, rid = ref.split("/", 1)
        rt = self.record_type_for_reading(rtype)
        f = next((x for x in rt.fields if x["path"] == rt.version), None) if rt is not None and rt.version else None
        if f is not None and member is not None and self.may_read(member, rtype) and visibility.may_field(self, member, f):
            row = self.db.record_versions.find_one({"type": rtype, "id": rid, "version": n})
            v = schema.first(row["data"], f["path"]) if row else None
            if v in (None, "") and signed and row:   # numbered by the move it was signed for: the next version that holds one
                for later in self.db.record_versions.find({"type": rtype, "id": rid, "version": {"$gt": n}},
                                                          sort=[("version", ASC)], fields=["version", "data"]):
                    v = schema.first(later["data"], f["path"])
                    if v not in (None, ""):
                        break
            if v not in (None, "") and not isinstance(v, (bool, dict, list)):
                return (f["label"] if f["label"][:2].isupper() else f["label"].lower()), str(v)
        return "version", str(n)

    def repin(self, member: dict, ref: str, field: str, target: str | None = None, *, cause: int | None = None,
              run_id: str | None = None) -> dict:
        """Move a pin (or every pin in the field) on to the version of its record now: "Use version M". It is a
        change to the record like any other, by someone who may write it, and it leaves earlier signatures on it not
        current."""
        rt = self._type(ref.split("/", 1)[0])
        f = rt.field(field)
        if not f or not f.get("pin"):
            raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} has no pinned reference {field!r}")
        rec = self.records.read(*ref.split("/", 1))
        if not rec:
            raise NotFound(f"there is no {ref}")
        if target is not None and target not in self._pin_refs(f, rec):
            raise Invalid(f"{ref}'s {f['label'].lower()} does not point at {target}")
        return self.update_record(member, ref, {}, cause=cause, run_id=run_id,
                                  _repin={f["name"]: None if target is None else [target]})

    def _sealed_write(self, rt, old, before: dict, after: dict) -> bool:
        """A record in a sealed state (``schema.sealed``) is changed by no one. A write that changes nothing is
        dropped (True: nothing to write)."""
        bare = lambda r: {k: v for k, v in r.items() if k != "meta"}
        if bare(before) == bare(after):
            return True
        raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(old))} is final: nothing changes it")

    def _part_records(self, ref: str, prt, exact: bool = False) -> list[dict]:
        """The records of part type ``prt`` (or a type under it; ``exact``: of it alone, as a record's page lists
        each part type) that are part of ``ref`` (read for the hub, whoever asks)."""
        f = prt.field(prt.part_of["field"])
        rows = self.db.links.find({"to_ref": ref, "rel": f["rel"] if f else prt.part_of["field"],
                                   "from_ref": {"$regex": f"^{re.escape(prt.id)}/"} if exact
                                   else self.family_rx(prt.id)})
        return [r for r in (self.records.read(*x["from_ref"].split("/", 1)) for x in rows)
                if r and schema.ref_of(schema.first(r, prt.part_of["path"])) == ref]

    def _check_part_lock(self, rt, before: dict | None, after: dict, member: dict, run_id: str | None) -> None:
        """A part that its record covers (``covers``) is not added or changed while that record is locked, unless by
        its workflow, and by no one while it is final."""
        if not rt.part_of:
            return
        if before is not None and {k: v for k, v in before.items() if k != "meta"} == \
                {k: v for k, v in after.items() if k != "meta"}:
            return
        owner = schema.ref_of(schema.first(after, rt.part_of["path"]))
        ort = self.record_type_for_reading(owner.split("/", 1)[0]) if owner else None
        if not ort or not any(rt.is_a(c) for c in ort.covers) or not ort.lifecycle:
            return
        rec = self.records.read(*owner.split("/", 1))
        st = schema.first(rec, ort.lifecycle["path"]) if rec else None
        if schema.sealed(ort, st) or (self.marked(rec, "locked") and not self._by_workflow(member, run_id)):
            raise Invalid(f"{self.key_of(owner) or owner} is {schema.mid_sentence(ort.state_label(st))}: its {schema.mid_sentence(rt.plural)} "
                          f"are not added or changed while it is")

    def _governed(self, rt, rec: dict) -> bool:
        """Whether the package the record is below governs it now: its own workflow is suspended (it starts nothing, and
        picks nothing up) until the package lets go."""
        pkg = self.package_of(rec, rt)
        return pkg is not None and pkg.governs

    def _run_record(self, run_id: str | None) -> str | None:
        """The record a run is about (its ``record``), None when there is no run or it names none."""
        row = self.db.runs.get(run_id) if run_id else None
        return (row or {}).get("record") or None

    IN_A_PACKAGE = "a package it is in"

    def package_told(self, pkg, member: dict | None) -> bool:
        """Whether what is said of a package names it to ``member``, whom the words are for: they may be told of it as of any record
        (``naming.may_be_told``). Everything said of a package that holds a record asks this, here; where the answer is no it says ``a
        package it is in`` (``_package_name``) and nothing else of it: not its kind, where it is or who has it. No member, or
        automation, is no: whoever reads those words later is not known."""
        return bool(member and member.get("id")) and naming.may_be_told(self, member, pkg.ref)

    def _package_name(self, pkg, member: dict | None, instead: str = IN_A_PACKAGE) -> str:
        """A package's key, else its title, for ``member``; ``instead`` to one who may not be told of it (``package_told``)."""
        if not self.package_told(pkg, member):
            return instead
        return self.key_of(pkg.ref) or self.title(self.records.read(*pkg.ref.split("/", 1))) or pkg.ref

    def _package_said(self, pkg, member: dict | None) -> str:
        """``PKG-12 is in review (locked)``: where a package is and what that holds, in words for ``member`` (``package_told``)."""
        if not self.package_told(pkg, member):
            return "A package it is in is closed to changes"
        return f"{self._package_name(pkg, member)} is {schema.mid_sentence(pkg.rt.state_label(pkg.state))} ({pkg.hold.replace('_', ' ')})"

    @staticmethod
    def _not_edited_words(rt, st: str) -> str:
        """``A document that is released is not edited.`` and what reopens it (``rt``: the type the record follows)."""
        return f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(st))} is not edited. {schema.reopened_words(rt, st)}"

    def edit_lock_refusal(self, member: dict, rt, rec: dict, *, run_id: str | None = None, closed: bool = False) -> str | None:
        """Why an edit to ``rec`` (a change to its words, not a move) would be refused now for a lock, in words, or None.
        These are the save's own checks (``update_record``): the record's own state, when it is locked, unless by a
        workflow; and the package it is below, or the record a part is covered by, while that holds it
        (``_check_package_lock``, asked about the record with a change). A live editor asks before anyone types. ``closed``: the
        record's own state doesn't stop it (``asked_refusal``)."""
        rt = self.type_for(rt, rec)
        if self.deleted_mark(rec):
            return "It was deleted: it is not changed unless it is restored first."
        st = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
        if rt.lifecycle and st in rt.lifecycle.get("locked", []) and not closed and not self._by_workflow(member, run_id):
            return self._not_edited_words(rt, st)
        try:
            self._check_package_lock(rt, rec, {**rec, "\x00edit": True}, member, run_id)  # any change at all
        except Invalid as ex:
            return str(ex)
        return None

    def edit_refusal(self, member: dict, rt, ref: str, rec: dict, *, given: bool = False, closed: bool = False) -> str | None:
        """Why ``member`` may not edit the record ``rec`` by hand as it stands, in words, or None: the questions a save asks of
        the record as a whole (``update_record``), asked before anyone types. The type's Edit list, a record deleted, locked
        or held by its package, a draft that is only some people's (``edit_by``). ``field_refusal`` asks
        about one of its fields. A save still asks all of them itself. ``given``: it is done through work they were given, which an
        agent does without direct writes. ``closed``: a state closed to editing doesn't stop it."""
        if is_member_type(rt):   # by whom each field is for, not by the type's Edit list (``people.py``)
            if not self.may_change_members(member, ref):
                return "a member's record is changed by whoever manages members"
        elif rt.abstract or not self.listed(member, "edit", rec, by_hand=not given):
            return f"{member['name']} may not write {self.records_words(rt.id)}"
        if why := self.change_limit_refusal(member, rec, reach=self._reach_now(member)):
            return why
        why = self.edit_lock_refusal(member, rt, rec, closed=closed) or self.edit_by_refusal(member, self.type_for(rt, rec), ref, rec)
        if why:
            return why
        return None

    def asked_refusal(self, member: dict, rt, ref: str, rec: dict, *, given: bool = False):
        """Why ``member`` may not write a field of the record where a screen asks it, as somebody finishes work or moves the record by
        hand (#592): a function of the field, None for one they may. A screen gives no access: it is what they may write by an edit
        (``edit_refusal``, ``field_refusal``), but for the two things that are open there: a state closed to editing, and a field only a
        move gives. ``rec``: the record as it is kept. ``given``: as ``edit_refusal`` has it, for work (a move by hand is a change of
        their own). The one question of what is offered and what is taken, for a page, the API, a chat and an agent. Whether the record is in
        their reach is asked before (they were given the work, or opened the record) and by the save."""
        why = self.edit_refusal(member, rt, ref, rec, given=given, closed=True)
        return lambda f: why or self.field_refusal(member, rt, f, rec, as_it_stands=False)

    def field_refusal(self, member: dict, rt, f: dict, rec: dict, *, as_it_stands: bool = True) -> str | None:
        """Why ``member`` may not change the field ``f`` of a record they may edit (``edit_refusal``), in words, or None: a
        field kept in a scheme of its own, withheld from them at its subject's request, one the record does not show as it
        stands (not asked without ``as_it_stands``: what is typed beside it may make it show), or one only some people change
        (``change_by``)."""
        masked = self.restrictions.mask(member, rec)
        if not (visibility.may_field(self, member, f) and visibility.may_field(self, member, f, write=True)) \
                or masked and (masked["whole"] or any(g["name"] == f["name"] for g in masked["fields"])):
            return f"{member['name']} may not change {f['label']}"
        if as_it_stands and not schema.shows(rt, f, rec):
            return f"{f['label']} does not apply to this {schema.mid_sentence(rt.label)} as it stands"
        if is_member_type(rt):
            return self.member_field_refusal(member, f"{rt.id}/{rec['id']}", f, rec=rec)
        return self.change_by_refusal(member, rt, f, rec)

    def change_refusal(self, member: dict, rt, ref: str, rec: dict, after: dict, names) -> str | None:
        """Why the fields ``names`` of the record ``rec`` may not be changed to what they are in ``after`` for ``member``, in the words of a save
        by hand (``update_record``), or None: asked for an action, whose change Nova then writes as the automation. ``member``: whoever's
        click set it going, or the automation (the clock's), which is held to what the record's state and its fields say. What holds the
        record is said for no one in particular (``package_told``): the words are kept with the run."""
        if why := self.edit_lock_refusal({}, rt, rec) or (None if member.get("kind") == "automation" else self.edit_refusal(member, rt, ref, rec)):
            return why
        try:
            self._workflow_fields(rt, {}, None, rec, after)
            self._moved_fields(rt, {}, None, rec, after)
            if member.get("kind") == "automation":
                return None
            if why := next(filter(None, (self.field_refusal(member, rt, rt.field(n), rec, as_it_stands=False) for n in names)), None):
                return why
            self._check_refs_readable(member, rt, after, rec)
            self._check_people_named(member, rt, after, rec, None)
        except (Denied, Invalid) as exc:
            return ": ".join([str(exc), *(["; ".join(more)] if (more := [p for p in getattr(exc, "problems", None) or [] if p != str(exc)]) else [])])
        return None

    def _check_package_lock(self, rt, before: dict | None, after: dict, member: dict, run_id: str | None) -> None:
        """A record the package it is below governs (``[package]``) is not added, changed, moved in or moved out while the
        package holds it: ``locked``, unless by a run about the package itself (its own workflow: a release step), and
        ``frozen``, by no one; a pack upgrade is let through either way. Nothing new is added to a package that let go
        (released: ``package_closed_words``). While the package governs (``package_governs``), the contents' own
        state is moved only by the package's run, never by hand (but to a state its lifecycle
        puts aside, ``gone``, by a person while the package is editable), and a record with a run
        open of its own does not move into one. A package is never made inside another. A part a record covers keeps
        its own lock (``_check_part_lock``)."""
        self._check_part_lock(rt, before, after, member, run_id)
        if not self.package_types():
            return
        if before is not None and {k: v for k, v in before.items() if k != "meta"} == \
                {k: v for k, v in after.items() if k != "meta"}:
            return
        if rt.package:
            inside = self.package_of(after, rt, any_kind=True)
            if inside:
                raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} is not made below {self._package_name(inside, member)}: "
                              f"a package holds records, never another package")
            return
        was = self.package_of(before, rt) if before is not None else None
        now = self.package_of(after, rt)
        if not (was or now) or getattr(self, "_upgrading", False):
            return
        ran = self._run_record(run_id)
        plural = schema.mid_sentence(rt.plural) if rt.plural else schema.mid_sentence(rt.label) + "s"
        changed_state = bool(rt.lifecycle and before is not None and rt.state_of(before) != rt.state_of(after))
        for pkg in dict.fromkeys(p for p in (was, now) if p):
            if pkg.hold == "let_go" and pkg is now and (was is None or was.ref != pkg.ref) and ran != pkg.ref:
                raise Invalid(f"{self.package_closed_words(pkg, member)} Its {plural} are not {'added' if before is None else 'moved in'}")
            if pkg.hold in ("locked", "frozen") and not (pkg.hold == "locked" and ran == pkg.ref):
                how = ("added" if before is None else "moved in" if pkg is now and (was is None or was.ref != pkg.ref)
                       else "moved out" if pkg is was and (now is None or now.ref != pkg.ref) else "changed")
                holder = pkg.holder if self.package_told(pkg, member) else None
                raise Invalid(f"{self._package_said(pkg, member)}: its {plural} are not {how} while it is"
                              + (f". {holder} holds it" if holder else ""))
            if pkg.governs and changed_state and ran != pkg.ref \
                    and not (pkg.hold == "editable" and schema.first(after, rt.lifecycle["path"]) in (rt.lifecycle.get("gone") or ())):
                if not self.package_told(pkg, member):
                    raise Invalid(f"It is moved by the workflow of {self.IN_A_PACKAGE}, not by hand")
                raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} in {self._package_name(pkg, member)} is moved by that "
                              f"package's own workflow while it is {schema.mid_sentence(pkg.rt.state_label(pkg.state))}, not by hand")
        if before is not None and now and now.governs and (was is None or was.ref != now.ref):
            ref = f"{rt.id}/{before['id']}"
            run = next((r for r in self.db.runs.find({"record": ref, "status": "running"}, fields=["id", "title", "workflow_id", "version"])
                        if not shownmod.is_shown(r)), None)
            if run:
                raise Invalid(f"{self.title(before)} is still in the work “{run['title']}” (run {run['id']}): "
                              f"{self._joins(now, member)} when that is done")
            self._check_below_not_running(ref, before, now, member)

    def _joins(self, pkg, member: dict | None) -> str:
        """``it joins PKG-12``, of a record on its way into a package, in words for ``member`` (``package_told``)."""
        return f"it joins {self._package_name(pkg, member)}" if self.package_told(pkg, member) else "it is moved there"

    def _named_to(self, member: dict | None, refs) -> set[str]:
        """Of the records ``refs``, those the words made for ``member`` may name (``may_know_of``); none for no member, or for
        automation: whoever reads those words later is not known (as ``package_told`` has it)."""
        if not (member and member.get("id")):
            return set()
        reach = self.reach(member)
        return {r for r in refs if self.may_know_of(member, r, reach)}

    def _work_open(self, member: dict | None, runs: list) -> tuple[list[str], set[str]]:
        """The open work ``runs`` on records below another, in words for ``member``: ``Keel plan is still in the work “Write a leaf”
        (run 12)`` for each record they may know of, and the references of the others, of which nothing is said but that there is work."""
        named = self._named_to(member, {run["record"] for run in runs})
        return ([f"{self.title(self.records.read(*run['record'].split('/', 1))) or run['record']} is still in the work “{run['title']}” "
                 f"(run {run['id']})" for run in runs if run["record"] in named], {run["record"] for run in runs} - named)

    def _whom_to_ask(self, member: dict | None, holders, hidden) -> str:
        """`` (ask Finn Moss, who has PKG-12)``, for a refusal over records it does not name to ``member`` (``hidden``): the first
        person who has one of ``holders`` (references, the first asked first: ``assignee_of``) and may open one of the hidden
        records; "" when nobody does."""
        for ref in holders:
            rec = self.records.read(*ref.split("/", 1))
            who = self.db.members.get(self.assignee_of(rec) or "")
            if who and who["status"] == "active" and who["id"] != (member or {}).get("id") and self._named_to(self.member(who["id"]), hidden):
                return f" (ask {who['name']}, who has {self.key_of(ref) or self.title(rec) or ref})"
        return ""

    def _check_below_not_running(self, ref: str, rec: dict, pkg, member: dict | None) -> None:
        """A record that moves into a package that governs takes what it owns with it: none of those of the types the
        package holds may have a run open of its own workflow (the package suspends it, and it would later try to change
        a record under the package's hold). Refused in words: how many, and which record each is; of those ``member`` may not
        know of, only that there is work open, and whom to ask."""
        held = {}
        for below in self.owned_below(ref):
            crt = self.record_type_for_reading(below.split("/", 1)[0])
            if crt is not None and any(crt.is_a(c) for c in pkg.rt.package["contents"]):
                held[below] = crt
        if not held:
            return
        busy, hidden = self._work_open(member, [
            run for run in self.db.runs.find({"record": {"$in": list(held)}, "status": "running"},
                                             fields=["id", "title", "record", "workflow_id"])
            if run["workflow_id"] in self.own_workflows(held[run["record"]])])
        said = []
        if busy:
            said.append(f"{self.title(rec)} has {len(busy)} record{'s' if len(busy) != 1 else ''} below it with work of "
                        f"its own open: " + "; ".join(busy[:3]) + (f"; and {len(busy) - 3} more" if len(busy) > 3 else ""))
        if hidden:
            ask = self._whom_to_ask(member, [*([pkg.ref] if self.package_told(pkg, member) else []), ref], hidden)
            other = f"something below it that may not be open to you has work of its own open{ask}"
            said.append(schema.sentence(other) if busy else f"{self.title(rec)} is not moved there yet: {other}")
        if said:
            raise Invalid(". ".join([*said, schema.sentence(self._joins(pkg, member))]) + " when that is done")

    def package_move_refusal(self, member: dict, rt, ref: str, rec: dict, to: str, *, signature: int | None = None,
                             signs: str | None = None) -> str | None:
        """Why a package may not move to the state ``to`` now, in words, or None. Into a state that locks, freezes or lets
        go of what is below it (not editable), while any record it governs has work open (a run about it that is not its
        own workflow, which the package suspends): the package waits for each, named to a ``member`` who may know of it; of the
        others, only that something has work open, and whom to ask. Into a state that needs its signature (``sign_before``),
        without a current one (``package_refusal``)."""
        pk = rt.package
        if not pk:
            return None
        name = self.key_of(ref) or self.title(rec) or ref
        if pk["hold"].get(to, "editable") != "editable":
            contents = self.package_contents(ref)
            runs = []
            for run in (self.db.runs.find({"record": {"$in": contents}, "status": "running"},
                                          fields=["id", "title", "record", "workflow_id", "version"]) if contents else []):
                crt = self.record_type_for_reading(run["record"].split("/", 1)[0])
                if shownmod.is_shown(run) or crt is not None and run["workflow_id"] in self.own_workflows(crt):
                    continue
                runs.append(run)
            waits, hidden = self._work_open(member, runs)
            if len(waits) > 3:
                waits = [*waits[:3], f"and {len(waits) - 3} more"]
            if hidden:
                waits.append(f"something in it that may not be open to you has work open{self._whom_to_ask(member, [ref], hidden)}")
            if waits:
                return f"{name} waits: " + "; ".join(waits)
        return self.package_refusal(member, ref, rec, to, signature=signature, signs=signs)

    def package_refusal(self, member: dict, ref: str, rec: dict, to: str, *, signature: int | None = None,
                        signs: str | None = None) -> str | None:
        """A package moves into a state its ``sign_before`` lists only with a current signature of the meaning its
        ``signed`` names: the manifest is worked out again now and compared with what was signed. Why it does not, in
        words (what changed since it was signed, as ``signed_covers`` says it), or None."""
        rt = self.record_type_for_reading(ref.split("/", 1)[0])
        pk = rt.package if rt else None
        if not pk or to not in pk["sign_before"]:
            return None
        meaning = pk["signed"]
        if signs == meaning:  # the move itself is signed with the meaning the package needs
            return None
        if signature is not None:  # ... and its signature is given already
            ev = self.db.events.find_one({"_id": signature})
            if (((ev or {}).get("data") or {}).get("signed") or {}).get("meaning") == meaning:
                return None
        sigs = [x for x in self._signatures_of(ref, rec) if x["meaning"] == meaning and x["valid"]]
        if any(x["current"] for x in sigs):
            return None
        name = self.key_of(ref) or self.title(rec) or ref
        where = schema.mid_sentence(rt.state_label(to))
        if not sigs:
            return f"{name} must be signed {meaning!r} before it is {where}: no one has signed it yet"
        return f"{name} must be signed {meaning!r} again before it is {where}: {self.signed_covers(member, ref, sigs[0])}"

    def package_lock(self, rec: dict | None, rt=None, *, itself: bool = False):
        """The package that keeps ``rec`` from being changed, added to or moved: the one it is below while its hold is
        ``locked`` or ``frozen`` (the write's refusal, ``_check_package_lock``), or None. ``itself``: a package that is held
        so (by its own state) counts too, for what is added below it. A record's page asks this to offer nothing the save
        would refuse."""
        if not rec or not self.package_types():
            return None
        rt = rt or self.record_type_for_reading(rec.get("resourceType") or "")
        if rt is None:
            return None
        if rt.package:
            if not itself or not rec.get("id"):
                return None
            state = schema.first(rec, rt.lifecycle["path"]) if rt.lifecycle else None
            pkg = Package(self, f"{rt.id}/{rec['id']}", rt, state, self.package_hold(rt, state))
        else:
            pkg = self.package_of(rec, rt)
        return pkg if pkg is not None and pkg.hold in ("locked", "frozen") else None

    def open_to_add(self, rt, rec: dict, *, lock=_ASK) -> bool:
        """Whether a record takes new work under it or in it: not one put aside (``gone``), nor a sealed one (final), nor one its
        type's ``adds_when`` says is closed, nor one a package locks or freezes (it would refuse the new record).
        ``lock``: what ``package_lock(rec, rt, itself=True)`` says, for a tree that has asked of the same owner already."""
        lc = rt.lifecycle
        if self.is_gone(rec, rt) or schema.sealed(rt, schema.first(rec, lc["path"]) if lc else None):   # put aside, or settled
            return False
        if (self.package_lock(rec, rt, itself=True) if lock is _ASK else lock) is not None:   # a package holding what is below it, or what it holds
            return False
        return not rt.doc.get("adds_when") or schema.expr.holds(
            rt.doc["adds_when"], schema.check_context(rt, rec, self.engine.now().date().isoformat()))

    def package_closed_words(self, pkg, member: dict | None) -> str:
        """Why a package that let go of what it held (it is released) takes nothing new, in words for ``member`` (``package_told``): ``DPKG-1
        is released: it takes nothing new.`` The Location pick, a start's guard and the write all say it."""
        if not self.package_told(pkg, member):
            return "A package it is in takes nothing new."
        return f"{self._package_name(pkg, member)} is {schema.mid_sentence(pkg.rt.state_label(pkg.state))}: it takes nothing new."

    def package_lock_words(self, pkg, member: dict | None) -> str:
        """The one banner of a record a package locks, in words for ``member``: ``Locked: part of the template TPL-1, which is released.
        Revise TPL-1 to change it.`` (what changes the package, by the move a person makes: the same words as a record's own
        lock); to one who may not be told of the package (``package_told``), only that one holds it, however it does."""
        if not self.package_told(pkg, member):
            return "Locked: it is in a package that is not open to you, and stays as it is while that package holds it."
        name, state = self._package_name(pkg, member), schema.mid_sentence(pkg.rt.state_label(pkg.state))
        ways = schema.reopened_by(pkg.rt, pkg.state)
        how = f"{' or '.join(ways['hand'])} {name} to change it." if ways["hand"] else schema.reopened_words(pkg.rt, pkg.state)
        return f"Locked: part of the {schema.mid_sentence(pkg.rt.label)} {name}, which is {state}. {how}"

    def package_words(self, member: dict, ref: str, rec: dict, rt) -> str | None:
        """What a record's page says of its package, in words: a record a package governs: where the package is and who
        holds it (``In PKG-12: in review (locked), held by Dana Lee``); a package: only that the signature it needs, once given, no
        longer covers what it holds, and what changed since (what it holds, and that a signature waits, the page says elsewhere).
        None: nothing to say, or not to them (``package_told``)."""
        if rt.package:
            meaning = rt.package["signed"]
            sig = next((x for x in self._signatures_of(ref, rec) if x["meaning"] == meaning and x["valid"]), None) if meaning else None
            if sig is None or sig["current"]:
                return None
            covers = self.signed_covers(member, ref, sig)
            return f"The signature {meaning!r} no longer covers what this holds: {covers[:1].lower()}{covers[1:]}."
        pkg = self.package_of(rec, rt)
        if pkg is None or not self.package_told(pkg, member):
            return None
        holder = pkg.holder if pkg.hold in ("editable", "locked") else None   # nobody works on what is frozen or let go
        pec = self.records.read(*pkg.ref.split("/", 1)) or {}
        word, number = self.version_words(member, pkg.ref) if pkg.rt.version else ("version", "")
        shown = f", {word} {number}" if word != "version" and pec.get(pkg.rt.version) not in (None, "") else ""   # a number it was given
        hold = f" ({pkg.hold.replace('_', ' ')})" if pkg.hold in ("editable", "locked") else ""
        name, state = self._package_name(pkg, member), schema.mid_sentence(pkg.rt.state_label(pkg.state))
        kept = f". Kept as it was when {name} was {state}: nothing in it changes" if pkg.hold == "frozen" else ""
        ptype, pid = pkg.ref.split("/", 1)
        # where the package is, as its own page says it (its status, then the stop its work is at), not its status alone
        stage = self.stage_of(member, [{**pec, "resourceType": ptype, "id": pid}]).get(pkg.ref)
        if stage:
            state = schema.mid_sentence(stage)
        return (f"Part of {name}, {state}{shown}{hold}" + (f", held by {holder}" if holder else "") + kept)

    def _package_picks_up(self, member: dict, ref: str, cause: int | None) -> None:
        """A record its package no longer governs (the package let go, or the record moved out of it) is offered to its
        own workflow again, where it stands: a run of it starts at the record's state, unless one walks it now or the
        workflow has no state for where it is. A start that fails is noted (``trigger.failed``), never fails the write."""
        rtype, rid = ref.split("/", 1)
        rec = self.records.read(rtype, rid)
        rt = self.type_for(self.record_type_for_reading(rtype), rec) if rec else None
        if rt is None or not rt.workflow or not rt.lifecycle:
            return
        wid = schema.starts_workflow(rt, rec)
        if not wid or self.record_workflow(rt) != wid \
                or self.db.runs.find_one({"workflow_id": wid, "record": ref, "status": "running"}, fields=["id"]):
            return
        state = schema.first(rec, rt.lifecycle["path"])
        wf = self._active_workflow(wid)
        if wf is None or state not in {st["id"] for st in (wf.shape or {}).get("states", [])}:
            return
        last = self.db.runs.find_one({"workflow_id": wid, "record": ref}, sort=RUNS_NEWEST, fields=["id"])
        starter = member if member.get("kind") in ("person", "agent", "service") else \
            {"id": f"type:{rt.id}", "kind": "automation", "name": rt.label, "status": "active"}
        try:
            with self.db:
                self.engine.start(starter, wid, record=ref, cause=cause, via_automation=True, on_create=True,
                                  previous=last["id"] if last else None, at_state=state)
        except Exception as exc:  # noqa: BLE001
            self.track.append(starter, "trigger.failed", ref, cause=cause,
                              data={"workflow": wid, "error": f"picking it up after its package let go: {exc}"})

    def _package_follows(self, member: dict, rt, ref: str, before: dict, rec: dict, was, now, cause: int | None) -> None:
        """What a write changed about who governs what, once it is made. A package that moved to or from a state in which it
        governs (``package_governs``): its records' own workflows start again where they stand (``_package_picks_up``) when it
        no longer does (let go, or opened to be worked on), or, when it does again (sent for review), their open runs are
        stopped, the work suspended, and each record stays where it is. A record moved out of a governing package into none,
        or into one that does not govern, is picked up the same way."""
        if rt.package:
            old = schema.first(before, rt.lifecycle["path"])
            new = schema.first(rec, rt.lifecycle["path"])
            if old == new:
                return
            did, does = self.package_governs(rt, old), self.package_governs(rt, new)
            if did == does:
                return
            for c in self.package_contents(ref):
                if not does:
                    self._package_picks_up(member, c, cause)
                    continue
                crt = self.record_type_for_reading(c.split("/", 1)[0])
                for run in self.db.runs.find({"record": c, "status": "running"}, fields=["id", "workflow_id"]):
                    if crt is not None and run["workflow_id"] in self.own_workflows(crt):
                        self.engine.stop(member, run["id"], f"{self.key_of(ref) or ref} is {schema.mid_sentence(rt.state_label(new))}: "
                                         f"the work on what it holds waits while it is", cause)
            return
        was_in, now_in = was and was.governs, now and now.governs
        if was_in and not now_in:
            self._package_picks_up(member, ref, cause)

    def record_version(self, ref: str) -> int:
        rtype, rid = ref.split("/", 1)
        return self.db.record_versions.max("version", {"type": rtype, "id": rid}) or 0

    def record_digest(self, member: dict, ref: str) -> str:
        """The hash a signature on this record would cover, as this member reads it: a signing page or API client
        shows the record, then signs with ``seen`` set to this, so a change in between refuses the signature."""
        return self._record_digest(self.read_record(member, ref, raw=True))

    def sign_record(self, member: dict, ref: str, meaning: str, comment: str = "", *, seen: str | None = None) -> dict:
        """A person's electronic signature on a record: bound to its current version and the hash of its contents,
        so a later change shows the signature no longer covers what the record says. Agents never sign.

        A record type that lists ``[[signature]]`` meanings allows only those, by those roles, in those states; one
        that lists none lets anyone who may write the record sign with a meaning of their own. A signature with
        ``moves_to`` moves the record through its lifecycle, as the signer. ``seen`` is the ``record_digest`` of what
        the signer was shown; the pages and the API always pass it."""
        if member.get("kind") != "person" or acting.is_model(member):
            raise Denied("only a person signs: agents never sign")
        if member.get("status") != "active":
            raise Denied("an inactive member cannot sign")
        rtype, rid = ref.split("/", 1)
        rt = self._type(rtype)
        rec = self.read_record(member, ref, stored=True)
        self.refuse_deleted(rec, "signed")
        meaning = (meaning or "").strip()
        if not meaning:
            raise Invalid("say what your signature means")
        kind = rt.signature(meaning)
        if rt.signatures:
            if not kind:
                raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} is signed as one of: "
                              + ", ".join(repr(g["meaning"]) for g in rt.signatures))
            if kind["roles"] and not set(kind["roles"]) & set(member["roles"]) and not self.key_for(member, kind["roles"]):
                self.track.append(member, "access.denied", ref, data={"what": f"sign {meaning}"})
                raise Denied(f"signing {meaning!r} needs the {self.role_name(kind['roles'])}")
            if kind["states"] and rt.lifecycle:
                st = schema.first(rec, rt.lifecycle["path"])
                if st not in kind["states"] and kind["states"] == [None]:   # (``catalog._of_workflow``)
                    raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} is not signed {meaning!r} here: its workflow has no state "
                                  f"it is signed in")
                if st not in kind["states"]:
                    raise Invalid(f"{schema.a_an(schema.mid_sentence(rt.label))} is signed {meaning!r} only while it is "
                                  f"{' or '.join(schema.mid_sentence(rt.state_label(x)) for x in kind['states'])} "
                                  f"(it is {schema.mid_sentence(rt.state_label(st))})")
            if kind.get("power"):   # it puts what it signs into force, so the move that does so is what is signed
                raise Invalid(f"{meaning!r} is signed by the move that names it, not on its own")
            why = self.not_by_refusal(kind.get("not_by"), member, ref, self.records.read(rtype, rid))
            if why:
                self.track.append(member, "access.denied", ref, data={"what": f"sign {meaning}", "why": why})
                raise Denied(f"signing {meaning!r}: {why}")
        else:
            self.require_listed(member, "edit", ref, f"sign {self.records_words(rtype)}")
        if any(s["by"] == member["id"] and s["meaning"] == meaning and s["current"]
               for s in self.signatures(member, ref)):
            raise Invalid(f"you have already signed this version as {meaning!r}")
        self.refuse_pins_behind(rt, self.records.read(rtype, rid) or {}, member)
        moves = bool(kind and kind.get("moves_to") and rt.lifecycle)
        with self.db:  # read, check and write as one step, so a change in between cannot slip under the signature
            rec = self.read_record(member, ref, raw=True)
            if not kind and self.reach(member).change_kept_from(rec):   # (who signs so is who may edit it: the list above)
                self._refuse_change(member, ref, f"sign this {self._label_of(rtype)}")
            self.refuse_deleted(rec, "signed")
            rt = self.type_for(rt, rec)
            if seen is not None and seen != self._record_digest(rec):
                raise Invalid("the record changed since you read it: read it again, then sign what it says now")
            if moves:
                running = self.engine.runs(record=ref, status="running", limit=1)
                if running:
                    raise Invalid(f"this {schema.mid_sentence(rt.label)} is in the work {running[0]['title']!r}: its decisions are "
                                  f"made there, and a signature here does not move it on")
                signed_rec = schema.put(rec, rt.lifecycle["path"], kind["moves_to"])
                self.require_gates(member, rt, ref, rec, signed_rec)   # before it is signed
                t = rt.transition(schema.first(rec, rt.lifecycle["path"]), kind["moves_to"])
            else:
                signed_rec, t = rec, None
            at = self.engine.instant()
            version = self.record_version(ref) + (1 if moves else 0)
            # what the record says once the signature has taken effect: moved, with what its move stamps
            after_sign = self.stamped(rt, t, signed_rec, member, at) if t else signed_rec
            digest = self._record_digest(after_sign)
            seq = self.track.append(member, "record.signed", ref, data={"comment": comment},
                                    signed={"record": ref, "version": version, "record_sha256": digest,
                                            "meaning": meaning, **self._signed_extra(after_sign)})
            if moves:
                self.update_record(member, ref, signed_rec, cause=seq,
                                   _signature=seq, _stamp_at=at)
            # workflows listening for record.signed:<Type> hear of it (a reader's signature completes their training)
            self.engine.on_record("signed", rt, self.records.read(rtype, rid) or rec, None, member, seq,
                                  event={"meaning": meaning, "by": member["id"], "seq": seq, "version": version})
        return {"event": seq, "version": version, "record_sha256": digest}

    def attest(self, actor: dict, ref: str, run: dict, step_id: str) -> int:
        """Record that ``ref``, as filed now, is what a signing gate earlier in the run signed: the manager signed
        the draft, and this is the note filed from it. The signature stays the signer's own event; this links it.
        An agent's decision is not a signature: it counts here only when a person signed their approval of it."""
        got = (run.get("ctx") or {}).get(step_id) or {}
        sig = got.get("signature") or got.get("event")
        ev = self.db.events.find_one({"_id": sig, "action": {"$in": ["gate.decided", "hold.decided"]},
                                      "run_id": run["id"]}) if sig else None
        if not ev or not ev["signature"]:
            raise Invalid(f"attest: the step {step_id} is not a signed decision in this run")
        rec = self.records.read(*ref.split("/", 1))
        rt_, rid_ = ref.split("/", 1)
        ver = {"v": self.db.record_versions.max("version", {"type": rt_, "id": rid_})}
        return self.track.append(actor, "record.attested", ref, run_id=run["id"], cause=ev["seq"],
                                 data={"gate_event": ev["seq"], "step": step_id,
                                       "record_sha256": self._record_digest(rec), "version": ver["v"] or 1,
                                       **self._signed_extra(rec)})

    def signatures(self, member: dict, ref: str) -> list[dict]:
        """Every signature on a record, newest first, each marked current if it covers what the record says now."""
        return self._signatures_of(ref, self.read_record(member, ref, raw=True))

    def _signatures_of(self, ref: str, rec: dict) -> list[dict]:
        """``signatures`` for the hub, whoever asks: the record is read already."""
        rtype, rid = ref.split("/", 1)
        now = self._record_digests(rec)
        out = []
        named = self.refs_of(ref)  # the refs it had before a module renamed its type
        rows = self.db.events.find({"$or": [{"action": "record.signed", "subject": {"$in": named}},
                                            {"action": {"$in": ["gate.decided", "hold.decided"]},
                                             "data.signed.record": {"$in": named}}]},
                                   sort=[("seq", DESC)])
        for e in rows:
            d = e["data"]
            sg = d.get("signed", {})
            if sg.get("record") not in named or not e.get("signature"):  # an agent's attested decision is not a signature
                continue
            who = self.db.members.get(e["actor"])
            if not who or who.get("kind") != "person":
                continue
            gate = e["action"] in ("gate.decided", "hold.decided")
            current = bool(sg.get("record_sha256")) and (sg.get("record_sha256") in now or self._signed_elsewhere(rec, named, e["seq"], sg))
            if gate and not current and sg.get("record_sha256") and sg.get("version"):
                # A decision's own run carries it out (publishes, dates it): it covers the record as that run left
                # it, whatever moved it or noted on it since.
                current = self._covered_since(rec, sg["version"], sg.get("run"), sg["record_sha256"], sg.get("manifest"))
            out.append({"seq": e["seq"], "at": e["at"], "by": e["actor"], "name": who["name"] if who else e["actor"],
                        "meaning": sg.get("meaning"), "version": sg.get("version"), "comment": _signed_comment(d),
                        "outcome": (sg.get("decision") or sg.get("outcome")) if gate else None,
                        "run": sg.get("run") if gate else None, "step": d.get("step") if gate else None,
                        "current": current, **({"manifest": sg["manifest"]} if sg.get("manifest") is not None else {}),
                        "valid": self.track.verify_signature({**e, "data": d})})
        for a in self.db.events.find({"action": "record.attested", "subject": {"$in": named}}, sort=[("seq", DESC)]):
            d = a["data"]
            g = self.db.events.get(d.get("gate_event"))
            if not g or g["run_id"] != a["run_id"]:
                continue
            gd = g["data"]
            sg = gd.get("signed", {})
            who = self.db.members.get(g["actor"])
            current = d.get("record_sha256") in now
            if not current:  # changed since filing: covered while every change was the signing run's or covered nothing
                current = self._covered_since(rec, d.get("version", 1), a["run_id"], d.get("record_sha256"),
                                              d.get("manifest"))
            out.append({"seq": g["seq"], "at": g["at"], "by": g["actor"], "name": who["name"] if who else g["actor"],
                        "meaning": sg.get("meaning"), "version": d.get("version"), "comment": _signed_comment(gd),
                        "outcome": sg.get("outcome"), "run": a["run_id"], "step": gd.get("step"), "current": current,
                        **({"manifest": d["manifest"]} if d.get("manifest") is not None else {}), "attested": a["seq"], "valid": self.track.verify_signature({**g, "data": gd})})
        out.sort(key=lambda x: x["seq"], reverse=True)
        return out

    def _signed_elsewhere(self, rec: dict, named: list[str], seq: int, signed: dict) -> bool:
        """Whether what was signed at the event ``seq`` covers ``rec``, which was moved since: where a record is kept is no part of what it says
        (``place``), so it is hashed as if it were kept where it was then, put there by a move or by the version that was signed."""
        ev = self.db.events.find_one({"subject": {"$in": named}, "action": "record.moved", "seq": {"$gt": seq}}, sort=[("seq", ASC)])
        rt = self.record_type_for_reading(rec["resourceType"]) if ev else None
        if not (rt and rt.owner and ev["data"].get("from")):
            return False
        at = self.db.record_versions.find_one({"type": rec["resourceType"], "id": rec["id"], "version": signed.get("version")}, fields=["data"])
        return any(signed["record_sha256"] in self._record_digests(x)
                   for x in (self._kept_in(rt, rec, ev["data"]["from"]), *([kept_where(rt, rec, at["data"])] if at else [])))

    def _covered_since(self, rec: dict, version: int, run: str | None, signed: str, manifest: dict | None = None) -> bool:
        """Whether a decision signed on ``version`` in ``run`` (hashed ``signed``) still covers the record ``rec``
        now. Its own run carries it out (numbers, publishes, dates it): the versions that run wrote one after another
        right after the signature are the decision's. Once anything else wrote, the decision covers the record while
        what a signature covers (``_own_digest``: not where it is in its lifecycle nor where it is kept, not a workflow's notes on it, as
        another record's work traces itself on an approved one) is as that run left it, and what it pins and the
        parts it covers are as they were signed. It compares content, as a plain signature does: a change later
        changed back reads as covered. Two versions are read whole at most (the run's last and, for a type that
        pins or covers, the signed one), however many came after. A package signed with a manifest (``manifest``) is
        covered while the package itself is so and each record it governs says what the manifest says, those the run
        wrote after the signature aside."""
        rtype, rid = rec["resourceType"], rec["id"]
        pkg = self.record_type_for_reading(rtype)
        pkg = pkg if pkg is not None and pkg.package and manifest is not None else None
        later = self.db.record_versions.find({"type": rtype, "id": rid, "version": {"$gt": version}},
                                             sort=[("version", ASC)], fields=["version", "run_id"])
        if pkg is not None and not later:  # the package itself is as signed: only what is below it can have changed
            return self._manifest_diff(f"{rtype}/{rid}", manifest, run) == ([], [], [])
        if not later or not run:
            return False
        last = version  # the last of the run's own versions right after the signature
        for v in later:
            if v["run_id"] != run:
                break
            last = v["version"]
        else:
            return pkg is None or self._manifest_diff(f"{rtype}/{rid}", manifest, run) == ([], [], [])

        def whole(n: int) -> dict | None:
            row = self.db.record_versions.find_one({"type": rtype, "id": rid, "version": n}, fields=["data"])
            return row["data"] if row else None
        carried = whole(last)
        if not carried:
            return False
        rt = self.record_type_for_reading(rtype)
        if moves_by_place(self, rt):   # moved since, which makes no version (``place``): where it is kept is no part of what was signed
            rec = kept_where(rt, rec, carried)
        if self._own_digest(carried) != self._own_digest(rec):
            return False
        if pkg is not None:
            return self._manifest_diff(f"{rtype}/{rid}", manifest, run) == ([], [], [])
        if not rt or not (schema.pins(rt) or rt.covers):
            return True
        at = carried if last == version else whole(version)
        return bool(at) and signed in self._record_digests(at) | {self._record_digest(at, notes=True)}

    def signed_covers(self, member: dict, ref: str, sig: dict) -> str:
        """What a signature (``signatures``) covers, in words, so it stays tied to what was signed: "This version",
        or the version it was given on and what changed after it, as ``member`` may see it ("Signed version 2,
        before T-4 was linked and Amount changed"). A signature covers its version and what its own
        work did after it (a decision carried out, an approved record published); the rest changed after it, a
        workflow's notes on the record (``note = true``) aside."""
        word, num = self.version_words(member, ref, sig.get("version") or None, signed=True) if sig.get("version") else ("version", "")
        if sig.get("current"):
            return f"This {word}"   # "revision" where the type numbers its revisions: one number, as the page says it
        ver = sig.get("version")
        said = f"Signed {word} {num}" if ver else "Signed an earlier version"
        rtype, rid = ref.split("/", 1)
        rt = self.record_type(rtype)
        below = self._manifest_words(member, ref, sig["manifest"], sig.get("run")) \
            if rt and rt.package and sig.get("manifest") is not None else []  # what is below it, since it was signed
        rows = self.db.record_versions.find({"type": rtype, "id": rid, "version": {"$gte": ver}},
                                            sort=[("version", ASC)], fields=["version", "run_id", "data"]) \
            if ver and rt else []
        # what else it covers (``_record_digest``): the records it pins and the parts its type covers
        around = [f["label"] for f in schema.pins(rt)] + [
            (self.record_type(t).label if self.record_type(t) else t) for t in rt.covers] if rt else []
        elsewhere = f"{said}, before what it covers changed ({_and(around)})" if around else said
        if len(rows) < 2 or rows[0]["version"] != ver:
            return f"{said}, before {_and(below)}" if below else elsewhere
        base = rows[0]
        for r in rows[1:]:  # what the signing work went on to do is what the signature decided
            if not sig.get("run") or r.get("run_id") != sig["run"]:
                break
            base = r
        # a workflow's notes on it (a note column in each row too) are not what was signed
        old, new = (schema.unnoted(rt, self.redact(member, r["data"]) or {}) for r in (base, rows[-1]))
        linked, changed, moved = [], [], []
        state = (rt.lifecycle or {}).get("path")
        for f in rt.fields:
            if "*" in f["path"] or f.get("note"):
                continue
            if f["path"] == state:  # its state, by the lifecycle's word for it: each stop since, a return and a resend too
                seen = [schema.first(old, state)] + [schema.first(self.redact(member, r["data"]) or {}, state)
                                                     for r in rows[rows.index(base) + 1:]]
                stops = [b for a, b in zip(seen, seen[1:]) if b and b != a]
                if stops:
                    moved.append("it moved to " + ", then ".join(rt.state_label(x) for x in stops))
                continue
            a = [x for v in schema.get(old, f["path"]) for x in (v if isinstance(v, list) else [v])
                 if x not in (None, "", [], {})]
            b = [x for v in schema.get(new, f["path"]) for x in (v if isinstance(v, list) else [v])
                 if x not in (None, "", [], {})]
            if a == b:
                continue
            refs = f["type"] == "reference" or any(g["path"] == f["path"] + ".*" and g["type"] == "reference"
                                                   for g in rt.fields)
            was, now = {schema.ref_of(x) for x in a}, {schema.ref_of(x) for x in b}
            added = sorted(r for r in now - was if r and "/" in r)
            keys = [self.key_of(r) if self.record_type(r.split("/")[0]) and self.may_read(member, r.split("/")[0])
                    else None for r in added]
            if refs and added and all(keys) and was <= now and len(keys) <= 3:  # a record linked, by its key
                linked.append(f"{_and(keys)} {'was' if len(keys) == 1 else 'were'} linked")
            else:
                changed.append(f["label"])
        if changed:
            more = len(changed) - 3
            linked.append((_and(changed) if more <= 0 else f"{', '.join(changed[:3])} and {more} more")
                          + " changed")
        linked += moved + below
        return f"{said}, before {_and(linked)}" if linked else elsewhere if around else f"{said}, before a later change"

    def file_of(self, member: dict, subject: str) -> dict:
        """Every record about a subject the member may read, grouped by data class; what they may not read is
        counted, not shown. What a restriction withholds from them is there as a stub that says so (``withheld``
        counts them): the file is never shown as if it were complete."""
        out, hidden, withheld = {}, 0, 0
        self.note_view(member, subject, how="whole file")
        # what is out of the member's reach under scopes is left out in the query: never shown, never counted
        for rec in self.records.search(subject=subject, limit=None, **self._reach_arg(member, None)):   # (nor one put aside)
            if rec.get("resourceType") == subject.split("/")[0] and f"{rec['resourceType']}/{rec['id']}" == subject:
                continue
            rt = self.record_type(rec["resourceType"])
            if rt is None:
                continue
            dc = rt.data_class
            if self.allowed(member, "view", ("type", rt.id)):
                shown = self.face_of(member, rec)
                gone = visibility.withheld(shown)
                if gone and gone.get("scope"):
                    continue  # out of reach (the query leaves these out already): not listed, not counted
                out.setdefault(dc, []).append(shown)
                if gone and gone.get("whole"):
                    withheld += 1
                    continue
                self.note_view(member, f"{rec['resourceType']}/{rec['id']}", how=f"whole file of {subject}")
            else:
                hidden += 1
        rest = self.withheld(member, subject)
        return {"classes": out, "hidden": hidden, "withheld": withheld,
                **({"withheld_note": rest["note"]} if rest and not rest["allowed"] and not rest["override"] else {})}

    # ------------------------------------------------------------------ workflows and change control
    @staticmethod
    def home_workflows() -> dict[str, str]:
        """The hub's own workflows, id to source: the homes of its notices (an event no workflow took, an emergency access,
        a member's account, a change waiting for approval, a mention, a record someone follows, a picture asked for), and of a screen an automation
        shows (``nova/shown.py``). Written by the hub (``workflows.acts_only_source``) and read at version 0: never stored among the versions, proposed or edited."""
        from . import drawing_agent
        from .credentials import ACCOUNT_SOURCE, ACCOUNT_WORKFLOW
        from .engine import UNHANDLED_SOURCE, UNHANDLED_WORKFLOW
        from .following import FOLLOW_SOURCE, FOLLOW_WORKFLOW
        from .given import GIVEN_SOURCE, GIVEN_WORKFLOW
        from .mentions import MENTION_SOURCE, MENTION_WORKFLOW
        from .restrictions import OVERRIDE_SOURCE, OVERRIDE_WORKFLOW
        return {UNHANDLED_WORKFLOW: UNHANDLED_SOURCE, OVERRIDE_WORKFLOW: OVERRIDE_SOURCE, ACCOUNT_WORKFLOW: ACCOUNT_SOURCE,
                APPROVAL_WORKFLOW: APPROVAL_SOURCE, MENTION_WORKFLOW: MENTION_SOURCE, FOLLOW_WORKFLOW: FOLLOW_SOURCE,
                GIVEN_WORKFLOW: GIVEN_SOURCE, shownmod.SCREEN_WORKFLOW: shownmod.SCREEN_SOURCE,
                drawing_agent.WORKFLOW: drawing_agent.SOURCE}

    def _own_id_problems(self, wid: str) -> list[str]:
        """Why a workflow may not be proposed under ``wid``: Nova's own workflow of that id has a page, and it would become
        this one's. An organization that has one of the id already goes on changing it."""
        from .live import COMMENT_WORKFLOW
        if wid not in (*self.home_workflows(), COMMENT_WORKFLOW) or self.versions(wid):
            return []
        return [f"id: {wid!r} is the id of one of Nova's own workflows: give this one another id"]

    def workflow(self, wid: str, version: int | None = None) -> tuple[wfmod.Workflow, dict]:
        if version == 0:
            homes = self.home_workflows()
            if wid in homes:
                return shownmod.workflow() if wid == shownmod.SCREEN_WORKFLOW else wfmod.parse(homes[wid]), {
                    "workflow_id": wid, "version": 0, "status": "active", "source": homes[wid], "author": "hub",
                    "note": "", "module": "", "approved_by": None, "approved_at": None}
        if version is None:
            row = self._row_once(("workflow", wid), lambda: self.db.workflow_versions.find_one(
                {"workflow_id": wid, "status": "active"}))
        else:
            row = self._row_once(("workflow", wid, version), lambda: self.db.workflow_versions.get(f"{wid}@{version}"))
        if not row:
            now = self.renamed_definition("workflow", wid)
            if now != wid:   # the id it had before the organization handed it over to a module
                return self.workflow(now, version)
            raise NotFound(f"there is no workflow {wid!r}" + (f" version {version}" if version else ""))
        if row["status"] in ("active", "retired"):
            self._require_sealed("workflow", row)
        try:
            return self._parsed_workflow(row["source"]), row
        except wfmod.DefinitionError as exc:
            # every version is read by today's rules: one a newer rule refuses is said so, in words, wherever it is
            # asked for (a page, a run of it), and ``workflows`` leaves it out
            raise Unreadable(f"version {row['version']} of the {wid} workflow does not pass today's rules, so it is "
                             f"not read: approve a version that does", exc.problems) from None

    def workflow_of(self, run: dict, reach=None) -> tuple[wfmod.Workflow, dict]:
        """The version of its workflow that a run goes by, and its row, as the space of the record it is about has it (``workflow_at``). The one
        way to read a run's workflow: who takes its work, and who may see what it reads, are asked of it."""
        wf, row = self.workflow(run["workflow_id"], run["version"])
        return self.workflow_at(wf, run.get("record"), reach), row

    def workflow_at(self, wf: wfmod.Workflow | None, ref: str | None, reach=None) -> wfmod.Workflow | None:
        """The workflow for work about the record ``ref`` (None: about none): it and its steps say under which permission specification
        that is (``under``). As it is, while Standard is the only one."""
        if wf is None or not permission_lines.others(self):
            return wf
        under = (reach or reachmod.Reach(self, None)).follows(ref or "")
        return wf if wf.under == under else self._worked_out(("workflow under", wf.id, wf.source, under), lambda: dataclasses.replace(
            wf, under=under, steps=[dataclasses.replace(s, under=under) for s in wf.steps]))

    def placed(self, steps: list, ref: str | None) -> list:
        """:meth:`workflow_at`, for steps alone."""
        if not permission_lines.others(self):
            return steps
        under = reachmod.Reach(self, None).follows(ref or "")
        return [dataclasses.replace(s, under=under) for s in steps]

    def _with_takers(self, wf: wfmod.Workflow) -> wfmod.Workflow:
        """A workflow read for this hub: each step finds the groups that take its work in the access lists now in force
        (``work_takers``), so a change to a list is read by the workflows already read."""
        for s in wf.steps:
            s._resolve, s._own = self.work_takers, partial(self.own_scheme, wf.record)
        return wf

    def _parsed_workflow(self, source: str):
        """A workflow's text read by today's rules: each text once (``_defs``), as ``workflows`` reads them."""
        return self._worked_out(("parsed workflow", hashlib.sha256(source.encode()).hexdigest()),
                                lambda: self._with_takers(wfmod.parse(source)))

    def workflows(self) -> list[dict]:
        """Each workflow in force: ``{workflow, row, proposed}`` (how many versions of it are proposed). This runs on
        every record write (which workflows listen): each version is parsed once, by its text, and the proposed are
        counted in one read."""
        rows = self.db.workflow_versions.find({"status": "active"}, sort=[("workflow_id", ASC)])
        pending: dict[str, int] = {}
        for p in self.db.workflow_versions.find({"status": "proposed"}, fields=["workflow_id"]):
            pending[p["workflow_id"]] = pending.get(p["workflow_id"], 0) + 1
        out = []
        for r in rows:
            try:
                self._require_sealed("workflow", r)
            except Invalid:
                continue  # shown nowhere and started by nobody until restored; 'verify' names it
            def work(source=r["source"]):
                try:
                    return self._with_takers(wfmod.parse(source))
                except wfmod.DefinitionError as exc:
                    return exc
            wf = self._worked_out(("workflow", r["_id"], hashlib.sha256(r["source"].encode()).hexdigest()), work)
            if isinstance(wf, wfmod.DefinitionError):  # one unreadable version must not take every page down with it
                logging.getLogger(__name__).warning("workflow %s@%s is not readable: %s", r["workflow_id"],
                                                    r.get("version"), "; ".join(wf.problems))
                continue
            out.append({"workflow": wf, "row": r, "proposed": pending.get(r["workflow_id"], 0)})
        return out

    NAMES_NOT_GIVEN = ("a workflow in force names what Nova does not have, so that step or start fails when it is reached: "
                       "approve a version of the workflow that does not name it, or upgrade what it came from")

    def names_not_given(self) -> list[str]:
        """Each action, data provider and start guard a workflow in force names that nothing loaded gives, in words: what a
        module or an overlay's code stopped offering after the workflow was approved. What belongs to a part that is
        already said not to be running (the organization pack, a module, a connector) is left to that warning. It only
        says: nothing is switched off."""
        if not self.pack:
            return []
        quiet = [*self.module_problems, *self.connector_problems, *([self.pack.id] if self.pack_problem else [])]
        return [f"the {w['workflow'].id} workflow, {where}: there is no {kind} {name!r}"
                for w in self.workflows() for where, kind, name in self.pack.missing_names(w["workflow"])
                if not name.startswith(tuple(f"{part}{mark}" for part in quiet for mark in ".-"))]

    PERMISSIONS_NOT_SAID = ("Nova could not write down who may do what in the permission specification Standard, as it would say something else than "
                            "the access lists do. Everybody may do what they could before, by those lists. Nova tries again at each change to a "
                            "record type or a list, and when it starts. It is about")

    def permissions_not_said(self) -> list[str]:
        """The record types, by their labels, that keep the first permission specification from being made (``nova/permission_lines.py``)."""
        return permission_lines.not_said(self)

    def versions(self, wid: str) -> list[dict]:
        return self.db.workflow_versions.find({"workflow_id": wid}, sort=[("version", DESC)])

    # Workflows and blocks share one change control: anyone with standing proposes, a different person who is a policy
    # owner approves, and the approval is signed with the source's hash. Runs use what was active when they started. (A view is a
    # record, which nobody approves: nova/view_records.py.)
    KINDS = {"workflow": ("workflow_versions", "workflow_id"), "block": ("block_versions", "block_id"),
             "type": ("type_versions", "type_id"), "screen": ("screen_versions", "screen_id"),
             "skill": ("skill_versions", "skill_id"), "action": ("action_versions", "action_id"),
             "gate": ("gate_versions", "gate_id"), "setup": ("setup_versions", "setup_id")}

    SEALS = ("approved", "installed", "extended", "unextended", "upgraded", "overridden", "remarked", "renamed")

    def sealed_sha(self, kind: str, did: str, version: int) -> str | None:
        """The source hash the track recorded when this version was approved, installed or extended: the last such
        event for it that this hub wrote and sealed. An event written into the database without the hub's secret
        (a forged approval) is ignored. A row whose source does not hash to this was changed outside change control."""
        for e in self.track.trusted({"subject": f"{kind}:{did}", "action": {"$in": [f"{kind}.{a}" for a in self.SEALS]},
                                     "data.version": version}, sort=[("seq", DESC)]):
            d = e["data"] or {}
            if d.get("version") == version and d.get("source_sha256"):
                return d["source_sha256"]
        return None

    def definition_title(self, kind: str, did: str) -> str | None:
        """The title of a workflow or block, read from its newest version whatever its status (a retired one has none in
        force); None when there is none or it cannot be read."""
        table, col = self.KINDS[kind]
        row = self.db[table].find_one({col: did}, sort=[("version", DESC)], fields=["source"])
        try:
            parse = {"workflow": wfmod.parse, "action": actionsmod.parse}.get(kind) or \
                (lambda text: blockmod.parse(text, self.pack))
            return parse(row["source"]).title if row else None
        except Exception:  # noqa: BLE001
            return None

    def workflow_retired(self, wid: str) -> dict | None:
        """``{"at", "by", "title"}`` when the workflow ``wid`` was retired and has no version in force (read from the
        track), else None."""
        if self._active_workflow(wid) is not None:
            return None
        for e in self.track.trusted({"subject": {"$in": self._subjects_of("workflow", wid)}, "action": "workflow.retired"}, sort=[("seq", DESC)],
                                    limit=1):
            row = self.db.workflow_versions.find_one({"workflow_id": wid}, sort=[("version", DESC)], fields=["source"])
            try:
                title = wfmod.parse(row["source"]).title if row else wid
            except Exception:  # noqa: BLE001 - one that cannot be read is named by its id
                title = wid
            return {"at": e["at"], "by": e["actor"], "title": title}
        return None

    def sealed_active(self, kind: str, did: str) -> int | None:
        """The version the track says is in force: the newest sealed approval, installation or extension, unless a
        sealed retirement came after it. A row marked active in the database that the track does not put in force
        was switched on outside change control."""
        acts = [f"{kind}.{a}" for a in self.SEALS] + [f"{kind}.retired"]
        for e in self.track.trusted({"subject": f"{kind}:{did}", "action": {"$in": acts}}, sort=[("seq", DESC)]):
            if e["action"] == f"{kind}.retired":
                return None
            if e["action"] == f"{kind}.renamed" and not (e["data"] or {}).get("in_force"):
                continue   # an earlier version under its new name (nova/handover.py): it was put in force by nothing
            v = (e["data"] or {}).get("version")
            if v is not None:
                return v
        return None

    def _require_sealed(self, kind: str, row: dict) -> None:
        """Fail closed: a definition runs only as it was approved, and only the version the track put in force."""
        did = row["view_id" if kind == "view" else self.KINDS[kind][1]]   # (a view from before views were records)
        digest = hashlib.sha256(row["source"].encode()).hexdigest()
        key = (kind, did, row["version"], row.get("status"), digest)
        if key in self._sealed_ok:
            return
        if self.sealed_sha(kind, did, row["version"]) != digest:
            raise Invalid(f"the {kind} {did} version {row['version']} is not as it was approved (its text does not "
                          f"match the track): it will not run. Run 'nova verify' and restore it.")
        if row.get("status") == "active" and self.sealed_active(kind, did) != row["version"]:
            raise Invalid(f"the {kind} {did} version {row['version']} is marked active, but the track did not put it "
                          f"in force: it will not run. Run 'nova verify' and restore it.")
        self._sealed_ok.add(key)

    def verify(self, *, full: bool = True) -> dict:
        """The track's chain, seals and signatures, and every definition's text against what the track sealed.

        ``full=False`` (the Track page) checks only the events since the last verify, from its sealed result kept in
        the settings, and adds what it finds to that result; ``nova verify`` checks everything. The result is
        kept, with when it was checked and from which event. The result says how many events this call checked
        (``checked_now``) and, when it built on an earlier check, when that was (``earlier_at``)."""
        from .track import canonical
        last = self.db.get_setting("track_verified") if not full else None
        if last and not hmac_ok(self.track, last):
            last = None  # a result not sealed by this hub is not one to build on
        if last and not last["problems"]:
            newest = self.db.events.find_one({}, sort=[("seq", DESC)], fields=["seq", "hash"])
            if newest and newest["seq"] == last["head"]["seq"] and newest["hash"] == last["head"]["hash"]:
                # nothing since the last check: its sealed result stands, and nothing is recomputed or rewritten
                # (anchors are checked whenever there are new events, and by 'nova verify')
                v = {"ok": True, "events": last["events"], "problems": [], "head": last["head"],
                     "from": last["head"]["seq"], "at": last["at"], "full": False, "checked_now": 0,
                     "earlier_at": last["at"]}
                defs = self.definitions_problems()
                return {**v, "ok": False, "problems": defs} if defs else v
        if last:
            v = self.track.verify(since=last["head"])
            v = {**v, "events": last["events"] + v["events"], "from": last["head"]["seq"],
                 "checked_now": v["events"], "earlier_at": last["at"],
                 "problems": list(last["problems"]) + [p for p in v["problems"] if p not in last["problems"]]}
            v["ok"] = not v["problems"]
        else:
            v = {**self.track.verify(), "from": 0}
            v["checked_now"] = v["events"]
        track_part = {"ok": v["ok"], "events": v["events"], "problems": v["problems"], "head": v["head"],
                      "at": utcnow(), "full": full or not last, "from": v["from"]}
        track_part["mac"] = self.track.seal("verified:" + canonical({k: x for k, x in track_part.items() if k != "mac"}))
        self.db.set_setting("track_verified", track_part)
        v["at"], v["full"] = track_part["at"], track_part["full"]
        defs = self.definitions_problems() + (self.scope_problems() + self.limit_marks_problems() + self.definition_record_problems() + self.module_record_problems() if full else [])
        return {**v, "ok": False, "problems": list(v.get("problems") or []) + defs} if defs else v

    def scope_problems(self) -> list[str]:
        """The records whose ``scope`` column says something other than
        the record does: the access rules read it, and a lie in it would show or hide the wrong records.
        ``LocalRecordStore.give_scopes`` writes them anew."""
        if not hasattr(self.records, "scope_disagreements"):
            return []
        bad = self.records.scope_disagreements()
        return [f"records: {len(bad)} record{'s' if len(bad) != 1 else ''} keep a scope that is not the one their "
                f"record says ({', '.join(bad[:3])}{'...' if len(bad) > 3 else ''}): give_scopes writes them anew"] if bad else []

    def record_restore(self, actor: dict, note: str = "") -> int:
        """After the database was restored from a backup: a policy owner, on the server that holds the secret,
        records in the track that the events after the restored head were lost, and the anchors hold the track from
        here on. Without this, verify keeps reporting the anchored events the restore lost; nothing is dropped
        silently."""
        if actor.get("kind") != "person":
            raise Denied("a restore is recorded by a person")
        self.require(actor, "policy_owner", "organization:main", "record a restore")
        if not self.track.holds_secret():
            raise Denied("this server does not hold the secret that sealed the track: set NOVA_SECRET to it")
        v = self.track.verify()
        other = [p for p in v["problems"] if "was anchored on" not in p]
        if other:
            raise Invalid("the restored track does not verify apart from its anchors, so it is not one to build on: "
                          + "; ".join(other[:5]))
        if v["ok"]:
            raise Invalid("nothing was lost: the track still holds every anchored event")
        lost = self.track.anchored_head()
        try:
            seq = self.track.record_restore(actor, lost, note)
        except ValueError as exc:
            raise Invalid(str(exc)) from None
        self._sealed_ok = set()
        self.db.del_setting("track_verified")
        return seq

    def definitions_problems(self) -> list[str]:
        """Every active or retired definition whose text no longer matches what the track sealed."""
        out = []
        for kind, (table, col) in {**self.KINDS, "view": ("view_versions", "view_id")}.items():   # (the views there were before they were records)
            for row in self.db[table].find({"status": {"$in": ["active", "retired"]}}, sort=[(col, ASC), ("version", ASC)]):
                try:
                    self._require_sealed(kind, row)
                except Invalid as exc:
                    out.append(str(exc).split(":")[0] + ": its text does not match the track")
        return out

    def _propose(self, kind: str, actor: dict, did: str, source: str, note: str, module: str | None = None,
                 extra: dict | None = None, tell: bool = False, based_on: int | None = None,
                 together: str | None = None) -> dict:
        """A version waiting for a policy owner who did not write it. ``tell``: the policy owners who may approve it get
        a notice on their work (a change somebody asked for; an install's or upgrade's own proposals are told on the
        module's page). ``based_on``: the proposed version whose text this one carries on (a change made on top of
        one still waiting): whoever wrote it is not a second person for this one either (``approval_refusal``), and
        when this one goes into force the earlier one is closed as replaced (``_activate``). Only a version still
        waiting is built on: a declined, withdrawn or approved one is not. ``together``: the id it shares with the others
        it is proposed with (``propose_together``, which alone builds on a version that has one)."""
        table, col = self.KINDS[kind]
        source = self._written(source)
        with self.db:
            if based_on is not None:
                under = self.db[table].find_one({col: did, "version": based_on})
                if not under or under["status"] != "proposed":
                    raise Invalid(f"version {based_on} is no longer waiting for approval, so a change cannot be built "
                                  f"on it: make the change again on what is in force")
                if under.get("together") and not together:
                    raise Invalid(f"version {based_on} was proposed together with {self._others_together(kind, under)}: "
                                  f"a change built on it is proposed together with one built on each of them")
            version = (self.db[table].max("version", {col: did}) or 0) + 1
            self.db[table].insert({"_id": f"{did}@{version}", col: did, "version": version, "status": "proposed",
                                   "source": source, "author": actor["id"], "note": note, "created_at": utcnow(),
                                   "approved_by": None, "approved_at": None, "module": module or "",
                                   **({"based_on": based_on} if based_on is not None else {}),
                                   **({"together": together} if together else {}),
                                   **({"rules": self.rules_by_state()} if self._by_setup_flow(kind, {"module": module}) else {})})
            seq = self.track.append(actor, f"{kind}.proposed", f"{kind}:{did}",
                                    data={"version": version, "note": note, **(extra or {}),
                                          **({"together": together} if together else {})})
            if tell:
                self._tell_of_proposal(kind, actor, did, version, note, seq, source)
        return {f"{kind}_id": did, "version": version}

    def _definition_name(self, kind: str, did: str, source: str) -> str:
        """What a definition is called in words: a record type by its label, the rest by their title."""
        if kind == setup_flow.KIND:
            return setup_flow.title_of(did)
        rt = self.record_type(did) if kind == "type" else None
        if rt is not None:
            return rt.label
        said = remarks.meaning(source)
        return str(said.get("title") or said.get("label") or did) if isinstance(said, dict) else did

    PAGES = {"type": ("types", "type"), "screen": ("screens", "screen"), "skill": ("skills", "skill"), "gate": ("gates", "gate"), "setup": ("setup", "workflow")}

    def _tell_of_proposal(self, kind: str, actor: dict, did: str, version: int, note: str, seq: int,
                          source: str) -> None:
        """A notice to each policy owner who may approve a proposed definition (not the author, nor the author's sponsor),
        closed for all of them once it is approved, declined or withdrawn (``_settle_approval``)."""
        noun = self.PAGES.get(kind, (None, kind))[1]
        name = self._definition_name(kind, did, source)
        href = f"/define/{self.PAGES[kind][0]}/{did}#v{version}" if kind in self.PAGES else \
            f"/{kind}s/{did}#v{version}" if kind == "workflow" else f"/{kind}s/{did}"
        author = self.db.members.get(actor["id"]) or {}
        table, col = self.KINDS[kind]
        row = self.db[table].find_one({col: did, "version": version})
        # not the author's sponsor, nor whoever wrote a proposal this one is built on (``approval_refusal``)
        to, refused, waits_in = self._told_of(kind, row)
        if waits_in:   # nothing is approved from there: whoever moves it on is told that it is there
            its = {"opens": [r for r in (self.definition_ref(kind, did),) if r]}   # of whoever moves it on there, not every policy owner
            self._tell_approvers(actor, seq, set(), notices.when(f"A change to the {name} {noun} waits in {waits_in}", f"A change to {notices.RECORD} waits", **its),
                                 [notices.who(actor), " sent it there", notices.when(f": {note}" if note else "", **its), ". It is moved on on its page."],
                                 href, waits=f"{kind}:{did}@{version}", to=to)
            return
        self._tell_approvers(actor, seq, {author.get("sponsor") or ""} | refused,
                             f"A change to the {name} {noun} waits for your approval",
                             [notices.who(actor), f" proposed a new version of the {name} {noun}" + (f": {note}" if note else "")
                              + f". {schema.sentence(self.who_approves_words())} approves it, or declines it, on its page."], href, waits=f"{kind}:{did}@{version}")

    def _check_writer(self, kind: str, actor: dict, did: str, source: str) -> None:
        """Whether this member may write a text of this kind at all, alone or with others (``propose_together``): code is written by a
        person, for model output is data, and what an agent is told to do is not its own to rewrite."""
        try:
            said = remarks.raw(source) if kind == "block" else {}
        except remarks.TextError:
            said = {}
        if actor.get("kind") != "person" and kind == "action":
            raise Denied("code is written by a person: an agent never proposes an action")
        if actor.get("kind") != "person" and kind == "block" and (runs := said.get("runtime", "python")) != "prompt":
            raise Denied(f"only a person may propose {schema.a_an(str(runs))} block: agents never write code or engine calls")
        if kind in ("skill", "block") and actor.get("kind") == "agent":
            mine = (self.db.members.get(actor["id"]) or actor).get("profile", {}).get("skills", [])
            extends = said.get("extends")   # a prompt block is also what its profile lists when it extends a skill the agent has
            if did in mine or (extends and extends in mine):
                raise Denied(f"{actor.get('name') or actor['id']} takes the {kind} {did!r} on its own profile, so it "
                             f"does not propose a change to it: a person does, and another policy owner approves it")

    def _propose_edit(self, kind: str, actor: dict, did: str, source: str, note: str, module: str | None = None,
                      extra: dict | None = None, based_on: int | None = None, shortcut: bool = True) -> dict:
        """What an edit through the editors, the builder, the canvas or the canvas comes to: a proposal for a
        second policy owner, as ever, unless the text it brings says what the one in force says (only its remarks, its layout
        or its format differ) and a policy owner makes it: that changes nothing that runs, so it is put in force at once as
        a version of its own (``<kind>.remarked``, on the track), as an upgrade's remarks are. A proposal already waiting for
        approval is not passed over this way: it would be left behind. ``shortcut=False`` never takes that way: a change
        a model wrote (from the chat) always waits for a second policy owner, whoever made it."""
        self._check_writer(kind, actor, did, source)
        row = self._active_row(kind, did)
        written = self._written(source)
        table, col = self.KINDS[kind]
        if (shortcut and row is not None and written != row["source"] and actor.get("kind") == "person"
                and actor.get("status") == "active" and self.is_policy_owner(actor)
                and remarks.same_meaning(row["source"], written)
                and not self.db[table].exists({col: did, "status": "proposed"})):
            with self._definitions_change():
                version = self._remarked(actor, kind, did, written, (note or "Remarks and layout only")[:200], row, None)
            return {f"{kind}_id": did, "version": version, "remarked": True}
        self._setup_sends(actor, kind, did, note)
        return self._propose(kind, actor, did, source, note, module, extra, tell=True, based_on=based_on)

    @staticmethod
    def _written(source: str) -> str:
        """The text a new version is stored as: its data (remarks kept) in the one layout of the writer
        (``remarks.dumps``), whatever the layout, or the format (TOML is still read), it came in. A text that does not
        read is kept as it is: the checks that read it say why."""
        try:
            return remarks.dumps(remarks.raw(source))
        except remarks.TextError:
            return source

    def approval_refusal(self, actor: dict, row: dict) -> str | None:
        """Why this person may not approve ``row`` though they are a policy owner, or None: the one place that says so,
        for every approval (a definition's version, a policy change, a module's removal: a row with its ``author``)
        and for the pages and lists that offer it (no one is shown a button that ends in a refusal). A version built on one still waiting (``based_on``) carries that one's text, so whoever
        wrote any version in that chain is no second person for it; and one proposed together with others is approved
        with them, so whoever may not approve one of them may approve none. Where Setup's workflow asked for no second person
        when it was proposed (``second_person_asked``), nobody is refused here."""
        own_way = "another policy owner approves a setup code for your own account"
        if not self.second_person_asked(row)[0]:   # (nobody approves a way in to their own account, whatever a workflow says)
            return own_way if row.get("kind") == CODE and row.get("key") == actor["id"] else None
        rows = [r for _, r in self.rows_together(row["together"])] if row.get("together") else [row]
        for i, proposal in [(i, p) for r in rows for i, p in enumerate(self._proposal_chain(r))]:
            mine = "" if i == 0 else " in the change it builds on"
            if proposal["author"] == actor["id"]:
                return ("whoever proposed a change does not approve it" if i == 0 else
                        "you proposed a change this one builds on, so another policy owner approves it")
            # a second person means someone who could not have written it: not the author's sponsor (who answers for
            # the agent and may hold its credential), nor anyone who issued the author a credential still in use
            author = self.db.members.get(proposal["author"])
            if author and author["sponsor"] == actor["id"]:
                return (f"the sponsor of whoever proposed a change{mine} does not approve it: another policy owner does")
            if self.db.tokens.exists({"member": proposal["author"], "issued_by": actor["id"], "revoked": 0}):
                return (f"you issued a credential to whoever proposed this change{mine}, so another policy owner "
                        f"approves it (or revoke that credential first)")
            # a passphrase set with their code, or a setup code not yet used, is a way in as the author too
            if (self.db.passphrases.exists({"_id": proposal["author"], "issued_by": actor["id"]})
                    or self.db.setup_codes.exists({"member": proposal["author"], "issued_by": actor["id"],
                                                   "used_at": None})):
                return f"you gave whoever proposed this change{mine} a setup code, so another policy owner approves it"
        if row.get("kind") == CODE and row.get("key") == actor["id"]:
            return own_way
        return None

    def stale_by(self, row: dict) -> int | None:
        """The version approved after this proposal was made, when there is one: the proposal is stale, approving it would
        quietly undo that, so it is refused (``_activate``) and its page offers no Approve. None otherwise."""
        pair = next(((t, c) for t, c in self.KINDS.values() if c in row), None)
        if pair is None or row.get("status") != "proposed":
            return None
        newer = self.db[pair[0]].find_one({pair[1]: row[pair[1]], "status": "active", "version": {"$gt": row["version"]}})
        return newer["version"] if newer else None

    def _proposal_chain(self, row: dict) -> list[dict]:
        """``row`` and, following ``based_on``, each proposal whose text it carries (whatever became of them since)."""
        table = next((t for t, c in self.KINDS.values() if c in row), None)
        col = next((c for t, c in self.KINDS.values() if c in row), None)
        out, seen = [row], {row.get("version")}
        while table and row.get("based_on") is not None and row["based_on"] not in seen:
            seen.add(row["based_on"])
            row = self.db[table].find_one({col: row[col], "version": row["based_on"]})
            if not row:
                break
            out.append(row)
        return out

    def _approval_alone(self, actor: dict, row: dict, alone: str = "") -> dict:
        """The data an approval of ``row`` carries: ``{}`` for a plain one; the owner's alone data where the two-person rule
        (``approval_refusal``) would have refused them and they gave a reason (``_alone_data``). Raises ``Denied`` with the
        rule's words where it refuses and there is no alone."""
        why = self.approval_refusal(actor, row)
        extra = self._alone_data(actor, alone, bool(why) and self.second_person_asked(row)[1])
        if why and not extra:
            raise Denied(why)
        return extra

    def _approvable(self, kind: str, actor: dict, did: str, version: int, alone: str = "",
                    together: str | None = None, comment: str = "") -> dict:
        """The proposed version, when this person may approve it. ``together``: the id of the set being approved
        (``approve_together``); a version that is part of one is approved no other way. ``comment``: what they say with it, which Setup's
        workflow may ask for."""
        table, col = self.KINDS[kind]
        row = self.db[table].find_one({col: did, "version": version})
        if not row or row["status"] != "proposed":
            raise Invalid("only a proposed version can be approved")
        if row.get("together") and row["together"] != together:
            raise Invalid(f"this version was proposed together with {self._others_together(kind, row)}: they are "
                          f"approved together, not one alone")
        if actor["kind"] != "person":
            raise Denied(f"{schema.a_an(kind)} change is approved by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", f"approve {kind} changes")
        if why := self.approve_refusal(actor, kind, row, comment or alone):
            raise Denied(why)
        return {**row, "_alone": self._approval_alone(actor, row, alone), "_comment": comment.strip()}   # (``_activate`` reads them; never stored)

    def _waits(self, kind: str, row: dict) -> str:
        """What the notices of a proposed version say waits (``_tell_approvers``): one proposed together with others has one
        notice with them."""
        return f"together:{row['together']}" if row.get("together") else f"{kind}:{row[self.KINDS[kind][1]]}@{row['version']}"

    def _signs(self, kind: str, row: dict, d, meaning: str = "", others: str = "") -> tuple[str, dict]:
        """What approving a proposed version signs, in words, and what its event says besides. ``d``: its text, read; ``others``: what it is
        approved together with, in words. Code is named by its digest whichever way it is approved. For an own action the words are
        always these, and a ``meaning`` the approver gives is added to them as their own note."""
        whole = f", together with {others}" if others else ""
        name = f"I approve version {row['version']} of {self._together_name(kind, row)}"
        if kind == "block":
            what = {"python": "its Python code", "prompt": "its prompt", "external": f"its call to {d.engine}"}[d.runtime]
            return (meaning or f"{name}, including {what}{whole}",
                    {"runtime": d.runtime, "code_sha256": d.code_sha256} if d.code else {"runtime": d.runtime})
        if kind == "action":
            flows = actionsmod.class_flows(self, d)["listed"]
            return (f"{name}, including its Python code (sha256 {d.code_sha256}) and the writes it declares: {d.writes_in_words()}"
                    + (f"; and what it may ask Nova for while it runs: {d.asks_in_words(self)}" if d.asks else "")
                    + (f"; and these flows to other readers: {'; '.join(flows)}" if flows else "") + whole
                    + (f". My note: {meaning.strip()}" if meaning.strip() else ""),
                    {"code_sha256": d.code_sha256, "writes": d.declared_writes(), "flows": flows, **({"asks": d.asks} if d.asks else {})})
        unread = web_access.unread_in(d, self.pack) if kind == "workflow" else []
        return meaning or f"{name}{whole}", {"unread": unread} if unread else {}

    def _activate(self, kind: str, actor: dict, did: str, version: int, row: dict, meaning: str, extra=None,
                  together: dict | None = None) -> None:
        """Put a proposed version in force, with its signed event. ``together``: the whole set it is approved with, which
        what is signed names (``approve_together``)."""
        table, col = self.KINDS[kind]
        digest = hashlib.sha256(row["source"].encode()).hexdigest()
        newer = self.db[table].find_one({col: did, "status": "active", "version": {"$gt": version}})
        if newer:  # approving it would quietly undo what was approved since
            raise Invalid(f"version {newer['version']} was approved after this was proposed: propose the change again "
                          f"from version {newer['version']}")
        self.db[table].update({col: did, "status": "active"}, {"$set": {"status": "retired"}}, many=True)
        n = self.db[table].update({col: did, "version": version, "status": "proposed"},
                                  {"$set": {"status": "active", "approved_by": actor["id"], "approved_at": utcnow()}})
        if n != 1:  # someone else approved, withdrew or declined it a moment ago
            raise Invalid(f"version {version} is no longer proposed")
        self._settle_approval(self._waits(kind, row))
        for earlier in self._proposal_chain(row)[1:]:  # what it was built on is in force within it: not left waiting
            if self.db[table].update({col: did, "version": earlier["version"], "status": "proposed"},
                                     {"$set": {"status": "withdrawn", "replaced_by": version}}):
                self._settle_approval(self._waits(kind, earlier))
                self.track.append(actor, f"{kind}.withdrawn", f"{kind}:{did}",
                                  data={"version": earlier["version"],
                                        "reason": f"replaced by version {version}, which carries it",
                                        **({"together": earlier["together"]} if earlier.get("together") else {})})
        alone = row.get("_alone") or {}
        self.track.append(actor, f"{kind}.approved", f"{kind}:{did}",
                          data={"version": version, "source_sha256": digest, **(extra or {}), **alone,
                                **({"comment": row["_comment"]} if row.get("_comment") else {}),
                                **({"together": together["id"]} if together else {})},
                          signed={kind: did, "version": version, "source_sha256": digest,
                                  "meaning": self._alone_meaning(meaning) if alone else meaning,
                                  **({"together": together} if together else {})})

    def _withdraw(self, kind: str, actor: dict, did: str, version: int, reason: str) -> None:
        """Close a proposed version: its author takes it back, or a policy owner declines it. One proposed together with
        others closes them all."""
        table, col = self.KINDS[kind]
        with self.db:
            row = self.db[table].find_one({col: did, "version": version})
            if not row or row["status"] != "proposed":
                raise Invalid("only a proposed version can be withdrawn or declined")
            if why := self.decline_refusal(actor, kind, row, reason):
                raise Denied(why)
            tid = row.get("together")
            for k, r in self.rows_together(tid) if tid else [(kind, row)]:
                self.db[self.KINDS[k][0]].update({"_id": r["_id"], "status": "proposed"}, {"$set": {"status": "withdrawn"}})
                self.track.append(actor, f"{k}.withdrawn", f"{k}:{r[self.KINDS[k][1]]}",
                                  data={"version": r["version"], "reason": reason, **({"together": tid} if tid else {})})
            self._settle_approval(self._waits(kind, row))

    def finished_in(self, wf: wfmod.Workflow) -> list[str]:
        """The states of a workflow in which the work on its record is finished (``states.terminal_states``), as its record's type has them."""
        rt = self.record_type(wf.record) if wf.record else None
        return terminal_states(wf.shape or {}, rt.begins if rt is not None else None)

    def check_workflow(self, source: str, *, approving: bool = False, legacy: bool = False, member: dict | None = None) -> wfmod.Workflow:
        """Parse a workflow and check it against this organization: the pack's roles, skills and actions, and the blocks
        it uses. Raises DefinitionError with every problem. A text approved before is checked like any other: going
        back to an earlier version is a proposal, by today's rules. A text with a ``#`` comment is refused (``remark``
        says what a comment would), unless it is ``approving`` or ``legacy``: a text already in force or proposed,
        which an earlier Nova let carry comments, is read as it is. ``member``: who asks, told of a field a block takes that they
        may not read what they are told of one that is not there (``_taken_problems``); None: Nova itself."""
        if not (approving or legacy):
            wfmod.no_comments(source)
        problems: list[str] = []
        try:
            wf = self._with_takers(wfmod.parse(source, self.pack))
        except wfmod.DefinitionError as exc:
            problems = exc.problems
            try:
                wf = self._with_takers(wfmod.parse(source))
            except wfmod.DefinitionError:
                raise exc from None
        problems += [p for p in self._block_problems(wf, approving=approving) if p not in problems]
        problems += [p for p in self._own_action_problems(wf) if p not in problems]
        problems += self.setup_use_problems(wf)
        if not legacy:
            problems += [p for p in leads_back(wf.shape or {}) if p not in problems]
            problems += self._own_id_problems(wf.id)
            rt = self.record_type(wf.record) if wf.record else None
            problems += [p for p in (wf.shape or {}).get("unmarked") or [] if p not in problems   # where the work is finished
                         and not (rt is not None and p.state and p.state == rt.begins)]   # (not where it is sent back to begin again)
            problems += [p for p in self._value_problems(wf, approving=approving) if p not in problems]
            problems += [p for p in self._taken_problems(wf, approving=approving, member=member) if p not in problems]
        problems += [p for p in self._state_problems(wf) if p not in problems]
        problems += [p for p in self._field_problems(wf) if p not in problems]
        problems += [p for p in self.gate_problems(wf) if p not in problems]
        problems += [p for p in self.flow_screen_problems(wf) if p not in problems]
        problems += [p for p in person_paths.workflow_problems(self, wf) if p not in problems]
        problems += [p for p in self._link_problems(wf) if p not in problems]
        problems += [p for p in self._start_field_problems(wf) if p not in problems]
        problems += [p for p in self._same_input_problems(wf) if p not in problems]
        problems += [p for p in self._linked_each_problems(wf) if p not in problems]
        problems += [p for p in self._notice_problems(wf) if p not in problems]
        problems += [p for p in self._stand_in_problems(wf) if p not in problems]
        problems += [p for p in self._source_problems(wf) if p not in problems]
        # an agent that reads outside words writes a draft, and the workflow leads it to a person first
        problems += [p for p in web_access.problems_in(self, wf, self.web_roles()) if p not in problems]
        if problems:
            raise wfmod.DefinitionError(problems)
        return wf

    def _start_field_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A workflow that starts by itself, on a record's event or by the clock, asks nobody its start form
        (``Engine.on_record``, ``Engine._tick``): a required input that such a start cannot give refuses every one of them.
        A record's event gives the record's field of the input's name; both give an input's ``default``, and one that
        ``new_record`` fills from the record (a yes or no that is not given is no). By hand the form is asked as it is."""
        needed = [f for f in wf.inputs if f.get("required") and f.get("default") in (None, "", []) and f.get("type") != "boolean"]
        if not needed:
            return []
        about = self.record_type(wf.record) if wf.record else None
        filled = {m.group(1) for name, tmpl in wf.new_record.items() if about is not None and about.field(name)
                  and (m := re.fullmatch(r"\{\{\s*input\.([A-Za-z0-9_-]+)\s*\}\}", str(tmpl)))}
        change, _, tid = (wf.event or "").partition(":")
        rt = self.record_type(tid) if change.startswith("record.") and tid else None
        problems = []
        for f in needed:
            name = f["name"]
            if rt is not None and name not in rt.top_keys() and not (name in filled and about.id in (rt.id, *rt.ancestors)):
                problems.append(f"input {name}: a start by this event ({wf.event}) cannot give {name!r}: it takes the {rt.label} "
                                f"record's own field of that name, and there is none. Do not require it, give it a default, or "
                                f"add the field to the record type")
            if wf.schedule and not (name in filled and wf.for_each):
                problems.append(f"input {name}: a start by this schedule ({wf.schedule}) cannot give {name!r}: nobody is asked. "
                                f"Do not require it, or give it a default")
        return problems

    def _same_input_problems(self, wf: wfmod.Workflow) -> list[str]:
        """An input with ``same`` (a reference limited to the record's own scope) names a field that the workflow's
        record has, and that each type the input takes has too, of the same kind and holding one value."""
        problems, rt = [], self.record_type(wf.record) if wf.record else None
        for f in wf.inputs:
            if not f.get("same"):
                continue
            mine = rt.field(f["same"]) if rt else None
            where = f"input {f['name']}: same {f['same']!r}"
            if rt is None:
                problems.append(f"{where}: the workflow is about no record for it to share {schema.a_an(f['same'])} with")
            elif mine is None or mine.get("list") or "*" in mine["path"] or mine["type"] == "table":
                problems.append(f"{where}: {rt.label} has no field {f['same']!r} of one value to share")
            else:
                for t in self.concrete([f["target"]] if isinstance(f.get("target"), str) else f.get("target") or []):
                    tt = self.record_type(t)
                    theirs = tt.field(f["same"]) if tt else None
                    if tt is not None and (theirs is None or theirs["type"] != mine["type"] or theirs.get("list")
                                           or "*" in theirs["path"]):
                        problems.append(f"{where}: {tt.label} has no {mine['type']} field {f['same']!r} to share it by")
        return problems

    def _source_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A step's ``sources`` name record types this organization has, and one that says ``@in_use`` names a type whose
        lifecycle has an ``in_use`` state (else nothing of it would ever be in force, and the agent would find nothing)."""
        from . import sources as srcs
        problems = []
        for s in wf.steps:
            for spec in s.sources:
                tid = spec["type"] if spec["kind"] == "type" else spec["ref"].split("/", 1)[0]
                rt = self.record_type(tid)
                if rt is None:
                    problems.append(f"step {s.id}: sources: {srcs.source_id(spec)} names no record type this organization has")
                elif spec.get("in_use") and not (getattr(rt, "lifecycle", None) or {}).get("in_use"):
                    problems.append(f"step {s.id}: sources: {srcs.source_id(spec)} asks for the records in force, and "
                                    f"{rt.label} has no lifecycle state that is its in_use state")
        return problems

    def _notice_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A ``notice.send`` says whom it tells and in what words, checked where the workflow is written and not when the
        step runs: ``to`` names someone (each one written out is a role of this organization, as ``role:<id>``, or a
        member, by id or as ``member:<id>``; a ``{{placeholder}}`` is read when it runs), and ``text`` is not empty."""
        problems = []
        for s in [*wf.steps, *wf.on_cancel]:
            if s.action != "notice.send":
                continue
            where = f"step {s.id}: notice.send"
            params = s.params or {}
            wanted = params.get("to")
            wanted = list(wanted) if isinstance(wanted, (list, tuple)) else [wanted]
            wanted = [str(w).strip() for w in wanted if w is not None and str(w).strip()]
            if not wanted:
                problems.append(f"{where}: to says who is told: a member, role:<role> or a list of those")
            for to in wanted:
                if "{{" in to:
                    continue
                if to.startswith("role:"):
                    if not self.db.roles.get(to[5:]):
                        problems.append(f"{where}: to names {to!r}, and this organization has no such group")
                elif not self.db.members.find_one({"_id": to.removeprefix("member:")}, fields=["id"]):
                    problems.append(f"{where}: to names {to!r}, and this organization has no such member "
                                    f"(write a member's id, member:<id> or role:<role>)")
            if not str(params.get("text") or "").strip():
                problems.append(f"{where}: text is the notice's words, and it has none")
        return problems

    def _stand_in_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A workflow a record type runs in place of another (``instead_of``) goes on being about that type and starting
        when the other would: else a version of it would leave nobody told."""
        problems = []
        for rt, old in self.stands_in_for(wf.id):
            theirs = self._active_workflow(old)
            problems += self.stand_in_problems(rt, theirs, wf) if theirs is not None else []
        return problems

    def _linked_each_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A step's ``for_each = "{{linked.<Type>.<field>}}"`` names a record type of this organization and a reference
        field of it, and the workflow is about a record for it to point at."""
        problems = []
        for s in wf.steps:
            named = wfmod.linked_each(s.for_each)
            if not named:
                continue
            tid, fname = named
            lrt = self.record_type(tid)
            f = lrt.field(fname) if lrt else None
            if not wf.record:
                problems.append(f"step {s.id}: for_each {s.for_each}: the workflow is about no record for them to name")
            elif lrt is None:
                problems.append(f"step {s.id}: for_each {s.for_each}: there is no record type {tid!r}")
            elif (f is None or f["type"] != "reference") and not any(x["rel"] == fname for x in lrt.links):
                refs = [x["name"] for x in lrt.fields if x["type"] == "reference"] + [x["rel"] for x in lrt.links]
                problems.append(f"step {s.id}: for_each {s.for_each}: {lrt.label} has no reference field {fname!r}"
                                + (f" (its references: {', '.join(refs)})" if refs else ""))
        return problems

    def _link_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A step's ``requires_links`` names links its record's type has: one it allows, or (``from``) one the other
        type allows that may point at it."""
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None:
            return []
        problems = []
        for s in wf.steps:
            for need in s.requires_links:
                if need["from"]:
                    other = self.record_type(need["from"])
                    x = other.link(need["rel"]) if other else None
                    if not other:
                        problems.append(f"step {s.id}: requires_links {need['rel']!r}: there is no record type "
                                        f"{need['from']!r}")
                    elif not x or not ("*" in x["to"] or any(rt.is_a(t) for t in x["to"])):
                        problems.append(f"step {s.id}: requires_links {need['rel']!r}: {schema.a_an(schema.mid_sentence(other.label))} has no "
                                        f"link {need['rel']!r} that may point at {schema.a_an(schema.mid_sentence(rt.label))}")
                elif not rt.link(need["rel"]):
                    rels = [x["rel"] for x in rt.allowed_links()]
                    problems.append(f"step {s.id}: requires_links {need['rel']!r}: {schema.a_an(schema.mid_sentence(rt.label))} has no such "
                                    f"link" + (f" (its links: {', '.join(rels)})" if rels else ""))
        return problems

    def missing_links(self, step, ref: str, outcome: str | None = None) -> list[str]:
        """What a step's ``requires_links`` still wants of the record, in words (empty: it has them all). On a gate,
        for the outcome decided (or, without one, for any)."""
        rt = self.record_type(ref.split("/", 1)[0])
        out = []
        for need in getattr(step, "requires_links", []) or []:
            if outcome is not None and need.get("outcomes") is not None and outcome not in need["outcomes"]:
                continue
            if need["from"]:
                n = self._linked_there({"to_ref": ref, "rel": need["rel"], "from_ref": self.family_rx(need["from"])}, "from_ref")
                other = self.record_type(need["from"])
                x = other.link(need["rel"]) if other else None
                words = (other.plural if need["min"] > 1 else other.label).lower() if other else need["from"]
                what = f"{words} linked to it" + (f" as {x['label'].lower()}" if x else "")
            else:
                n = self._linked_there({"from_ref": ref, "rel": need["rel"]}, "to_ref")
                x = rt.link(need["rel"]) if rt else None
                what = (x["label"] if x else need["rel"]).lower()
            if n < need["min"]:
                out.append(f"{what}" + (f" ({need['min']} needed, {n} so far)" if need["min"] > 1 else ""))
        return out

    def _state_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A step's ``state`` is a state of its record's lifecycle; a ``[new_record]`` state is one too. And the
        type whose own workflow this is, as in force and as written, fits it (``catalog.lifecycle_fit``)."""
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None:
            return []
        states = rt.states()
        made_here = [] if not (rt.abstract and wf.new_record) else [
            f"new_record: {rt.label} is abstract: a run makes a record of a type under it, named as the workflow's record"]
        written = self._def_get("type", wf.record)  # the type as written, without its workflow's moves
        fit = lifecycle_fit(written, wf) if written and (written.workflow or {}).get("id") == wf.id else []
        if written is not None and schema.scope_of(written) and wf.id in self._scope_choices(written, {})[0]:
            fit = lifecycle_fit(written, wf)  # one its scope lists: it fits the type as its own does
        for g in specifications.workflows_given(self):   # and each type a specification gives it to
            if g["workflow"] == wf.id and (t := self._def_get("type", g["type"])) is not None:
                fit += [specifications.reason(specifications.Of(g["by"]), f" gives it to {t.label}: {p}") for p in self._unlike(t, wf) or lifecycle_fit(t, wf)]
        if not states:
            # written as states and edges, the run keeps where it is (``run["at"]``, Engine._move_record)
            return made_here + [f"step {s.id}: state: {schema.a_an(wf.record)} has no lifecycle to move" for s in wf.steps
                                if s.state and not s.on_edge]
        # written as states and edges, a stop the state field has no value for is the run's own (``run["at"]``)
        problems = [f"step {s.id}: state {s.state!r} is not a state of {schema.a_an(wf.record)} ({', '.join(states)})"
                    for s in wf.steps if s.state and s.state not in states and not s.on_edge]
        field = (rt.lifecycle or {}).get("field")
        made = (wf.new_record or {}).get(field) if field else None
        if isinstance(made, str) and "{{" not in made and made not in states:
            problems.append(f"new_record: {field} {made!r} is not a state of {schema.a_an(wf.record)} ({', '.join(states)})")
        return made_here + problems + fit

    def _field_problems(self, wf: wfmod.Workflow) -> list[str]:
        """What the workflow says of its record that the record's type does not hold: a condition that reads a field it
        has none of, or compares its state field to a state it does not have, and a ``record.update`` of a field (or
        a state) it has none of. Such a workflow is approved, then fails, or never holds, at run time."""
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None:
            return []
        # where the workflow's states are its own records' (``takes_states``), its conditions read those too; one that runs beside the
        # record's workflow reads the type's, as ever
        own = self.type_following(rt, wf) if (wf.shape or {}).get("states") else rt
        rt, theirs = (own, rt.states()) if own.states_by else (rt, [])
        have = {f["name"] for f in rt.fields} | rt.top_keys()
        states, sfield = list(dict.fromkeys([*rt.states(), *theirs])), (rt.lifecycle or {}).get("field")
        listed = ", ".join(f["name"] for f in rt.fields)
        problems = []

        def no_field(where: str, name: str) -> str:
            near = difflib.get_close_matches(name, sorted(have), n=1)
            return (f"{where}: {rt.label} has no field {name!r}" + (f' (did you mean "{near[0]}"?)' if near else "")
                    + (f" (its fields: {listed})" if listed and not near else ""))

        def literals(node) -> list | None:
            if node[0] == "lit":
                return [node[1]]
            if node[0] == "list" and all(i[0] == "lit" for i in node[1]):
                return [i[1] for i in node[1]]
            return None

        def states_in(node, where: str) -> None:  # record.<state field> == 'x', != 'x', in ['x', ...]
            if not isinstance(node, tuple):
                return
            if node[0] == "cmp" and node[1] in ("==", "!=", "in") and sfield and states:
                for path, other in ((node[2], node[3]), (node[3], node[2])):
                    if path[0] == "path" and path[1] == f"record.{sfield}" and literals(other):
                        problems.extend(f"{where}: {sfield} is never {v!r}: it is not a state of a {wf.record} "
                                        f"({', '.join(states)})" for v in literals(other)
                                        if isinstance(v, str) and v not in states)
            for child in node[1:]:
                for c in child if isinstance(child, list) else [child]:
                    states_in(c, where)

        for s in wf.steps:
            conds = [("when", s.when), ("agent_criteria", s.agent_criteria), ("until", None if s.for_each else s.until),
                     *((f"edge {o}: when", c) for o, c in s.outcome_when.items()),
                     *((f"edge {r[0]}: when", r[1]) for r in s.route if len(r) == 2)]
            for label, cond in conds:
                if not cond:
                    continue
                where = f"step {s.id}: {label}"
                try:
                    paths = expr.paths(cond)
                    tree = expr.Parser(cond).parse()
                except expr.ExprError:
                    continue  # said when the workflow is read
                for p in paths:
                    bits = p.split(".")
                    if bits[0] == "record" and len(bits) > 1 and bits[1] not in have and not person_paths.reaches(rt, p[7:]):
                        problems.append(no_field(where, bits[1]))
                states_in(tree, where)
            if states and not wf.shape:  # a person's move on the record's page meanwhile: to a state it has
                problems.extend(f"step {s.id}: moves: {m!r} is not a state of a {wf.record} ({', '.join(states)})"
                                for m in s.moves if m not in states)
            if s.action != "record.update" or s.block:
                continue
            ref = s.params.get("ref") if "ref" in s.params else "{{run.record}}"
            ref = str(ref or "").strip()
            if ref in ("{{run.record}}", "{{ run.record }}"):
                target = rt
            elif "/" in ref and "{{" not in ref.split("/", 1)[0]:
                target = self.record_type(ref.split("/", 1)[0])
            else:
                continue  # a record an earlier step made or found: its type is not known here
            if target is None:
                continue
            thave = {f["name"] for f in target.fields} | target.top_keys()
            where = f"step {s.id}: record.update"
            for key in ("set", "append", "increment", "decrement"):
                given = s.params.get(key)
                paths = list(given) if isinstance(given, (dict, list)) else []
                for path in paths:
                    head = str(path).split(".")[0]
                    if head not in thave:
                        near = difflib.get_close_matches(head, sorted(thave), n=1)
                        problems.append(f"{where}: {key}: {target.label} has no field {head!r}"
                                        + (f' (did you mean "{near[0]}"?)' if near else ""))
            tstate, tfield = target.states(), (target.lifecycle or {}).get("field")
            for path, value in (s.params.get("set") or {}).items() if isinstance(s.params.get("set"), dict) else ():
                if tstate and path == tfield and isinstance(value, str) and "{{" not in value and value not in tstate:
                    problems.append(f"{where}: set: {value!r} is not a state of a {target.id} ({', '.join(tstate)})")
        return problems

    def own_action_keys(self) -> set[str]:
        """The actions in force that are records, whoever brought them, as a workflow step names them (``actions.key_of``)."""
        return {actionsmod.key_of(aid) for aid in self.db.action_versions.distinct("action_id", {"status": "active"})}

    def action_is_written(self, name: str | None) -> bool:
        """Whether a step that names this action names one that is a record, in force or not any more, and not one in the code of the core or of a
        part of the organization."""
        from .engine import CORE_ACTIONS
        return bool(name) and (name.startswith(actionsmod.PREFIX) or name not in CORE_ACTIONS and name not in (self.pack.actions if self.pack else {})
                               and self.db.action_versions.exists({"action_id": name}))

    def own_action_params(self, key: str) -> list[dict] | None:
        """The parameters that the action a step names by ``key`` declares (its version in force), or None when none is in force."""
        try:
            return self.action(actionsmod.id_of(key))[0].params
        except NotFound:
            return None

    def _own_action_problems(self, wf: wfmod.Workflow) -> list[str]:
        """A step that names an action that is a record: the action is in force (``Pack.knows_action`` says it is not), it works on the
        workflow's record type, the step is not run once per person or on cancel (not in this version), and what it gives
        the action does not carry a value out of its access scheme (``actions.param_flows``)."""
        problems = []
        cancel = list(getattr(wf, "on_cancel", None) or [])
        for s in [*wf.steps, *cancel]:
            if not self.action_is_written(s.action):
                continue
            where = f"step {s.id}"
            if any(s is c for c in cancel):
                problems.append(f"on_cancel {s.id}: {s.action} does not run when a run is cancelled")
            if getattr(s, "for_each", None):
                problems.append(f"{where}: {s.action} does not run once per item (for_each) yet")
            if getattr(s, "refuses", False):
                problems.append(f"{where}: {s.action} runs after the answer is taken, so it cannot refuse it (refuses)")
            if s.answers:   # a worker runs it, outside the transaction that says what is left (``states._save`` says so of ``own.<id>``)
                problems.append(f"{where}: {s.action} runs after the answer is taken, so it cannot keep it (save): name an action in a module's code")
            try:
                a = self.action(actionsmod.id_of(s.action))[0]
            except NotFound:
                continue  # said by the pack's check: there is no such action in force
            problems += [f"{where}: reads: there is no record type {t!r}" for t in s.reads if self.record_type(t) is None]
            problems += [f"{where}: {s.action} asks for {self.records_words(t)} while it runs: name {t} in the step's reads"
                         for t in a.asks if not any(self.is_a(t, named) for named in s.reads)]
            problems += [f"{where}: writes: there is no record type {t!r}" for t in s.writes if self.record_type(t) is None]
            problems += [f"{where}: {s.action} changes {self.records_words(t)}: name {t} in the step's writes"
                         for t in a.change if not any(self.is_a(t, named) for named in s.writes)]
            if wf.record and not self.is_a(wf.record, a.record):
                problems.append(f"{where}: {s.action} works on {a.record}, and this workflow is about {wf.record}")
            elif not wf.record:
                problems.append(f"{where}: {s.action} works on {a.record}, and this workflow is about no record")
            elif (rt := self.record_type(wf.record)) is not None:
                problems += [f"{where}: {s.action}: {p}" for p in actionsmod.param_flows(self, a, wf, s, rt)]
        return problems

    def _block_to_check(self, bid: str, approving: bool) -> blockmod.Block | None:
        """The block a workflow being checked names: its version in force, else (not when ``approving``) the newest one
        proposed; None when there is neither."""
        try:
            return self.block(bid)[0]
        except NotFound:
            pending = None if approving else self.db.block_versions.find_one({"block_id": bid, "status": "proposed"},
                                                                             sort=[("version", DESC)])
            return blockmod.parse(pending["source"], None) if pending else None

    def _value_problems(self, wf: wfmod.Workflow, *, approving: bool) -> list[str]:
        """What a step gives a block or an action that is of the wrong kind for it (``kinds.problems``)."""
        return kinds.problems(wf, written=self.pack.is_written, rt=self.record_type(wf.record) if wf.record else None, skills=self.skills_now(),
                              block_of=lambda bid: self._block_to_check(bid, approving),
                              params_of=lambda action: self.pack.action_param_specs(action)[0])

    def _taken_problems(self, wf: wfmod.Workflow, *, approving: bool = True, member: dict | None = None,
                        block: blockmod.Block | None = None) -> list[str]:
        """What keeps a block that takes the record from being used in the workflow, on each type its records may be of
        (``block_lacks``). ``block``: only the steps of this one, read as given."""
        out = []
        for s in wf.steps:
            b = None if not s.block or (block and s.block != block.id) else block or self._block_to_check(s.block, approving)
            if b is None or b.protocol is None:
                continue
            where = f"step {s.id}: the block {b.id!r}"
            if not wf.record:
                out.append(f"{where} takes a record, and this workflow is about none")
                continue
            for rt in filter(None, map(self.record_type, self.of_base(wf.record))):
                lacks = self.block_lacks(b, rt, member)
                out += [f"{where}: {p}" for p in lacks]
                if b.runtime == "prompt" and not lacks:
                    # what an agent is shown is in what the step says it reads: who may do the work follows from that
                    need = {c for classes in visibility.taken_classes(rt, b.protocol).values() for c in classes}
                    out += [f"{where} takes fields of {schema.a_an(schema.mid_sentence(rt.label))} kept in scheme {c}; add 'record:{c}' to the "
                            f"step's context, so the rules about who may read them apply"
                            for c in sorted(need - s.schemes)]
        return out

    def block_lacks(self, block: blockmod.Block, rt, member: dict | None = None) -> list[str]:
        """Why the block can't be used on records of ``rt``, in words; [] when it can: what the type lacks of what the block's
        protocol asks (``protocols.lacks``), and, for code or an engine, a field it would carry out of its scheme. ``member``:
        who asks, who learns nothing of a field they may not read; None: Nova itself."""
        if block.protocol is None:
            return []
        may = visibility.sees(self, member, rt) if member is not None else None
        return protocols.lacks(block.protocol, rt, sees=may) or ([] if block.runtime == "prompt" else self.block_carries(block, rt))

    def block_carries(self, block: blockmod.Block, rt) -> list[str]:
        """The fields a block takes that the type keeps in a scheme of their own, in words. What code or an engine answers is
        the run's, read by whoever reads the record: a value kept from some of them never goes in (as ``actions.class_flows``)."""
        return [f"{schema.a_an(schema.mid_sentence(rt.label))} keeps {name!r} in scheme {c}, and what the block answers is read in scheme "
                f"{rt.scheme}: a value kept in scheme {c} goes only to {c}"
                for name, classes in visibility.taken_classes(rt, block.protocol).items() for c in sorted(classes - {rt.scheme})]

    def _block_problems(self, wf: wfmod.Workflow, *, approving: bool) -> list[str]:
        problems = []
        ids = {s.id for s in wf.steps}
        for s in wf.steps:
            if not s.block:
                continue
            where = f"step {s.id}"
            b = self._block_to_check(s.block, approving)
            if b is None:
                known = ", ".join(self.db.block_versions.distinct("block_id", {"status": "active"})) or "none yet"
                problems.append(f"{where}: there is no approved block {s.block!r} (blocks: {known})")
                continue
            if b.step_kind != s.kind:
                problems.append(f"{where}: the {b.runtime} block {b.id!r} is used by {schema.a_an(b.step_kind)} step, not {schema.a_an(s.kind)}")
            names = {f["name"] for f in b.inputs}
            for k in s.params:
                if k not in names:
                    problems.append(f"{where}: the block {b.id!r} has no input {k!r} "
                                    f"(inputs: {', '.join(sorted(names)) or 'none'})")
            for f in b.inputs:
                if f["required"] and f["name"] not in s.params and f.get("default") is None:
                    problems.append(f"{where}: give the block's input {f['name']!r} a value in params")
            if b.runtime == "prompt":
                if s.fields:
                    problems.append(f"{where}: a prompt block step takes its fields from the block; remove fields")
                # whatever the prompt is filled from is shown to the agent, so it must be in what the step reads:
                # the eligibility rules (data classes, earlier steps' data) then cover it
                covered = {*s.context, *(f"record:{x}" for x in s.schemes)}
                for value in s.params.values():
                    for m in wfmod.TEMPLATE.finditer(str(value)):
                        path = m.group(1)
                        head = path.split(".")[0]
                        if head in ("run",) or path in covered or any(path.startswith(c + ".") for c in covered):
                            continue
                        if head == "record":  # the record as it stands, as the member doing the work may read it
                            rt = self.record_type(wf.record) if wf.record else None
                            name = path.partition(".")[2]
                            f = (rt.field(name) or next((g for g in rt.fields if g["path"] == name), None)) \
                                if rt is not None and name else None
                            if f is None:
                                problems.append(f"{where}: params read {{{{{path}}}}}, but "
                                                + (f"{rt.label} has no field {name!r}" if rt is not None and name else
                                                   "the workflow names no record type with that field"))
                            elif f"record:{rt.field_class(f)}" not in covered:
                                problems.append(f"{where}: params read {{{{{path}}}}}; add 'record:{rt.field_class(f)}' "
                                                f"to the step's context, so the rules about who may read it apply")
                        elif head in ids or head == "input":
                            problems.append(f"{where}: params read {{{{{path}}}}}; add {path!r} (or {head!r}) to the "
                                            f"step's context, so the rules about who may read it apply")
        return problems

    def propose_workflow(self, actor: dict, source: str, note: str = "", *, shortcut: bool = True,
                         extra: dict | None = None, based_on: int | None = None) -> dict:
        """Anyone in the organization, a person or an agent, may propose a workflow change. It takes effect only when a
        policy owner who did not write it approves it. ``shortcut=False``: not even a remarks-only change by a policy
        owner goes into force alone (a change from the chat); ``extra``: more for the ``workflow.proposed`` event;
        ``based_on``: the waiting version it carries on."""
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        try:
            wf = self.check_workflow(source, member=actor)
        except wfmod.DefinitionError as exc:
            raise Invalid("the workflow has problems", exc.problems) from None
        unread = web_access.unread_in(wf, self.pack)  # sends an agent's words unread: told to those who approve it
        return self._propose_edit("workflow", actor, wf.id, source, note, based_on=based_on, shortcut=shortcut,
                                  extra={**(extra or {}), **({"unread": unread} if unread else {})} or None)

    def approve_workflow(self, actor: dict, wid: str, version: int, meaning: str = "", alone: str = "", comment: str = "") -> dict:
        row = self._approvable("workflow", actor, wid, version, alone, comment=comment)
        try:
            wf = self.check_workflow(row["source"], approving=True, member=actor)
        except wfmod.DefinitionError as exc:
            raise Invalid("the workflow no longer validates", exc.problems) from None
        meaning = meaning or f"I approve version {version} of the {wf.title} workflow"
        self._check_hand_over(wf, self._workflow_in_force(wid))
        with self._definitions_change():
            unread = web_access.unread_in(wf, self.pack)
            self._activate("workflow", actor, wid, version, row, meaning,
                           extra={"unread": unread} if unread else None)
            self._defs_reset()   # it is one of those to choose from now (``kept_workflows``)
            self._sync_starters(wf)
        self._upgrades_after(actor)  # records of its type that nothing walks yet are picked up now
        return {"workflow_id": wid, "version": version}

    def _workflow_in_force(self, wid: str) -> wfmod.Workflow | None:
        """The workflow's version in force, or None: there is none, or it does not pass today's rules."""
        try:
            return self.workflow(wid)[0]
        except (NotFound, Unreadable):
            return None

    def _check_hand_over(self, wf, cur) -> None:
        """A version that stops starting itself on its record's events (``record.*:T``) leaves the starting to the
        type, so the type in force must name it first; approved the other way round, new records of the type would
        start nothing. ``cur``: the version it replaces (``_workflow_in_force``)."""
        if cur is None:  # none in force, or one that starts nothing: this version is the way back
            return
        t = cur.record or ""
        before = (cur.event or "").startswith("record.") and (cur.event or "").endswith(f":{t}")
        now = (wf.event or "").startswith("record.") and (wf.event or "").endswith(f":{t}")
        rt = self.record_type(t) if t else None
        if before and not now and rt is not None and (rt.workflow or {}).get("id") != wf.id:
            raise Invalid(f"approve the {rt.label} record type first", [
                f"this version of {wf.title} no longer starts itself on {schema.mid_sentence(rt.plural)}; the {rt.label} record "
                f"type in force does not name it yet, so new {schema.mid_sentence(rt.plural)} would start nothing"])

    def withdraw_workflow(self, actor: dict, wid: str, version: int, reason: str = "") -> None:
        self._withdraw("workflow", actor, wid, version, reason)

    # ------------------------------------------------------------------ blocks
    def block(self, bid: str, version: int | None = None) -> tuple[blockmod.Block, dict]:
        if version is None:
            row = self.db.block_versions.find_one({"block_id": bid, "status": "active"})
        else:
            row = self.db.block_versions.get(f"{bid}@{version}")
        if not row:
            raise NotFound(f"there is no block {bid!r}" + (f" version {version}" if version else ""))
        if row["status"] in ("active", "retired"):
            self._require_sealed("block", row)
        return blockmod.parse(row["source"], None), row

    def blocks(self) -> list[dict]:
        """Every block with an active or proposed version."""
        out = []
        ids = self.db.block_versions.distinct("block_id", {"status": {"$in": ["active", "proposed"]}})
        for bid in ids:
            try:
                b, row = self.block(bid)
            except NotFound:
                row = self.db.block_versions.find_one({"block_id": bid, "status": "proposed"}, sort=[("version", DESC)])
                b, row = blockmod.parse(row["source"], None), {**row, "version": None}
            pending = self.db.block_versions.count({"block_id": bid, "status": "proposed"})
            out.append({"block": b, "row": row, "proposed": pending})
        return out

    def block_versions(self, bid: str) -> list[dict]:
        return self.db.block_versions.find({"block_id": bid}, sort=[("version", DESC)])

    def propose_block(self, actor: dict, source: str, note: str = "") -> dict:
        """A prompt block may be proposed by anyone, agents included. A block that runs code or calls another engine
        is written by a person: model output is data, never code."""
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        try:
            wfmod.no_comments(source)
            b = blockmod.parse(source, self.pack)
        except wfmod.DefinitionError as exc:
            raise Invalid("the block has problems", exc.problems) from None
        self._check_writer("block", actor, b.id, source)   # before its types are said
        if wrong := blockmod.types(b).said:
            raise Invalid("the block has problems", wrong)
        return self._propose_edit("block", actor, b.id, source, note)

    def approve_block(self, actor: dict, bid: str, version: int, meaning: str = "", alone: str = "", comment: str = "") -> dict:
        row = self._approvable("block", actor, bid, version, alone, comment=comment)
        try:
            b = blockmod.parse(row["source"], self.pack)
        except wfmod.DefinitionError as exc:
            raise Invalid("the block no longer validates", exc.problems) from None
        if wrong := blockmod.types(b).said:
            raise Invalid("the types in the block's code do not hold", wrong)
        said, extra = self._signs("block", row, b, meaning)
        with self._definitions_change():
            if broken := self._block_breaks(b, actor):
                raise Invalid("approving this block would break workflows the organization runs", broken)
            self._activate("block", actor, bid, version, row, said, extra=extra)
        return {"block_id": bid, "version": version}

    def _block_breaks(self, b: blockmod.Block, member: dict | None) -> list[str]:
        """The workflows in force whose records this version of a block could not be used on (``_taken_problems``)."""
        return [f"{wf.title}: {p}" for wf in self.block_users(b.id) for p in self._taken_problems(wf, member=member, block=b)]

    def withdraw_block(self, actor: dict, bid: str, version: int, reason: str = "") -> None:
        self._withdraw("block", actor, bid, version, reason)

    # ------------------------------------------------------------------ own actions
    def action(self, aid: str, version: int | None = None) -> tuple[actionsmod.Action, dict]:
        """An own action, as approved: its active version, or ``version``. Fails closed (``_require_sealed``)."""
        if version is None:
            row = self.db.action_versions.find_one({"action_id": aid, "status": "active"})
        else:
            row = self.db.action_versions.get(f"{aid}@{version}")
        if not row:
            raise NotFound(f"there is no action {aid!r}" + (f" version {version}" if version else ""))
        if row["status"] in ("active", "retired"):
            self._require_sealed("action", row)
        return actionsmod.parse(row["source"]), row

    def actions(self, *, retired: bool = False) -> list[dict]:
        """Every own action with an active or proposed version. ``retired``: instead, those no longer used (approved once,
        nothing in force or proposed now), each as its newest retired version; ``action`` is None when its text can no
        longer be read."""
        out, listed = [], self.db.action_versions.distinct("action_id", {"status": {"$in": ["active", "proposed"]}})
        if retired:
            for aid in self.db.action_versions.distinct("action_id", {"status": "retired", "action_id": {"$nin": listed}}):
                row = self.db.action_versions.find_one({"action_id": aid, "status": "retired"}, sort=[("version", DESC)])
                try:
                    a = actionsmod.parse(row["source"])
                except wfmod.DefinitionError:  # a check since made stricter: still listed, so it can be found
                    a = None
                out.append({"action": a, "row": row, "proposed": 0})
            return out
        for aid in listed:
            try:
                a, row = self.action(aid)
            except NotFound:
                row = self.db.action_versions.find_one({"action_id": aid, "status": "proposed"}, sort=[("version", DESC)])
                a, row = actionsmod.parse(row["source"]), {**row, "version": None}
            out.append({"action": a, "row": row,
                        "proposed": self.db.action_versions.count({"action_id": aid, "status": "proposed"})})
        return out

    def action_versions(self, aid: str) -> list[dict]:
        return self.db.action_versions.find({"action_id": aid}, sort=[("version", DESC)])

    def check_action(self, source: str) -> actionsmod.Action:
        """An action's text parsed and checked against this organization, without proposing it. Raises Invalid with
        every problem."""
        try:
            actionsmod.too_long(source)
            wfmod.no_comments(source)
            a = actionsmod.check_definition(self, source)
        except wfmod.DefinitionError as exc:
            raise Invalid("the action has problems", exc.problems) from None
        if broken := self._gate_use_problems(a):
            raise Invalid("the action has problems", broken)
        return a

    def _gate_use_problems(self, a) -> list[str]:
        """Why this version of an action cannot replace the one gates in force name: a gate only answers."""
        return [f"the gate {g.title!r} asks it: {p}" for g in self.gates_asking(a.id) for p in self.gate_action_problems(a.id, g.types, a)]

    def propose_action(self, actor: dict, source: str, note: str = "") -> dict:
        """Code is written by a person: only an active person proposes an action, never an agent. A different policy
        owner approves it (``approve_action``)."""
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        self._check_writer("action", actor, "", source)   # before its code is read
        a = self.check_action(source)
        return self._propose_edit("action", actor, a.id, source, note)

    def approve_action(self, actor: dict, aid: str, version: int, meaning: str = "", alone: str = "", comment: str = "") -> dict:
        """A different policy owner approves, and signs the version, its code, the writes it declares and the flows
        to other readers it was allowed (``actions.class_flows``). What is signed is composed here, never given: a
        ``meaning`` the approver gives is added to it as their own note. Refused when a workflow in force that names the
        action would no longer pass its check with this version (a new required parameter, a wider write)."""
        row = self._approvable("action", actor, aid, version, alone, comment=comment)
        try:
            a = actionsmod.check_definition(self, row["source"])
        except wfmod.DefinitionError as exc:
            raise Invalid("the action no longer validates", exc.problems) from None
        if broken := self._gate_use_problems(a):
            raise Invalid("approving this action would break gates the organization has", broken)
        said, extra = self._signs("action", row, a, meaning)
        held = self._workflows_broken_by("action", aid)  # what is already wrong with them: not this change's to answer for
        with self._definitions_change():
            self._activate("action", actor, aid, version, row, said, extra=extra)
            if broken := [p for p in self._workflows_broken_by("action", aid) if p not in held]:
                raise Invalid("approving this action would break workflows the organization runs", broken)
        return {"action_id": aid, "version": version}

    def withdraw_action(self, actor: dict, aid: str, version: int, reason: str = "") -> None:
        self._withdraw("action", actor, aid, version, reason)

    def block_users(self, bid: str) -> list[wfmod.Workflow]:
        """Active workflows that use a block (new runs of them pick up a newly approved version)."""
        return [w["workflow"] for w in self.workflows() if any(s.block == bid for s in w["workflow"].steps)]

    def block_impact(self, bid: str, version: int, member: dict | None = None) -> list[str]:
        """What approving this block version changes, for the approver (``member``) to read."""
        try:
            old, _ = self.block(bid)
        except NotFound:
            old = None
        new = self.block(bid, version)[0]
        stopped = [*blockmod.types(new).said, *self._block_breaks(new, member)]   # (of several approved as one, ``check_together`` says it)
        return [*(f"It can't be approved as it is: {p}." for p in stopped), *self.block_impact_of(old, new)]

    def block_impact_of(self, old: blockmod.Block | None, new: blockmod.Block) -> list[str]:
        """What a block ``new`` (parsed; not necessarily stored) would change from ``old`` (the one in force, or None for a new one)."""
        notes = []
        if new.runtime == "python" and (not old or old.code != new.code):
            notes.append("This version changes Python code. It will run on this organization's data in the sandbox: "
                         "read every line.")
        if new.runtime == "prompt" and (not old or old.prompt != new.prompt):
            notes.append(f"This version changes what agents are told to do. Agents whose profile lists "
                         f"{new.capability!r} carry it out.")
        if new.runtime == "external" and (not old or (old.engine, old.target) != (new.engine, new.target)):
            notes.append(f"This version sends its inputs to {new.engine} ({new.target}). Check that engine keeps data "
                         f"where the organization must.")
        if new.protocol and (not old or not old.protocol or old.protocol.names != new.protocol.names):
            notes.append(f"It is given {_and(new.protocol.names)} of the record a workflow uses it on, and nothing else of the record.")
        if unchecked := blockmod.types(new).unchecked:
            notes.append(unchecked)
        if old and [f["name"] for f in old.inputs] != [f["name"] for f in new.inputs]:
            notes.append("Its inputs change: workflows that use it may need new params.")
        users = self.block_users(new.id)
        if users:
            notes.append("New runs of these workflows will use it: " + ", ".join(w.title for w in users) + ".")
        return notes

    def action_impact_of(self, old: actionsmod.Action | None, new: actionsmod.Action) -> list[str]:
        """What an own action ``new`` (parsed; not necessarily stored) would change from ``old`` (the one in force, or None for a new
        one), beside what it writes and where that flows, which its page says."""
        notes = []
        if old is None or old.code != new.code:
            notes.append("This version changes Python code. It will run on this organization's data in the sandbox: read every line.")
        if old is not None and set(old.reads) != set(new.reads):
            notes.append(f"What it reads of the record it works on changes. Until now: {', '.join(old.reads) or 'no fields'}.")
        if old is not None and old.declared_writes() != new.declared_writes():
            notes.append(f"What it writes changes. Until now: {old.writes_in_words()}.")
        if old is not None and old.asks != new.asks:
            notes.append(f"What it may ask Nova for while it runs changes. Until now: {old.asks_in_words(self) or 'nothing'}.")
        if users := [w["workflow"].title for w in self.workflows() if any(s.action == new.key for s in w["workflow"].steps)]:
            notes.append(f"New runs of these workflows will use it: {', '.join(users)}.")
        return notes

    def _sync_starters(self, wf: wfmod.Workflow) -> None:
        obj = f"workflow:{wf.id}"
        self.authz.delete(self.authz.read(obj=obj, relation="starter"))
        own = self.access_local_start(wf.id)   # a list changed on the workflow's Access tab is the list
        self.authz.write([(obj, "starter", _group_set(r)) for r in (own if own is not None else self._access_start(wf.id))])

    def agent_impact(self, wid: str, version: int) -> list[str]:
        """What a proposed version changes about what agents may do, for the approver to read."""
        new, _ = self.workflow(wid, version)
        try:
            old, _ = self.workflow(wid)
        except NotFound:
            old = None
        return self.agent_impact_of(old, new)

    def agent_impact_of(self, old: wfmod.Workflow | None, new: wfmod.Workflow) -> list[str]:
        """What ``new`` (a parsed workflow, stored or not) changes about what agents may do from ``old`` (the one in
        force, or None): ``agent_impact`` is this over stored versions."""
        notes = self.after_gate_notes(new)
        old_steps = {s.id: s for s in old.steps} if old else {}
        for s in new.steps:
            o = old_steps.get(s.id)
            if s.block and (not o or o.block != s.block or o.params != s.params):
                try:
                    b, row = self.block(s.block)
                    what = {"python": "Python code", "prompt": "an injected prompt for agents",
                            "external": f"a call to {b.engine}"}[b.runtime]
                    notes.append(f"'{s.title}' uses the block '{b.title}' (v{row['version']}, {what}) "
                                 f"with params {json.dumps(s.params, default=decimals.jsonable)}.")
                except NotFound:
                    notes.append(f"'{s.title}' uses the block {s.block!r}, which is not approved yet.")
            if s.kind == "automation":
                if s.id not in old_steps and not s.block:
                    notes.append(f"New automation '{s.title}'" + (f" runs {s.action}." if s.action else " is added."))
                continue
            agent_now = s.agents_may
            agent_before = bool(o) and o.agents_may
            if agent_now and not agent_before:
                notes.append((f"Agents in the {self.role_name(s.role)}" if s.role else "Agents") + f" may now do '{s.title}' (risk {s.risk}).")
            if o and agent_now and RISK_ORDER[s.risk] < RISK_ORDER[o.risk]:
                notes.append(f"'{s.title}' is now rated {s.risk} risk (was {o.risk}): more agents may take it.")
            if o and s.takers != o.takers:
                notes.append(f"'{s.title}' moves from {self.role_name(o.takers) if o.takers else 'a named person'} to "
                             f"{self.role_name(s.takers) if s.takers else 'a named person'}.")
            if o and set(s.context) - set(o.context):
                notes.append(f"'{s.title}' now reads {', '.join(sorted(set(s.context) - set(o.context)))}.")
        notes += web_access.unread_in(new, self.pack)  # what it sends from an agent's words without a person reading them
        for s in new.steps:
            o = old_steps.get(s.id)
            if s.internet_optional and (not o or not o.internet_optional):
                notes.append(f"'{s.title}' can be done without the web: while this server's internet access is off, an agent does "
                             f"it with no search and no page, and its draft says so.")
            if s.internet and (not o or o.internet != s.internet):
                notes.append(f"'{s.title}' lets an agent read {', '.join(s.internet)}: what it brings back goes to a "
                             f"person to decide on before anything is saved or sent.")
        for s in new.steps:
            o = old_steps.get(s.id)
            if s.scratch is not None and (not o or o.scratch is None):
                notes.append(f"'{s.title}' gives an agent a scratchpad: the sections it writes there are kept with the work "
                             f"and the people on it can read them.")
        for s in new.steps:
            o = old_steps.get(s.id)
            if s.follows and not (o and o.follows):
                notes.append(f"'{s.title}' is done after '{new.step(s.follows[0]).title}', in the same state: its work is done in order.")
            if s.subtasks and (not o or o.subtasks != s.subtasks):
                notes.append(f"'{s.title}' is done as sub-tasks, one after the other, as {s.subtasks[9:]} lists them: each answer is saved as "
                             f"it is made, and the record stays in its state until none is left.")
        for s in new.steps:
            o = old_steps.get(s.id)
            if s.in_parts and (not o or o.in_parts != s.in_parts):
                notes.append(f"'{s.title}' has an agent work through {s.in_parts['over']} one element at a time, at most "
                             f"{s.in_parts['max']}, each with its own reading calls and prompts"
                             + (f" and at most {s.in_parts['web_chars']:,} characters of the web" if s.internet else "") + f": an element it cannot finish is "
                             f"listed as not assessed.")
        for s in new.steps:
            o = old_steps.get(s.id)
            if s.sources and (not o or o.sources != s.sources):
                from . import sources as srcs
                notes.append(f"'{s.title}' lets an agent search and read {', '.join(srcs.source_id(x) for x in s.sources)}, "
                             f"as the person it is for may read them.")
        if old is not None:
            notes += who_changes.of_workflow(old, new, self.group_words, lambda wf: {
                x["id"]: (x["said"], self.exit_takers(wf.id, x["id"], wf.record)) for x in self._edges_of(wf) if not x["automatic"]})
        notes += self._unnamed_by_type(new)
        notes += [f"Warning: {why}." for why in [self.stage_warning(new)] if why]
        notes += [f"Warning: {w}" for w in self.workflow_access_warnings(new)]
        return notes

    def type_not_naming(self, wf: wfmod.Workflow) -> schema.RecordType | None:
        """The record type in force that a workflow is about, when its records have states and it does not say that this workflow
        is theirs (its own, or one of those its scope record chooses between); else None."""
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None or not rt.states() or (rt.workflow or {}).get("id") == wf.id:
            return None
        written = self._def_get("type", wf.record)
        chosen = written is not None and schema.scope_of(written) and wf.id in self._scope_choices(written, {})[0]
        return None if chosen else rt

    def stage_warning(self, wf: wfmod.Workflow) -> str | None:
        """A warning (not a refusal), in words, for a workflow with stages that are not states of the type it is about, when that
        type's records have states and follow no workflow: at such a stage a record's page says where it is twice, by its own
        status and by this work's stage, and neither moves the other. Not for one that runs beside the workflow its type names
        (a review the clock starts): that one moves the status, and this one's stage is only named beside it."""
        rt, stages = self.type_not_naming(wf), (wf.shape or {}).get("states") or []
        if rt is None or rt.workflow or not rt.stages or wf.id in self.own_workflows(rt):   # (the last: it is the one they go on with)
            return None
        stray = [s.get("label") or s["id"] for s in stages if s["id"] not in rt.states()]
        if not stray:
            return None
        which, there = ("its stages are not", "") if len(stray) == len(stages) else (
            f"its stage {stray[0]} is not one of" if len(stray) == 1 else f"its stages {', '.join(stray)} are not", "there ")
        return (f"{which} {rt.label}'s states ({', '.join(rt.state_label(st) for st in rt.states())}): {there}the record will "
                f"show two lines, its own status and where this work is, and neither moves the other")

    def stage_warnings(self) -> list[str]:
        """``stage_warning`` of every workflow in force, each led by its workflow's title."""
        return [f"{w['workflow'].title}: {why}" for w in self.workflows() if (why := self.stage_warning(w["workflow"]))]

    def _unnamed_by_type(self, wf: wfmod.Workflow) -> list[str]:
        """A warning (not a refusal) for a workflow that moves its record, when the record's type in force does not name it
        as its own: the first move would be refused as another workflow's, and the run would stick there. It moves its
        record when a stop of it is a state of the type's lifecycle: one written as states and edges whose states are
        only its own stops (a fill-in, a template's use) moves nothing, so it has no first move to refuse."""
        rt = self.type_not_naming(wf)
        if rt is None or not any(s.state in rt.states() for s in wf.steps if s.state):
            return []
        named = (rt.workflow or {}).get("id")
        n = self.db.records.count({"type": {"$in": self.family(rt.id)}, "workflow": wf.id})
        if n:  # the type named it once: they go on with it
            return [f"{n} {schema.mid_sentence(rt.plural if n != 1 else rt.label)} made with it follow{'s' if n == 1 else ''} it; new ones follow "
                    + (f"the {named} workflow." if named else "no workflow.")]
        return [f"Warning: it moves {schema.a_an(schema.mid_sentence(rt.label))}, and the {rt.label} record type in force "
                + (f"names the {named} workflow for that, not this one" if named else "names no workflow for that")
                + f"; its first move would be refused and the work would stick there. Propose the {rt.label} record "
                  f"type naming this workflow first."]
